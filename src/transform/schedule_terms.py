"""Inputs of the schedule as tables -> lookups: release / repurchase terms, the bonds with a floating rate, and the
maturity versions of each bond (terms history)."""
import re

import pandas as pd

from src.dates import DMY as DF
from src.text import norm_code
from src.transform.schedule_calendar import d

CODE_YEARS = re.compile(r"^[A-Z0-9]*?[A-Z](\d{2})(\d{2})\d{3}$")


def release_terms(r):
    """release.csv (read with blanks as NaN) -> latest valid row per bond code."""
    r = r[r["status"].fillna("") != "Hết hiệu lực"].copy()
    r["_posted"] = pd.to_datetime(r["posted_date"], format=DF, errors="coerce")
    r = r.sort_values("_posted").drop_duplicates("bond_code", keep="last")
    return r.set_index(r["bond_code"].map(norm_code))


def repurchases(p):
    """repurchase.csv (blanks as NaN) -> {code: repurchases sorted by date}."""
    p = p[p["status"].fillna("") != "Hết hiệu lực"].copy()
    p["code"] = p["bond_code"].map(norm_code)
    p["date"] = p["buyback_date"].map(d)
    p["posted"] = pd.to_datetime(p["posted_date"], format=DF, errors="coerce")
    for c, new in (("value_bought_back", "bought"),
                   ("value_after_buyback", "remaining")):
        p[new] = pd.to_numeric(p[c], errors="coerce")
    p = p.dropna(subset=["date"])
    # same bond + same execution date reported twice -> keep the latest posting
    p = p.sort_values("posted").drop_duplicates(["code", "date", "bought"], keep="last")
    return dict(list(p.sort_values(["date", "posted"]).groupby("code")))


def terms_history(b, asof, snapshots):
    """Maturity versions per bond from dated table snapshots.
    release.csv (posted at issuance), repurchase.csv (posted at each buyback), bond_list (asof).
    Versions are ordered by the first date a maturity was seen (= when it became known).
    snapshots = [(source name, table)] for release / repurchase (blanks as NaN)."""
    obs = [pd.DataFrame({"code": b["bond_code"], "mat": b["maturity_date"],
                         "seen": asof.strftime(DF), "src": "bond_list"})]
    for src, t in snapshots:
        obs.append(pd.DataFrame({"code": t["bond_code"], "mat": t["maturity_date"], "seen": t["posted_date"], "src": src}))
    o = pd.concat(obs, ignore_index=True)
    o["code"] = o["code"].map(norm_code)
    o["mat"] = pd.to_datetime(o["mat"], format=DF, errors="coerce").dt.date
    o["seen"] = pd.to_datetime(o["seen"], format=DF, errors="coerce").dt.date
    o = o.dropna(subset=["mat", "seen"])
    seen = {}                                   # code -> maturity -> [(day seen, source)]
    for code, mat, day, src in zip(o["code"], o["mat"], o["seen"], o["src"]):
        seen.setdefault(code, {}).setdefault(mat, []).append((day, src))
    hist = {}
    for code in sorted(seen):
        vers = [{"maturity": mat, "first_seen": min(day for day, _ in h), "last_seen": max(day for day, _ in h),
                 "sources": ";".join(sorted({src for _, src in h}))} for mat, h in seen[code].items()]
        vers.sort(key=lambda v: (v["first_seen"], v["maturity"]))
        for i, v in enumerate(vers):
            v["terms_version"] = i
            if i == 0:
                v["change"] = "original_observed"
            else:
                dd = (v["maturity"] - vers[i - 1]["maturity"]).days
                v["change"] = ("possible_typo" if abs(dd) <= 31 else
                               "extension" if dd > 0 else "shortening")
        # a typo too: a later maturity that HNX stopped showing while an earlier one is still shown and
        # bond_list does not show it (e.g. INTRACOM_BOND: 3 buyback notices with 2022-02-14, tenor 36 months)
        for i, v in enumerate(vers[1:], 1):
            if "bond_list" not in v["sources"] and any(w["last_seen"] > v["last_seen"] for w in vers[:i]):
                v["change"] = "possible_typo"
        hist[code] = vers
    return hist


def code_maturity_year(code, issue):
    """'H79CH2123002' -> 2023 when the issue-year digits agree with the issue date."""
    m = CODE_YEARS.match(norm_code(code))
    if not m or issue is None or int(m.group(1)) != issue.year % 100:
        return None
    return 2000 + int(m.group(2))


def rate_notice_codes(n):
    """news_classified.csv (blanks as NaN) -> bonds that have rate reset/change notices (rate not fixed)."""
    n = n[n["label"].isin(["int_rate_reset", "int_rate_change"])].dropna(subset=["bond_codes"])
    return {norm_code(c) for v in n["bond_codes"] for c in str(v).split(";")}
