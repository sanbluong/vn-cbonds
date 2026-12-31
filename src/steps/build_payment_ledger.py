"""Step 'build-payment-ledger': one row per payment due (coupon / principal) with what happened to it.

Builds the payment calendar of every bond (rules in src/transform/schedule_*.py), then attaches the late-payment,
cure and completion notices and the extensions (rules in src/transform/payment_ledger.py). Summary text in
src/report/payment_summary.py.

Usage:  python run.py build-payment-ledger [--asof YYYY-MM-DD]
--asof defaults to the date bond_list was last fetched (raw/manifest.csv), not a file date.
"""
from src import paths as P
from src.step import Step

CALENDAR_INPUTS = (P.BOND_LIST_CLEAN, P.RELEASE_CLEAN, P.REPURCHASE_CLEAN, P.REPURCHASE_INTL_CLEAN, P.NEWS_CLASSIFIED,
                   P.RAW_MANIFEST)

STEP = Step("build-payment-ledger",
            inputs=CALENDAR_INPUTS + (P.COMPANY_LIST, P.BOND_MASTER),
            outputs=(P.LEDGER, P.PAYMENT_SUMMARY))


def inputs(asof):
    """Every input of the build, read exactly as the schedule always read them (blanks as NaN)."""
    import os

    import pandas as pd

    from src.io.tables import read_csv_nan
    from src.transform import schedule_terms as T

    b, release, repurchase = (read_csv_nan(p) for p in (P.BOND_LIST_CLEAN, P.RELEASE_CLEAN, P.REPURCHASE_CLEAN))
    reps = T.repurchases(pd.concat([repurchase, read_csv_nan(P.REPURCHASE_INTL_CLEAN)], ignore_index=True))
    floaters = T.rate_notice_codes(read_csv_nan(P.NEWS_CLASSIFIED)) if os.path.exists(P.NEWS_CLASSIFIED) else set()
    hist = T.terms_history(b, asof, [("release", release), ("repurchase", repurchase)])
    return b, T.release_terms(release), reps, floaters, hist


def calendar(asof=None):
    """-> (payment rows, one row per bond, terms history, as-of date), as text with blanks as NaN
    (the form the next rules always read them in)."""
    from src.io.manifest import snapshot_date
    from src.transform.table_utils import as_text
    from src.transform.schedule_build import build
    from src.transform.schedule_calendar import VN_HOL

    asof = asof or snapshot_date("bond_list")
    if VN_HOL is None:
        print("WARNING: `holidays` not installed -> pay_date_adj skips weekends only (pip install holidays)")
    return *(as_text(t, na=True) for t in build(asof, *inputs(asof))), asof


def main():
    import argparse
    from datetime import date

    from src.io.tables import read_csv, read_csv_nan, write_csv, write_text
    from src.report.payment_summary import summary
    from src.transform.hnx_columns import in_english
    from src.transform.payment_ledger import COLUMNS, build

    ap = argparse.ArgumentParser()
    ap.add_argument("--asof", default=None, help="cut-off date (default: last bond_list fetch)")
    a = ap.parse_args()
    s, bonds, th, asof = calendar(date.fromisoformat(a.asof) if a.asof else None)
    from src.text import norm_code
    m = read_csv(P.BOND_MASTER)
    code = m["bond_code"].map(norm_code)
    full = m["maturity_change"].str.contains("buyback|conversion")
    ended = dict(zip(code[full], m.loc[full, "new_maturity_date"]))
    led, bonds, notes, unmapped = build(s, bonds, in_english(read_csv_nan(P.COMPANY_LIST)), read_csv(P.NEWS_CLASSIFIED), asof,
                                        ended, dict(zip(code, m["bond_code"])),
                                        set(th.loc[th["change"].eq("extension"), "bond_code"].map(norm_code)))
    write_csv(led[COLUMNS], P.LEDGER, quiet=True)
    # the summary shows the standard issuer names; the ledger rules above read the names as HNX writes them
    issuer = led["code"].map(dict(zip(code, m["issuer"]))).fillna(led["issuer"])
    write_text(P.PAYMENT_SUMMARY, summary(led.assign(issuer=issuer), bonds, notes, unmapped, asof))
    print(f"as of {asof} | -> {P.rel(P.LEDGER)}: {len(led)} rows, {len(bonds)} bonds")
    print(led.groupby(["event_type", "in_force"]).size().to_string())
    ex = led.attrs.get("extensions_excluded", [])
    print(f"extension notices no payment took: {int(led['event_type'].eq('extend_notice').sum())} bonds get an event row "
          f"(dated at the notice); {len(ex)} notices excluded (posted after a full buyback / conversion)")
    for e in ex:
        print(f"   excluded {e['code']} notice {e['file_ref_id']} {e['posted']}: {e['reason']}")
    print(f"-> {P.rel(P.PAYMENT_SUMMARY)}")


if __name__ == "__main__":
    main()
