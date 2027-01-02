"""Made-up rows for the tests of the quality rules: typed by hand, never random, never written to data/.

6 private bonds (outstanding, extended, overdue, settled, partly repaid, foreign currency), 3 public bonds (on VSDC, in
the VBMA file only, a code also in the private part)."""
import pandas as pd

from src.transform import late_status

BLANK = {"maturity_change": "", "currency": "VND"}


def tables():
    """The tables quality_rules.table_errors() reads."""
    master = pd.DataFrame([{**BLANK, "bond_code": c, **x} for c, x in (
        ("LIVE1", {}), ("EXT1", {"maturity_change": "extend"}), ("LATE1", {}), ("DONE1", {}),
        ("PART1", {"maturity_change": "buyback"}), ("USD1", {"currency": "USD"}))])
    status = {"LIVE1": "outstanding", "EXT1": "extended", "LATE1": "overdue_unpaid", "DONE1": "settled",
              "PART1": "outstanding", "USD1": "outstanding"}
    month = pd.DataFrame([{"bond_code": c, "month": m, "status": s} for c, s in status.items()
                          for m in ("2026-11", "2026-12")])
    terms = pd.DataFrame({"bond_code": ["EXT1", "EXT1", "LIVE1"], "terms_version": ["0", "1", "0"]})
    ledger = pd.DataFrame({"bond_code": ["LIVE1", "LATE1", "EXT1"], "event_type": ["coupon", "late_notice", "extend_notice"]})
    public = pd.DataFrame({"bond_code": ["PUBV1", "PUBB1"], "month": "2026-12"})      # DONE1 is public too: kept private
    market = pd.concat([month[["bond_code", "month"]].assign(segment="private"), public.assign(segment="public")],
                       ignore_index=True)
    issuers = pd.DataFrame({"bond_code": list(status), "group_name": ""})
    news = pd.DataFrame({"file_ref_id": ["1", "2"], "label": ["payment_late", "extend"]})
    return {"bond_master": master, "bond_month": month, "terms_history": terms, "payment_ledger": ledger,
            "market_bond_month": market, "issuer_map": issuers, "news_classified": news}


COMPANY = "CTCP Mẫu A"


def reminders():
    """One row that waits and one that does not, for each reminder of quality_rules.review_items()."""
    return {
        "late_status": pd.DataFrame([{**dict.fromkeys(late_status.COLUMNS, ""), "bond_code": b, "issuer": COMPANY, "question": q,
                                      "status": s, "news": "2026-12-08 09:00 | x"}
                                     for b, q, s in (("LATE1", late_status.PAID, ""), ("LIVE1", late_status.LATE, ""),
                                                     ("DONE1", late_status.PAID, "paid"), ("EXT1", late_status.SILENT, ""))]),
        "issuers": pd.DataFrame({"issuer_id": ["MAUB", "MAUA"], "company_name": ["CTCP Mẫu B", COMPANY],
                                   "note": ["new on 2027-01-05: check the name, fill group_name", ""]}),
        "corrections": pd.DataFrame({"table": "bond_list", "row_key": ["LIVE1", "EXT1"], "column": "tenor",
                                       "hnx_value": "2577 Năm", "rule": "tenor_number_too_big", "checked": ["", "y"]}),
        "public_match": pd.DataFrame({"vsdc_code": ["PUBV1", "PUBV2", "PUBV3"], "vbma_row": ["7", "8", ""],
                                      "match_tier": ["loose", "code", ""], "used": ["False", "True", "False"]}),
    }
