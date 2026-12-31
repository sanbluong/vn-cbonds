"""Step 'build-bond-month': bond x month roll-forward from HNX events, with every break recorded
(rules in src/transform/bond_month.py).

Usage:  python run.py build-bond-month
"""
from src import paths as P
from src.step import Step

STEP = Step("build-bond-month",
            inputs=(P.BOND_MASTER, P.BOND_LIST_CLEAN, P.RELEASE_CLEAN, P.REPURCHASE_CLEAN, P.REPURCHASE_INTL_CLEAN, P.TERMS_HISTORY, P.RAW_MANIFEST),
            outputs=(P.BOND_MONTH, P.ROLLFORWARD_BREAKS))


def main():
    import sys

    import pandas as pd

    from src.io.manifest import snapshot_date
    from src.io.tables import read_csv, write_csv, write_parquet
    from src.transform.bond_month import FLOWS, build, check, prepare

    asof = pd.Timestamp(snapshot_date("bond_list"))
    m = read_csv(P.BOND_MASTER)
    prepared = prepare(m, read_csv(P.RELEASE_CLEAN), [read_csv(P.REPURCHASE_CLEAN), read_csv(P.REPURCHASE_INTL_CLEAN)],
                       read_csv(P.TERMS_HISTORY), read_csv(P.BOND_LIST_CLEAN))
    bm, breaks = build(prepared, asof)
    errors = check(prepared[0], bm, asof)
    if errors:
        sys.exit("bond_month check FAILED:\n  " + "\n  ".join(errors))
    bm = bm.drop(columns=FLOWS)
    write_parquet(bm, P.BOND_MONTH)
    print(f"-> {P.rel(P.BOND_MONTH)} ({len(bm)} rows)")
    write_csv(breaks, P.ROLLFORWARD_BREAKS)
    if len(breaks):
        s = breaks.groupby(["currency", "reason"])["break_value"].agg(["size", "sum"])
        print(s.to_string())


if __name__ == "__main__":
    main()
