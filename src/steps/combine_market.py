"""Step 'combine-market': HNX private placements + public bonds by month (data/final/market_bond_month.parquet,
column segment = private / public). No request.

    python run.py combine-market

A code in both parts is kept in the private segment only and listed in data/qa/market_overlap.csv
(src/transform/public_market.py); the step stops if a bond would still be counted twice or the table breaks a rule
of src/transform/quality_rules.py.
The public rows come partly from the VBMA history file, so the table is not in git.
"""
from src import paths as P
from src.step import Step

STEP = Step("combine-market", optional=True,
            inputs=(P.BOND_MONTH, P.PUBLIC_BOND_MONTH, P.PUBLIC_BOND_MASTER),
            outputs=(P.MARKET_BOND_MONTH, P.MARKET_OVERLAP))


def main():
    import sys

    import pandas as pd

    from src.io.tables import read_csv, write_csv, write_parquet
    from src.transform.public_market import market_month, overlap
    from src.transform.quality_rules import table_errors
    priv, pub = pd.read_parquet(P.BOND_MONTH), pd.read_parquet(P.PUBLIC_BOND_MONTH)
    both = overlap(priv["bond_code"].unique(), pub["bond_code"].unique())
    ms = read_csv(P.PUBLIC_BOND_MASTER).set_index("code")
    ov = pd.DataFrame({"bond_code": both, "kept_in": "private",
                       "public_source": [ms.loc[c, "source"] for c in both],
                       "vsdc_status": [ms.loc[c, "vsdc_status"] for c in both],
                       "public_issued_value": [ms.loc[c, "issued_value"] for c in both]})
    write_csv(ov, P.MARKET_OVERLAP)
    try:
        out = market_month(priv, pub, drop=both)
    except ValueError as e:
        sys.exit(f"market: {e}")
    errors = table_errors({"market_bond_month": out})
    if errors:
        sys.exit("the built table breaks a rule:\n  " + "\n  ".join(errors))
    write_parquet(out, P.MARKET_BOND_MONTH)
    last = out[out["month"].eq(out["month"].max())]
    print(f"-> {P.rel(P.MARKET_BOND_MONTH)} ({len(out)} rows); {out['month'].max()} outstanding (bn, own currency): "
          f"{(last.groupby('segment')['closing_value'].sum() / 1e9).round(0).to_dict()}; "
          f"in both parts, kept private: {both}")


if __name__ == "__main__":
    main()
