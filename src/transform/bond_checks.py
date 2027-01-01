"""Checks of data/final/private_bond_master.csv against sources it was NOT built from.

1. Stock-flow reconciliation, per bond: outstanding (bond list) should equal
       issued quantity - quantity repurchased (repurchase + repurchase_intl, rows not "Hết hiệu lực")
   or 0 once the bond has matured (maturity strictly before the snapshot date).
   Every bond that does not reconcile gets one reason code:
     repurchase_rows_missing_last_report_matches  the latest repurchase report states the
                                                  remaining quantity = outstanding, but earlier
                                                  repurchase rows are missing from the table
     retired_early_without_repurchase_report      status "Hết lưu hành" before maturity and no
                                                  (complete) repurchase report
     reduction_without_repurchase_record          outstanding below issued, no repurchase row at
                                                  all (e.g. buy-backs before 2021, conversions)
     outstanding_above_expected                   more outstanding than issued - repurchased
     matured_but_outstanding                      maturity passed, quantity still outstanding
2. Row invariants (flagged, never corrected): outstanding_gt_issued, issue_not_before_maturity,
   retired_but_outstanding, duplicate_code, invalid_face_value (VND: < 100,000 or not a multiple
   of 100,000; other currencies: <= 0); repurchase_chain_break (left after one buyback != left + bought of
   the next), repurchased_gt_issued; probably extended before HNX showed it (dates not changed):
   code_year_not_maturity (maturity year in the code != first maturity seen), buyback_after_maturity.
   A buyback posted twice (same bond, date, quantity) counts once.
   -> data/qa/check_stock_flow.csv: one row per bond with a reconciliation reason or a flag.

(pure: the step src/steps/check_tables.py reads and writes)
Usage:  python run.py check-tables
"""
import pandas as pd

from src.text import norm_code


def reconcile(bm, repurchases, asof):
    """Stock-flow reasons and row flags per bond. repurchases = [repurchase, repurchase_intl]."""
    rp = pd.concat(repurchases, ignore_index=True)
    rp = rp[rp["status"].ne("Hết hiệu lực")].copy()
    rp["code"] = rp["bond_code"].map(norm_code)
    rp["qty"] = pd.to_numeric(rp["quantity_bought_back"], errors="coerce").fillna(0)
    rp["left"] = pd.to_numeric(rp["quantity_after_buyback"], errors="coerce")
    rp["date"] = pd.to_datetime(rp["buyback_date"], format="%d-%m-%Y", errors="coerce")
    rp["posted"] = pd.to_datetime(rp["posted_date"], format="%d-%m-%Y", errors="coerce")
    # the same buyback posted twice (same bond, date, quantity): keep the latest posting
    rp = rp.sort_values("posted").drop_duplicates(["code", "date", "qty"], keep="last")
    rp = rp.sort_values(["code", "date", "posted"])
    # balance chain: what was left after one buyback = what was left before the next (left + bought)
    prev_left = rp.groupby("code")["left"].shift()
    chain_break = rp.loc[prev_left.notna() & rp["left"].notna() & (prev_left != rp["left"] + rp["qty"]), "code"]
    repurchased = rp.groupby("code")["qty"].sum()
    last_left = rp[rp["left"].ge(0)].sort_values(["date", "posted"]).groupby("code")["left"].last()

    r = pd.DataFrame({"bond_code": bm["bond_code"], "status": bm["status"]})
    code = bm["bond_code"].map(norm_code)
    face = bm["face_value"].astype("int64")
    r["issued_qty"] = bm["issued_value"].astype("int64") // face          # value = face x quantity
    r["outstanding_qty"] = bm["outstanding_value"].astype("int64") // face
    r["repurchased_qty"] = code.map(repurchased).fillna(0).astype("int64")
    r["last_reported_remaining"] = code.map(last_left)
    from src.transform.bond_master import contract_maturity
    mat = pd.to_datetime(bm["contract_maturity"] if "contract_maturity" in bm else contract_maturity(bm))
    r["matured"] = mat < pd.Timestamp(asof)
    r["expected_outstanding"] = (r["issued_qty"] - r["repurchased_qty"]).clip(lower=0).where(~r["matured"], 0)
    r["difference"] = r["outstanding_qty"] - r["expected_outstanding"]
    # probably extended before HNX showed it: the maturity year in the code differs from the first
    # maturity seen, or a buyback is dated after the contractual maturity
    from src.transform.schedule_terms import code_maturity_year
    issue = pd.to_datetime(bm["issue_date"], errors="coerce")
    first_mat = pd.to_datetime(bm["maturity_date"], errors="coerce")
    code_year = pd.Series([code_maturity_year(c, i.date() if pd.notna(i) else None)
                           for c, i in zip(bm["bond_code"], issue)], index=bm.index)
    last_buyback = code.map(rp.groupby("code")["date"].max())

    def reason(x):
        if x["difference"] == 0:
            return ""
        if x["matured"] and x["outstanding_qty"] > 0:
            return "matured_but_outstanding"
        if x["status"] == "Hết lưu hành" and x["outstanding_qty"] == 0:
            return "retired_early_without_repurchase_report"
        if pd.notna(x["last_reported_remaining"]) and x["last_reported_remaining"] == x["outstanding_qty"]:
            return "repurchase_rows_missing_last_report_matches"
        if x["difference"] < 0 and x["repurchased_qty"] == 0:
            return "reduction_without_repurchase_record"
        if x["difference"] > 0:
            return "outstanding_above_expected"
        return "reduction_partly_unrecorded"
    r["recon_reason"] = r.apply(reason, axis=1)

    vnd = bm["currency"].eq("VND")
    flags = {
        "outstanding_gt_issued": r["outstanding_qty"] > r["issued_qty"],
        "issue_not_before_maturity": pd.to_datetime(bm["issue_date"]) >= mat,
        "retired_but_outstanding": bm["status"].eq("Hết lưu hành") & (r["outstanding_qty"] > 0),
        "duplicate_code": code.duplicated(keep=False),
        "invalid_face_value": (face <= 0) | (vnd & ((face < 100_000) | (face % 100_000 != 0))),
        "repurchase_chain_break": code.isin(set(chain_break)),
        "repurchased_gt_issued": r["repurchased_qty"] > r["issued_qty"],
        "code_year_not_maturity": code_year.notna() & first_mat.notna() & (code_year != first_mat.dt.year),
        "buyback_after_maturity": last_buyback.notna() & (last_buyback > mat),
    }
    r["invariant_flags"] = ""
    for name, hit in flags.items():
        r.loc[hit, "invariant_flags"] = r.loc[hit, "invariant_flags"].map(lambda s: f"{s};{name}" if s else name)
    return r, {k: int(v.sum()) for k, v in flags.items()}
