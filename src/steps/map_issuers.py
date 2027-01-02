"""Step 'map-issuers': who issued each bond and which corporate group it belongs to (rules in
src/transform/entity_*.py).

Input : data/staging/company_list.csv   HNX company registry (ticker, name, former names)
        data/interim/bond_list_clean.csv bonds and their issuer name (clean-hnx)
        data/manual/issuers.csv       by hand, one row per bond_list issuer: standard company and group name
Output: data/interim/issuer_map.csv     one row per bond_list bond: bond_code, company_name, group_id, group_name
        data/manual/issuers.csv       a row added for a new issuer (standard name made by the machine,
                                        no group); existing rows are never changed

Usage:  python run.py map-issuers
"""
from src import paths as P
from src.step import Step

STEP = Step("map-issuers",
            inputs=(P.COMPANY_LIST, P.BOND_LIST_CLEAN, P.ISSUERS),
            outputs=(P.ISSUER_MAP,))


def main():
    import datetime

    from src.io.tables import read_csv, read_manual, write_csv
    from src.transform.hnx_columns import in_english
    from src.transform.issuer_map import build
    from src.transform.issuer_table import COLUMNS

    old = read_manual(P.ISSUERS, COLUMNS)
    em, companies = build(in_english(read_csv(P.COMPANY_LIST)), read_csv(P.BOND_LIST_CLEAN), old,
                          f"new on {datetime.date.today():%Y-%m-%d}: check the name, fill group_name")
    write_csv(em, P.ISSUER_MAP)
    if old is None or len(companies) != len(old):
        write_csv(companies, P.ISSUERS)
        print(f"{P.rel(P.ISSUERS)}: {len(companies) - (0 if old is None else len(old))} new rows")


if __name__ == "__main__":
    main()
