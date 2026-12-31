"""Scraper: disclosure news lists (periodic / irregular / other) on cbonds.hnx.vn
-> data/staging/news_periodic.csv, news_irregular.csv, news_other.csv.

Run with raw capture through:  python run.py pull-hnx news_list
(author: San Luong, 2026-11-23; parsing moved to src/transform/hnx_html.py since)
"""
import os

from src import paths
from src.io.tables import write_csv
from src.io.web_paging import all_pages, table_index, with_value
from src.io.web_session import TokenClient, ajax_headers, new_session, secure_ssl, text_of
from src.transform import hnx_html as H

PAGE_URL = "https://cbonds.hnx.vn/to-chuc-phat-hanh/tin-cong-bo"
API_URL = "https://cbonds.hnx.vn/to-chuc-phat-hanh/tin-cong-bo-x"
OUT_DIR = paths.STAGING            # data/staging (see src/paths.py)
PAGE_SIZE = 100
N_TABLES = 4
N_KEYS = 7

# position in the HTML -> output name. Table 3 is HNX's own bulletin (ViewFileHNX): excluded.
TABLES = {0: "news_periodic", 1: "news_irregular", 2: "news_other"}

VARIANTS = [("header CP-TOKEN", "CP-TOKEN", False),      # set by site.js ajaxSend
            ("cookie only", None, False), ("token in form body", None, True)]

parse_tables = H.parse_news_tables
clean = H.clean_news

s = None          # the HTTP session, set by main()
client = None     # its TokenClient


def post_once(cur_pages, rec_sizes, extra_headers, in_body):
    data = [("keysSearch[]", "")] * N_KEYS
    data += [("currentPages[]", p) for p in cur_pages]
    data += [("numberRecord[]", n) for n in rec_sizes]
    if in_body:
        data.append(("__RequestVerificationToken", client.token))
    headers = ajax_headers(PAGE_URL, "application/x-www-form-urlencoded; charset=UTF-8")
    headers.update(extra_headers)
    return text_of(lambda: s.post(API_URL, data=data, headers=headers, timeout=60), f"pages {cur_pages}")


def post_raw(cur_pages, rec_sizes):
    """POST the paging state of all 4 tables; find a working auth variant on first use."""
    return client.send(lambda hdr, in_body: post_once(cur_pages, rec_sizes, hdr, in_body))


def detect_mapping(base):
    """Find which numberRecord index and which currentPages index control each table."""
    ones, tens = [1] * N_TABLES, [10] * N_TABLES
    rec_map = table_index(N_TABLES, base, lambda i: parse_tables(post_raw(ones, with_value(N_TABLES, i, PAGE_SIZE, 10))),
                          lambda t, b: len(t["rows"]) != len(b["rows"]))
    page_map = table_index(N_TABLES, base, lambda i: parse_tables(post_raw(with_value(N_TABLES, i, 2, 1), tens)),
                           lambda t, b: t["rows"] and b["rows"] and t["rows"][0] != b["rows"][0])
    return rec_map, page_map


def fetch_all(k, ip, ir):
    """Fetch every page of table k using currentPages index ip and numberRecord index ir."""
    def fetch(page):
        t = parse_tables(post_raw(with_value(N_TABLES, ip, page, 1), with_value(N_TABLES, ir, PAGE_SIZE, 10)))
        return (t[k]["cols"], t[k]["rows"], t[k]["total"]) if k < len(t) else (None, [], None)
    return all_pages(fetch, PAGE_SIZE)


def main(session=None, argv=None):
    global s, client
    secure_ssl()
    s = session or new_session()
    client = TokenClient(s, PAGE_URL, VARIANTS)
    os.makedirs(OUT_DIR, exist_ok=True)
    client.refresh()

    base_html = post_raw([1] * N_TABLES, [10] * N_TABLES)
    base = parse_tables(base_html)
    if len(base) != N_TABLES:
        open(paths.DEBUG_NEWS, "w", encoding="utf-8").write(base_html)
        raise SystemExit(f"Expected {N_TABLES} tables, found {len(base)}. "
                         f"Saved data/qa/debug_news.txt, please send its first 1500 characters.")
    print("Tables on the page:")
    for k, t in enumerate(base):
        print(f" [{k}] id={t['id']} | {len(t['cols'])} cols | total={t['total']}")

    rec_map, page_map = detect_mapping(base)
    print("numberRecord index by table:", rec_map)
    print("currentPages index by table:", page_map)

    results = []
    for k, name in TABLES.items():
        if k not in rec_map or k not in page_map:
            print(f"!! Could not detect paging indexes for table {k}, skipping")
            results.append((name, 0, None, "SKIPPED"))
            continue
        print(f"\n== [{k}] {name}")
        cols, rows, total = fetch_all(k, page_map[k], rec_map[k])
        if not rows:
            results.append((name, 0, total, "empty"))
            continue
        if total and len(rows) < total:
            results.append((name, len(rows), total, "INCOMPLETE: file left unchanged"))
            continue
        df = H.list_frame(rows, cols, clean)
        path = paths.staging(f"{name}.csv")
        write_csv(df, path, quiet=True)
        results.append((name, len(df), total, path))

        title_col = "Tiêu đề tin"
        if title_col in df.columns:
            print("   title keyword counts:")
            for kw in ["lãi suất", "gia hạn", "chậm", "kéo dài", "thanh toán gốc lãi", "bất thường"]:
                n = int(df[title_col].str.contains(kw, case=False, na=False).sum())
                print(f"     {kw!r}: {n}")

    print("\nSummary:")
    for name, n, total, path in results:
        print(f" {n:>6} rows (page reported {total}) | {name} | {path}")
    if any(r[3] in ("SKIPPED", "INCOMPLETE: file left unchanged") for r in results):
        raise SystemExit("some tables were not fetched completely (see above)")


if __name__ == "__main__":
    main()
