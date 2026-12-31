"""Step 'build-public-master': one row per publicly offered bond (data/final/public_bond_master.csv).

    python run.py build-public-master

Columns: PUBLIC_MASTER_COLUMNS (src/paths.py); rules (VSDC first, VBMA fills gaps): src/transform/public_*.py
bond_master.py. The table holds fields of the VBMA history file, so it is not in git.
"""
from src import paths as P
from src.step import Step

STEP = Step("build-public-master", optional=True,
            inputs=(P.VSDC_BOND_LIST, P.VSDC_BOND_DETAIL, P.VBMA_HISTORY, P.PUBLIC_MATCH),
            outputs=(P.PUBLIC_BOND_MASTER,))


def main():
    from src.io.tables import read_csv, write_csv
    from src.steps.match_public import sides
    from src.transform.public_bond_master import master
    v, b, _, _ = sides()
    links = read_csv(P.PUBLIC_MATCH)
    links = links.assign(used=links["used"].eq("True"), vbma_row=links["vbma_row"].replace("", None),
                         vsdc_code=links["vsdc_code"].replace("", None))
    links["vbma_row"] = links["vbma_row"].astype("Int64")
    out = master(v, b, links, list(P.PUBLIC_MASTER_COLUMNS))
    if out["code"].isna().any() or out["code"].duplicated().any():
        raise SystemExit("build-public-master: a row without a code, or a code twice")
    write_csv(out, P.PUBLIC_BOND_MASTER)
    year = out["issue_date"].str[:4]
    print(out.groupby(year)["source"].value_counts().unstack(fill_value=0).to_string())


if __name__ == "__main__":
    main()
