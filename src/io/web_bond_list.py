"""Scraper: list of bonds (Danh sách trái phiếu) on cbonds.hnx.vn -> data/staging/bond_list.csv.

Run with raw capture through:  python run.py pull-hnx bond_list
(author: San Luong, 2026-11-22; the fetching is in web_list_page.py, the parsing in src/transform/hnx_html.py)
"""
from src import paths
from src.io.web_list_page import fetch_list
from src.transform import hnx_html as H

# SearchKeys = [bond code, issuer id, release date, depository id,
#               currency, status, rating agency, rating note]
# The page default only sets the status filter below (all other filters empty).
STATUS_KEYS = "41,42,6,5"
SEARCH_KEYS = ["", "", "", "", "", STATUS_KEYS, "", ""]


def main(session=None, argv=None):
    df = fetch_list(session, H.BOND_LIST_URL, H.BOND_LIST_TABLE, SEARCH_KEYS, H.bond_list_frame, paths.BOND_LIST)
    for c in df.columns:
        if "Tình trạng" in c:
            print("\nRows by status:")
            print(df[c].value_counts().to_string())


if __name__ == "__main__":
    main()
