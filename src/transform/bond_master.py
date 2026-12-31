"""Bond master for the market-structure dashboard: one row per bond in bond_list.

Inputs (all from HNX list tables or steps built on them):
  raw/manifest.csv + raw/pages/      the bond list as HNX served it on the last fetch (the HTML
                                     pages, parsed with the scraper's own parser): code, issuer,
                                     currency, face value, quantities, dates, rate, coupon method,
                                     rating, status. Must equal data/staging/bond_list.csv cell for
                                     cell, otherwise the step stops (staging out of date or edited).
  the per-bond terms of the payment calendar (src/transform/schedule_build.py, run by the step):
                                     rate_type as HNX gives it (release.csv), coupon type, original
                                     maturity
  data/staging/company_list.csv      sector (sector)
  data/interim/issuer_map.csv        group_name (full name of the corporate group, e.g. Novaland; blank
                                     when the company stands alone)

Output:
  data/final/bond_master.csv         one row per bond (COLUMNS)

rate_type: HNX value only (release.csv, issues from 2021), blank where HNX gives none. How the payment
calendar reads each bond's terms (inferred frequency, day count, flags) is not kept here: the ledger step
works it out again, and each ledger row has its rate_source.
Credit events are in data/final/payment_ledger.csv (first per bond: src/transform/payment_ledger.py first_credit_events).

Values: face_value x HNX quantity in the bond's own currency (no conversion; currency "VNĐ" is
written as "VND").
Maturity: maturity_date = first maturity seen in the HNX tables (bond_list, release, repurchase); a first
maturity within 31 days of bond_list's is a typo and gives bond_list's. new_maturity_date and
maturity_change say when and why the bond ends on another date (both blank when it does not);
new_maturity_date = the last day the bond exists (after extend+buyback: the buyback date; the extended
date is in terms_history). tenor_original / tenor_updated = years from issue_date to maturity_date /
to new_maturity_date (or the contractual maturity when that is blank):
  extend / shorten   bond_list's maturity (the contractual one now) is later / earlier than maturity_date
  buyback            bought back in full before the contractual maturity (even a day before): the date of
                     the first buyback that left 0
  conversion         converted into shares in full before the maturity (conversion tables) (YMGH1828017: 2022-09-16, contractual 2028-12-19);
                     "extend+buyback" / "shorten+buyback" when the maturity had changed before
  unknown            nothing outstanding before the contractual maturity and no buyback in HNX's tables
                     (also put to data/manual/hnx_corrections.csv for a hand check)
contract_maturity(m) gives the contractual maturity back (for live bonds: bond_list's maturity). issuer = standard name of issuer_map. initial_issued_rate =
HNX issue rate, blank where HNX writes 0 on a bond that is not zero coupon (0 there means not given).
Blank outstanding_quantity occurs only for "Hết lưu hành" bonds and is set to 0.

Checks (the step stops if one fails): the raw pages parse to exactly data/staging/bond_list.csv;
one row per bond; per currency the outstanding and issued totals equal face value x quantity.
Stock-flow reconciliation, row invariants and the comparison with published market totals are in
src/transform/bond_checks.py (step 'check-tables').

(pure: the step src/steps/build_bond_master.py reads the raw pages and the tables and writes the output)
Usage:  python run.py build-bond-master
"""
import pandas as pd

from src.dates import iso_from_dmy as iso_date
from src.text import name_key as norm_name
from src.text import norm_code
from src.transform import hnx_html
from src.transform.table_utils import as_text, sectors

CURRENCY = {"VNĐ": "VND"}
NO_SECTOR = "Không rõ"      # issuer not in HNX's company list
TYPO_DAYS = 31

COLUMNS = ["bond_code", "issuer", "group_name", "sector", "currency", "face_value", "issued_value",
           "outstanding_value", "tenor_original", "tenor_updated", "issue_date", "maturity_date",
           "new_maturity_date", "maturity_change", "initial_issued_rate", "rate_type",
           "coupon_method", "coupon_type", "rating_agency", "rating", "status"]
REMAINING = "value_after_buyback"


def to_int(s):
    s = str(s).strip()
    return int(float(s)) if s else 0


def tenor_years(issue_date, maturity_date):
    """Years from issue to a maturity, 'YYYY-MM-DD' dates -> '7.25' ('' when a date
    is missing). Computed from the dates, not HNX's tenor: HNX does not always update that text after an
    extension and has typos in it ("2577 Năm" for 2577 days)."""
    if not issue_date or not maturity_date:
        return ""
    days = (pd.Timestamp(maturity_date) - pd.Timestamp(issue_date)).days
    return f"{days / 365.25:.2f}"


def bond_list_from_pages(htmls):
    """The bond list as the raw pages of one fetch give it, parsed with the scraper's own parser
    (src/transform/hnx_html.py), as it reads back from CSV."""
    cols, rows = None, []
    for html in htmls:
        c, rs, _ = hnx_html.parse_list_table(html, hnx_html.BOND_LIST_TABLE, hnx_html.BOND_LIST_URL)
        if rs:
            cols, rows = c, rows + rs
    df = hnx_html.bond_list_frame(rows, cols)
    return as_text(df)


def compare_with_staging(raw, staged):
    """'' when the two tables are equal cell for cell, else what differs."""
    if list(raw.columns) != list(staged.columns) or not raw.equals(staged):
        return "columns differ" if list(raw.columns) != list(staged.columns) else \
            f"{int((raw != staged).any(axis=1).sum()) if raw.shape == staged.shape else 'shape'} rows differ"
    return ""


FULL_BUYBACK = "full_buyback_date"   # hand-filled in data/manual/hnx_corrections.csv (rule retired_early_no_buyback)


def _first_zero(t, code_col, date_col, left_col):
    """Full buyback / conversion rule shared by bond_master and bond_month (bond_month ends a bond at
    bond_master's new_maturity_date): rows HNX cancelled ("Hết hiệu lực") do not count; the date is the
    first row that left 0 after the last row that still left something (a later row with something left
    means the earlier 0 was not the end, e.g. XTDL.2020.11Y: 0 on 2024-02-06 in a cancelled posting, 4,410
    bonds left, bought back on 2026-08-24)."""
    if "status" in t:
        t = t[t["status"].ne("Hết hiệu lực")]
    left = pd.to_numeric(t[left_col], errors="coerce")
    ev = t[date_col].map(lambda x: iso_date(x) if str(x).strip() else "")
    z = pd.DataFrame({"code": t[code_col].map(norm_code), "ev": ev, "left": left})[left.notna() & ev.ne("")]
    last_pos = z[z["left"].gt(0)].groupby("code")["ev"].max()
    z = z[z["left"].eq(0) & ~(z["ev"] < z["code"].map(last_pos).fillna(""))]
    return z.groupby("code")["ev"].min().to_dict()


def first_full_buyback(rep, b=None, conv=None):
    """-> {normalised code: ('YYYY-MM-DD', 'buyback' | 'conversion')}: the first event that left nothing
    outstanding. rep = repurchase tables, conv = conversion tables (as text; bonds converted into shares, e.g.
    HAHH2328001 2026-03-12, CERTIFICATE NO.1 2025-10-13); b = bond list with the hand-filled FULL_BUYBACK
    column, used where no table says so."""
    out = {c: (d, "buyback") for c, d in
           _first_zero(rep, "bond_code", "buyback_date", REMAINING).items()}
    if conv is not None and len(conv):
        for c, d in _first_zero(conv, "bond_code", "conversion_date", "value_after_conversion").items():
            if c not in out or d < out[c][0]:
                out[c] = (d, "conversion")
    if b is not None and FULL_BUYBACK in b:
        for code, d in zip(b["bond_code"].map(norm_code), b[FULL_BUYBACK]):
            if str(d).strip() and code not in out:
                out[code] = (iso_date(d), "buyback")
    return out


def maturity_change(original, contract, outstanding, full_buyback, asof):
    """-> (new_maturity_date, maturity_change) for one bond (dates 'YYYY-MM-DD', '' when unknown)."""
    kind = ""
    if original and contract and original != contract:
        kind = "extend" if contract > original else "shorten"
    if outstanding == 0 and contract:
        bb, how = full_buyback if full_buyback else ("", "")
        if bb and bb < contract:                # any full buyback / conversion before the maturity date
            return bb, (kind + "+" + how if kind else how)
        if not bb and contract > asof:
            return "", "unknown"
    return (contract, kind) if kind else ("", "")


def contract_maturity(m, th=None):
    """Contractual maturity now (= bond_list's): new_maturity_date after an extend / shorten, else
    maturity_date. After a buyback that followed an extension the extended date is only in terms_history:
    pass th (terms_history, as text) to take the in-force maturity from it."""
    moved = m["maturity_change"].isin(["extend", "shorten"])
    out = m["new_maturity_date"].where(moved, m["maturity_date"])
    if th is not None:
        cur = th[th["in_force"].astype(str).eq("True")].set_index("bond_code")["maturity"]
        out = m["bond_code"].map(cur).fillna(out)
    return out


def build(b, sb, em, comp, rep=None, asof="", conv=None):
    """-> bond master. b = bond list as text; sb = per-bond terms of the payment calendar, em, comp =
    issuer_map, company_list (blanks as ''); rep = repurchase tables (domestic + international, as text),
    asof = bond_list date 'YYYY-MM-DD' (for maturity_change)."""
    sb = sb.copy()
    sb.index = sb["bond_code"].map(norm_code)
    group = dict(zip(em["bond_code"].map(norm_code), em["group_name"]))

    key = b["bond_code"].map(norm_code)
    company = dict(zip(em["bond_code"].map(norm_code), em["company_name"]))
    # standard issuer name of issuer_map (HNX writes the same company in capitals or not, "CTCP" or
    # "Công ty cổ phần"); HNX's own spelling stays in data/staging/bond_list.csv
    m = pd.DataFrame({"bond_code": b["bond_code"], "issuer": key.map(company).fillna(b["issuer"])})
    m["group_name"] = key.map(group).fillna("")
    m["sector"] = key.map(sb["issuer"]).map(norm_name).map(sectors(comp)).fillna(NO_SECTOR)
    m["currency"] = b["currency"].replace(CURRENCY)
    face = b["face_value"].map(to_int)
    iq, oq = b["issued_quantity"].map(to_int), b["outstanding_quantity"].map(to_int)
    m["face_value"] = face
    m["issued_value"] = face * iq
    m["outstanding_value"] = face * oq
    m["issue_date"] = b["issue_date"].map(iso_date)
    contract = b["maturity_date"].map(iso_date)            # bond_list: after any extension
    m["maturity_date"] = key.map(sb["original_maturity_observed"]).fillna("")
    # a first maturity within 31 days of the current one is a typo in one HNX table, not other terms
    # (same rule as the payment calendar, e.g. TLPCH2126001: 31/12 in release.csv, 30/12 elsewhere)
    gap = (pd.to_datetime(m["maturity_date"], errors="coerce") - pd.to_datetime(contract, errors="coerce")).dt.days.abs()
    m.loc[gap.le(TYPO_DAYS) & gap.gt(0) | m["maturity_date"].eq(""), "maturity_date"] = contract
    # tenors in years from the dates (first maturity seen, contractual maturity now)
    m["tenor_original"] = [tenor_years(i, d) for i, d in zip(m["issue_date"], m["maturity_date"])]
    m["initial_issued_rate"] = b["issue_rate"]
    # HNX value only (the payment calendar may infer one from rate notices; not kept here)
    m["rate_type"] = key.map(sb["rate_type"].where(sb["rate_type_source"].eq("release"), "")).fillna("")
    m["coupon_method"] = b["coupon_method"]
    m["rating_agency"] = b["rating_agency"]
    m["rating"] = b["rating"]
    m["status"] = b["status"]
    m["coupon_type"] = key.map(sb["coupon_type"]).fillna("")
    if rep is None:
        rep = pd.DataFrame(columns=["bond_code", "buyback_date", REMAINING])
    fb = first_full_buyback(rep, b, conv)
    ch = [maturity_change(o, c, v, fb.get(k), asof)
          for o, c, v, k in zip(m["maturity_date"], contract, m["outstanding_value"], key)]
    m["new_maturity_date"], m["maturity_change"] = [x[0] for x in ch], [x[1] for x in ch]
    # tenor to the date the bond really ends: new_maturity_date (extend, shorten, buyback, conversion ...),
    # else the contractual maturity
    end = m["new_maturity_date"].where(m["new_maturity_date"].ne(""), contract)
    m["tenor_updated"] = [tenor_years(i, d) for i, d in zip(m["issue_date"], end)]
    # HNX writes 0 for "not given" on bonds that pay coupons (BIDV, Becamex ...): 0 only for zero coupon
    zero = pd.to_numeric(m["initial_issued_rate"], errors="coerce").eq(0) & m["coupon_type"].ne("Zero coupon")
    m.loc[zero, "initial_issued_rate"] = ""
    return m[COLUMNS]


def check(b, m):
    """Totals per currency must equal face x quantity summed straight from bond_list."""
    errors = []
    if len(m) != len(b) or m["bond_code"].duplicated().any():
        errors.append(f"rows: bond_master {len(m)}, bond_list {len(b)}, "
                      f"duplicate codes {int(m['bond_code'].duplicated().sum())}")
    if (b["outstanding_quantity"].eq("") & b["status"].ne("Hết lưu hành")).any():
        errors.append("blank outstanding quantity on a bond that is not 'Hết lưu hành'")
    raw = pd.DataFrame({"ccy": b["currency"].replace(CURRENCY),
                        "out": [to_int(f) * to_int(q) for f, q in zip(b["face_value"], b["outstanding_quantity"])],
                        "iss": [to_int(f) * to_int(q) for f, q in zip(b["face_value"], b["issued_quantity"])]})
    want = raw.groupby("ccy")[["out", "iss"]].sum()
    got = m.groupby("currency")[["outstanding_value", "issued_value"]].sum()
    for ccy in want.index:
        if (got.loc[ccy, "outstanding_value"], got.loc[ccy, "issued_value"]) != \
                (want.loc[ccy, "out"], want.loc[ccy, "iss"]):
            errors.append(f"{ccy}: totals differ from bond_list")
    if m["sector"].eq(NO_SECTOR).any():
        print(f"note: {int(m['sector'].eq(NO_SECTOR).sum())} bonds without sector (issuer not in company_list)")
    return errors, want
