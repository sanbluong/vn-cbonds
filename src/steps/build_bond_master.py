"""Step 'build-bond-master': bond master (one row per bond) from the raw bond-list pages + built tables
(rules in src/transform/bond_master.py).

Usage:  python run.py build-bond-master
"""
from src import paths as P
from src.step import Step
from src.steps.build_payment_ledger import CALENDAR_INPUTS

STEP = Step("build-bond-master",
            inputs=CALENDAR_INPUTS + (P.BOND_LIST, P.COMPANY_LIST, P.ISSUER_MAP, P.CONVERSION_CLEAN,
                                      P.CONVERSION_INTL_CLEAN),
            outputs=(P.BOND_MASTER, P.TERMS_HISTORY))


def load_bond_list():
    """The bond list of the last 'pull-hnx bond_list' run, parsed from the stored HTML pages (no request
    is sent); must equal data/staging/bond_list.csv cell for cell."""
    import sys

    from src.io.manifest import last_fetch_run
    from src.io.tables import read_csv
    from src.transform.bond_master import bond_list_from_pages, compare_with_staging

    pages, fetched = last_fetch_run("bond_list")
    if pages is None:
        sys.exit("raw/manifest.csv has no complete bond_list fetch (the last one failed or was stopped?): "
                 "run  python run.py pull-hnx bond_list  again")
    raw = bond_list_from_pages(open(P.from_rel(p), encoding="utf-8").read() for p in pages)
    diff = compare_with_staging(raw, read_csv(P.BOND_LIST))
    if diff:
        sys.exit(f"raw bond_list pages ({fetched}) and data/staging/bond_list.csv differ ({diff}): "
                 "re-run  python run.py pull-hnx bond_list  or restore the staging file")
    print(f"bond list read from {len(pages)} raw pages of {fetched}: {len(raw)} rows, = staging")
    return raw


def main():
    import sys

    from src.io.tables import read_csv, write_csv
    from src.transform.bond_master import build, check
    from src.transform.hnx_columns import in_english

    from src.steps.build_payment_ledger import calendar

    load_bond_list()                          # raw pages = data/staging/bond_list.csv, or stop
    b = read_csv(P.BOND_LIST_CLEAN)           # with the checked hand fixes (step clean-hnx)
    _, bonds, th, _ = calendar()
    th = th.drop(columns="last_seen")         # used by the typo rule only: no step reads it
    write_csv(th, P.TERMS_HISTORY, quiet=True)
    print(f"-> {P.rel(P.TERMS_HISTORY)} ({len(th)} maturity versions)")
    import pandas as pd

    from src.io.manifest import snapshot_date
    rep = pd.concat([read_csv(P.REPURCHASE_CLEAN), read_csv(P.REPURCHASE_INTL_CLEAN)], ignore_index=True)
    conv = pd.concat([read_csv(P.CONVERSION_CLEAN), read_csv(P.CONVERSION_INTL_CLEAN)], ignore_index=True).fillna("")
    m = build(b, bonds.fillna(""), read_csv(P.ISSUER_MAP), in_english(read_csv(P.COMPANY_LIST)), rep,
              f"{snapshot_date('bond_list'):%Y-%m-%d}", conv)
    errors, want = check(b, m)
    if errors:
        sys.exit("bond_master check FAILED:\n  " + "\n  ".join(errors))
    write_csv(m, P.BOND_MASTER)
    live = m[m["outstanding_value"] > 0]
    print(f"outstanding: {len(live)} bonds; per currency = bond_list: "
          + ", ".join(f"{c} {v:,}" for c, v in want["out"].items()))


if __name__ == "__main__":
    main()
