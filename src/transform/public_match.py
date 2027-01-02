"""Pair each VSDC public bond with its row of the VBMA history file.

VSDC is the frame (every public bond it registers); the VBMA file adds history before VSDC's list and fields
VSDC lacks. A pair needs issue dates within WINDOW_DAYS and one of these tiers, tried in this order:
    code     the VBMA code is the VSDC code
    close    issue dates within 7 days and the same issuer (name_sim >= NAME_MIN)
    shifted  same issuer, value within 2 %, and issue and maturity dates shifted by the same days (older bonds:
             VSDC writes the registration date, weeks after the issue)
    numeric  same issue day, maturity within 3 days, value within 0.5 % (issuer renamed)
    loose    same issuer, within 45 days, same shift on both dates, VSDC value at most the offer (VSDC registers
             only what was sold). Used only after a confirm_match row in data/manual/public_matches.csv;
             until then the two rows stay apart (used = False)
Each row and each bond is used once: candidate pairs are taken by increasing cost (dates, value, name).
public_matches.csv rows (all optional): kind = confirm_match / reject_match (vsdc_code + vbma_row), exclude
(vsdc_code or vbma_row). The file holds only codes and row numbers, never VBMA content.
"""
import math
import re
import unicodedata

import pandas as pd

WINDOW_DAYS = 120
NAME_MIN = 0.5
# Decided 2026-12-20: Vietnam Bank for Social Policies bonds (codes BVBS...) are government-guaranteed, not corporate
EXCLUDE_PREFIXES = ("BVBS",)
FIX_COLUMNS = ["kind", "vsdc_code", "vbma_row", "note"]      # data/manual/public_matches.csv
MATCH_COLUMNS = ["vsdc_code", "vbma_row", "vbma_code", "match_tier", "used", "issue_days", "maturity_days",
                 "name_sim", "value_ratio", "note"]

DROP = ["ngan hang thuong mai co phan", "ngan hang tmcp", "nhtmcp", "cong ty co phan", "ctcp", "cong ty tnhh",
        "ct tnhh", "cong ty cp", "cong ty", "tong cong ty", "tap doan", "chung khoan", "nhom", "va", "viet nam",
        "ngan hang"]
# names a bank had before (or is known by): both sides reduce to the same words
ALIASES = {"buu dien lien viet": "loc phat", "nong nghiep phat trien nong thon": "agribank",
           "dau tu phat trien": "bidv", "cong thuong": "vietinbank"}


def name_words(s):
    s = unicodedata.normalize("NFD", str(s).lower().replace("đ", "d"))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    for w in DROP:
        s = re.sub(rf"\b{w}\b", " ", s)
    words = set(s.split())
    for old, new in ALIASES.items():          # the whole name, not a part: 'Đầu tư và Phát triển Nhà Hà Nội 22'
        if set(old.split()) == words:         # is not BIDV
            return set(new.split())
    return words


def name_sim(a, b):
    """Jaccard overlap of issuer-name words, after legal-form words and known renames are removed."""
    a, b = name_words(a), name_words(b)
    return len(a & b) / max(1, len(a | b))


def tier_of(same_code, d_iss, d_mat, sim, ratio):
    """The first tier the pair meets, or None."""
    if same_code:
        return "code"
    if d_iss <= 7 and sim >= NAME_MIN:
        return "close"
    if sim >= NAME_MIN and abs(ratio - 1) < 0.02 and abs(d_iss - d_mat) <= 7:
        return "shifted"
    if d_iss == 0 and d_mat <= 3 and abs(ratio - 1) < 0.005:
        return "numeric"
    if sim >= NAME_MIN and d_iss <= 45 and abs(d_iss - d_mat) <= 7 and 0.01 < ratio < 1.02:
        return "loose"
    return None


def candidates(vsdc, vbma):
    """Every pair that meets a tier: list of (cost, vbma_row, vsdc_code, tier, d_iss, d_mat, sim, ratio).
    vsdc: vsdc_code, issuer, issue_date, maturity_date, value_bn; vbma: row, code, issuer, issue_date,
    maturity_date, value_bn (dates as Timestamps)."""
    out = []
    for r in vbma.itertuples(index=False):
        if pd.isna(r.issue_date):
            continue
        near = vsdc[(vsdc["issue_date"] - r.issue_date).abs().dt.days <= WINDOW_DAYS]
        for s in near.itertuples(index=False):
            d_iss = abs((s.issue_date - r.issue_date).days)
            d_mat = abs((s.maturity_date - r.maturity_date).days) if pd.notna(r.maturity_date) and pd.notna(
                s.maturity_date) else 400
            sim = name_sim(r.issuer, s.issuer)
            same_code = str(r.code).strip() == s.vsdc_code
            ratio = s.value_bn / r.value_bn if pd.notna(r.value_bn) and r.value_bn > 0 and pd.notna(
                s.value_bn) else 1e3
            tier = tier_of(same_code, d_iss, d_mat, sim, ratio)
            if tier is None:
                continue
            cost = (d_iss / 7 + min(d_mat, 400) / 30 + abs(math.log(max(ratio, 1e-6))) + 2 * (1 - sim)
                    - 5 * same_code + 3 * (tier == "loose"))
            out.append((cost, int(r.row), s.vsdc_code, tier, d_iss, d_mat, sim, ratio, str(r.code)))
    return out


def fixes_of(fixes):
    """public_matches.csv -> (confirmed pairs, rejected pairs, excluded vsdc codes, excluded vbma rows)."""
    if fixes is None or fixes.empty:
        return set(), set(), set(), set()
    f = fixes.fillna("")
    pair = lambda k: {(c, int(r)) for c, r in zip(f.loc[f["kind"].eq(k), "vsdc_code"],
                                                   f.loc[f["kind"].eq(k), "vbma_row"])}
    unknown = sorted(set(f["kind"]) - {"confirm_match", "reject_match", "exclude"})
    if unknown:
        raise ValueError(f"public_matches.csv: unknown kind {unknown}")
    ex = f[f["kind"].eq("exclude")]
    return (pair("confirm_match"), pair("reject_match"), set(ex["vsdc_code"]) - {""},
            {int(r) for r in ex["vbma_row"] if r != ""})


def match(vsdc, vbma, fixes=None):
    """One row per VSDC bond and per VBMA row (MATCH_COLUMNS): paired, or alone with the other side blank.
    Excluded bonds (EXCLUDE_PREFIXES, exclude fixes) are left out of both sides."""
    confirmed, rejected, ex_codes, ex_rows = fixes_of(fixes)
    vsdc = vsdc[~vsdc["vsdc_code"].str.startswith(EXCLUDE_PREFIXES) & ~vsdc["vsdc_code"].isin(ex_codes)]
    vbma = vbma[~vbma["row"].isin(ex_rows) & ~vbma["code"].astype(str).str.startswith(EXCLUDE_PREFIXES)]
    pairs = [p for p in candidates(vsdc, vbma) if (p[2], p[1]) not in rejected]
    used_r, used_c, rows = set(), set(), []
    for cost, row, code, tier, d_iss, d_mat, sim, ratio, vcode in sorted(pairs, key=lambda p: (p[0], p[1], p[2])):
        if row in used_r or code in used_c:
            continue
        used_r.add(row)
        used_c.add(code)
        ok = tier != "loose" or (code, row) in confirmed
        rows.append([code, row, vcode, tier, ok, d_iss, d_mat, round(sim, 2), round(ratio, 4),
                     "confirmed by public_fixes" if tier == "loose" and ok else ""])
    rows += [[c, None, None, "", False, None, None, None, None, "vsdc only"]
             for c in vsdc["vsdc_code"] if c not in used_c]
    rows += [[None, int(r), str(k), "", False, None, None, None, None, "vbma only"]
             for r, k in zip(vbma["row"], vbma["code"]) if int(r) not in used_r]
    out = pd.DataFrame(rows, columns=MATCH_COLUMNS)
    out["vbma_row"] = out["vbma_row"].astype("Int64")
    return out.sort_values(["vsdc_code", "vbma_row"], na_position="last", kind="stable").reset_index(drop=True)
