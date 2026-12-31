"""Scraper: list of issuers (Danh sách doanh nghiệp) on cbonds.hnx.vn -> data/staging/company_list.csv.

Run with raw capture through:  python run.py pull-hnx company_list
(author: San Luong, 2026-11-22; the fetching is in web_list_page.py, the parsing in src/transform/hnx_html.py)
"""
from src import paths
from src.io.web_list_page import fetch_list
from src.transform import hnx_html as H

# SearchKeys = [keyword, company type, industry, from date, to date,
#               rating agency, rating note]; the page default leaves all of them empty.
SEARCH_KEYS = ["", "", "", "", "", "", ""]


def to_frame(rows, cols):
    return H.list_frame(rows, cols, lambda d: H.clean_table(d, H.COMPANY_LIST_NUM))


def main(session=None, argv=None):
    df = fetch_list(session, H.COMPANY_LIST_URL, H.COMPANY_LIST_TABLE, SEARCH_KEYS, to_frame, paths.COMPANY_LIST)
    for c in ("Loại hình doanh nghiệp", "Lĩnh vực hoạt động"):
        if c in df.columns:
            print(f"\nRows by '{c}':")
            print(df[c].value_counts().head(10).to_string())


if __name__ == "__main__":
    main()
