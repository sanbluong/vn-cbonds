"""
Build the bond-level payment calendar (read by the steps 'build-bond-master' and 'build-payment-ledger').

Inputs:
  data/staging/bond_list.csv         master terms: issue/maturity date, coupon method + frequency,
                                     face value, issued/outstanding quantity, issue rate, status
  data/staging/release.csv           rate type (fixed / floating / combined), coupon type (coupon / zero)
  data/staging/repurchase(_intl).csv early redemptions (date, remaining value) -> notional over time
  data/interim/news_classified.csv   bonds with a rate reset / change notice: their rate is not fixed

Returns (no file is written here):
  rows   one row per coupon and principal due (the step 'build-payment-ledger' writes them to data/final/payment_ledger.csv);
         a principal row with in_force=False is a maturity that a later version replaced (extension in lieu of payment)
  bonds  one row per bond: terms used (read by bond_master and the ledger summary)
  th     maturity versions per bond, from dated table snapshots (release.csv at issuance,
         repurchase.csv at each buyback, bond_list) -> data/final/terms_history.csv (step 'build-bond-master')

Conventions (decisions recorded in docs/data_guide.md section 4):
  * Terms versions: every distinct maturity seen in release/repurchase/bond_list is a
    version, ordered by the date it was first seen. The coupon cycle is anchored on the ORIGINAL
    maturity, so an extension keeps the original calendar; the current maturity ends it.
  * Missing coupon frequency ("Khác") is imputed when all bonds of the same issuer issued within
    365 days state the same frequency (leave-one-out accuracy 96.5%).
  * Coupon dates are generated BACKWARD from maturity (short first stub when the tenor is not a
    multiple of the coupon period).
  * pay_date_adj = next Vietnamese business day
    (Mon-Fri, not a public holiday from the `holidays` package).
  * Principal is a bullet at maturity on the notional remaining after reported repurchases.
  * No coupon is due for a period that starts after the bond was bought back in full, and no
    principal when nothing is left at a maturity.
  * Interest amounts are not computed: most would be estimates and nothing reads them (removed 2026-12-29).

(pure: src/steps/build_payment_ledger.py calendar() reads the inputs; the steps 'build-bond-master' and 'build-payment-ledger' write)
"""
import pandas as pd

from src.text import norm_code
from src.transform.schedule_calendar import d, next_business_day, parse_period, period_dates
from src.transform.schedule_notional import notional_at, notional_steps


def sibling_frequency(same_issuer, issue):
    """Coupon frequency shared by every bond of the issuer issued within 365 days of `issue`, else None. Leave-one-out
    on bonds with a stated frequency: right 96.5% of the time (3,544 bonds)."""
    if same_issuer is None:
        return None
    near = same_issuer["_iss"].map(lambda t: t is not None and abs((t - issue).days) <= 365)
    fr = same_issuer.loc[near, "coupon_period"].unique()
    return parse_period(fr[0]) if len(fr) == 1 else None


def coupon_points(issue, mat, orig_mat, coupon_type, method, per):
    """Boundaries of the coupon periods; [] when no coupon can be dated (zero coupon, frequency not known)."""
    if coupon_type == "Zero coupon":
        return []
    if method == "Một lần khi đến hạn":
        return [issue, mat]
    if per is None:
        return []
    # a maturity within 31 days of the current one is treated as a typo, not as the
    # original calendar (e.g. TLPCH2126001: 31/12 in release.csv, 30/12 elsewhere)
    moved = orig_mat and issue < orig_mat and abs((orig_mat - mat).days) > 31
    return period_dates(issue, mat, per, orig_mat if moved else mat)


def build(asof, b, rel, reps, floaters, hist):
    """-> (schedule rows, one row per bond, terms history). b = bond_list (blanks as NaN); the other
    arguments are the lookups of src/transform/schedule_terms.py (floaters = codes with a rate notice)."""
    # siblings for frequency imputation: same issuer, periodic coupon with a stated frequency
    sib = b[b["coupon_period"].notna() & b["coupon_method"].isin(
        ["Định kỳ - Cuối kỳ", "Định kỳ - Đầu kỳ"])].copy()
    sib["_iss"] = sib["issue_date"].map(d)
    sib_by_issuer = {k: g for k, g in sib.groupby("issuer")}
    rows, bonds, th_rows = [], [], []

    def due(kind, start, end, sched, notional, in_force=True):
        rows.append({"bond_code": x["bond_code"], "event_type": kind, "period_start": start, "period_end": end,
                     "scheduled_date": sched, "pay_date_adj": next_business_day(sched), "notional": notional,
                     "in_force": in_force})

    for x in b.to_dict("records"):
        code = norm_code(x["bond_code"])
        issue, mat = d(x["issue_date"]), d(x["maturity_date"])
        vers = hist.get(code, [])
        orig_mat = vers[0]["maturity"] if vers else mat
        cur_v = next((v["terms_version"] for v in vers if v["maturity"] == mat), len(vers) - 1)
        th_rows += [{"bond_code": x["bond_code"], **v, "in_force": v["terms_version"] == cur_v} for v in vers]
        r = rel.loc[code] if code in rel.index else None
        coupon_type = None if r is None else r["interest_type"]
        rate_type = None if r is None or pd.isna(r["rate_type"]) else r["rate_type"]
        rate_src = "release" if rate_type else None
        if rate_type is None and code in floaters:
            rate_type, rate_src = "Thả nổi", "inferred_from_rate_notices"
        bonds.append({"bond_code": x["bond_code"], "issuer": x["issuer"], "issue_date": issue, "maturity_date": mat,
                      "rate_type": rate_type, "rate_type_source": rate_src, "coupon_type": coupon_type,
                      "original_maturity_observed": orig_mat})
        if issue is None or mat is None or mat <= issue:
            continue                              # dates unusable: nothing can be scheduled

        face, qty, qty_out = (pd.to_numeric(x[c], errors="coerce") for c in ("face_value", "issued_quantity", "outstanding_quantity"))
        steps = notional_steps(face * qty if pd.notna(face) and pd.notna(qty) else None, reps.get(code))
        method = x["coupon_method"] if isinstance(x["coupon_method"], str) else ""
        per = parse_period(x["coupon_period"])
        if per is None and method in ("Khác", ""):
            per = sibling_frequency(sib_by_issuer.get(x["issuer"]), issue)
        pts = coupon_points(issue, mat, orig_mat, coupon_type, method, per)
        for s, e in zip(pts[:-1], pts[1:]):
            left = notional_at(steps, s)
            if left != 0:                         # 0: bought back in full before the period, nothing is due
                due("coupon", s, e, s if method == "Định kỳ - Đầu kỳ" else e, left)
        # principal at maturity on what is left (a bond still running: bond_list, the latest snapshot)
        running = mat > asof and pd.notna(qty_out) and pd.notna(face)
        left = qty_out * face if running else notional_at(steps, mat)
        if left != 0:
            due("principal", None, mat, mat, left)
        # maturities that a later version replaced: the principal that was due then
        for v in vers:
            old = v["maturity"]
            if v["terms_version"] == cur_v or old == mat or v["change"] == "possible_typo":
                continue
            if notional_at(steps, old) != 0:      # 0: bought back in full before that maturity, nothing extended
                due("principal", None, old, old, notional_at(steps, old), in_force=False)
    sched = pd.DataFrame(rows)
    sched["notional"] = pd.to_numeric(sched["notional"], errors="coerce").round().astype("Int64")
    return sched, pd.DataFrame(bonds), pd.DataFrame(th_rows)
