"""Scraper: issuance results, repurchases, conversions, warrants (domestic + international) on
cbonds.hnx.vn -> data/staging/release.csv, repurchase.csv, conversion.csv, warrant.csv, *_intl.csv.
Update mode by default (last N days merged into the existing CSV); --full refetches everything.

Run with raw capture through:  python run.py pull-hnx cbonds [--full] [--days=N]
(author: San Luong, 2026-11-22; parsing moved to src/transform/hnx_html.py since)
"""
import os, sys

import pandas as pd

from src import paths
from src.io.tables import read_csv, write_csv
from src.io.web_paging import all_pages, table_index, with_value
from src.io.web_session import TokenClient, ajax_headers, new_session, secure_ssl, text_of
from src.transform import hnx_html as H

URL = H.CBONDS_URL
N_TABLES = 12            # number of tables the page sends in its payload
PAGE_SIZE = 100
OUT_DIR = paths.STAGING            # data/staging (see src/paths.py)

LOOKBACK_DAYS = 180      # incremental window, based on "Ngày đăng tin"
STOP_AFTER_OLD_PAGES = 2 # stop after N consecutive pages fully older than the cutoff
DATE_KEY_COL = H.CBONDS_DATE_KEY
KEEP_TIME = False         # keep hh:mm in "Ngày đăng tin" (False -> date only)

# page container id -> output file name
TAB_BY_CONTAINER = {
    "release-result": "release",
    "repurchase-result": "repurchase",
    "swap-result": "swap",
    "right-result": "warrant",
    "convert-result": "conversion",
    "buyback-result": "pre_repurchase",
    "before-convert-result": "pre_swap",
    "release-result-foreign": "release_intl",
    "repurchase-result-foreign": "repurchase_intl",
    "swap-result-foreign": "swap_intl",
    "right-result-foreign": "warrant_intl",
    "convert-result-foreign": "conversion_intl",
}
# tables we do not need
SKIP_CONTAINERS = {"buyback-result", "before-convert-result"}

BASE_HEADERS = ajax_headers(URL, "application/x-www-form-urlencoded; charset=UTF-8")

s = None          # the HTTP session, set by main()
client = None     # its TokenClient (only the token is used: it always goes in the body)


def parse_args(argv):
    """--full (refetch everything), --days=N (override the lookback window) -> (full, days)."""
    days = LOOKBACK_DAYS
    for a in argv:
        if a.startswith("--days="):
            days = int(a.split("=", 1)[1])
    return "--full" in argv, days


def post_raw(pages, sizes, retry=True):
    """POST the paging state of all tables; renew the token once if rejected."""
    data = [("searchKeys[]", "")] * 4
    data += [("arrCurrentPage[]", p) for p in pages]
    data += [("arrNumberRecord[]", n) for n in sizes]
    data.append(("__RequestVerificationToken", client.token))
    txt = text_of(lambda: s.post(URL + "/tim-kiem", data=data, headers=BASE_HEADERS, timeout=60), f"pages {pages}")
    if retry and ("Unauthorized" in txt[:200] or "time-out" in txt[:200]):
        client.refresh()
        return post_raw(pages, sizes, retry=False)
    return txt


def parse_tables(html):
    return H.parse_cbonds_tables(html, TAB_BY_CONTAINER, URL)


def clean(df):
    return H.clean_table(df, H.CBONDS_NUM, keep_time=KEEP_TIME)


def fetch_all(k, i, cutoff=None):
    """Fetch pages of table k (position in the HTML) driven by payload index i -> (columns, rows).
    With a cutoff, stop once STOP_AFTER_OLD_PAGES consecutive pages are fully older."""
    old_pages = 0

    def fetch(page):
        t = parse_tables(post_raw(with_value(N_TABLES, i, page, 1), with_value(N_TABLES, i, PAGE_SIZE, 10)))
        return (t[k]["cols"], t[k]["rows"], None) if k < len(t) else (None, [], None)

    def old_enough(cols, rows):
        nonlocal old_pages
        old_pages = old_pages + 1 if H.page_all_older(cols, rows, cutoff, DATE_KEY_COL) else 0
        if old_pages < STOP_AFTER_OLD_PAGES:
            return False
        print("   reached data older than cutoff, stopping")
        return True
    return all_pages(fetch, PAGE_SIZE, old_enough)[:2]


def page_tables(base):
    """The search endpoint fills some international tables with the domestic rows; for those, take the table the page
    itself (GET) shows: first page only, no paging. -> {container: table, or None when the page has no other one}."""
    misfiled = H.misfiled_foreign(base)
    if not misfiled:
        return {}
    shown = {t["container"]: t for t in parse_tables(client.html) if t["container"]}
    wrong = H.misfiled_foreign(list(shown.values()))
    out = {cid: None if cid in wrong else shown.get(cid) for cid in sorted(misfiled)}
    for cid, t in out.items():
        if t is None:
            print(f" !! {cid}: search sends the domestic rows and the page has no other table: not saved")
        else:
            note = " (10 rows or more: may be only the first page)" if len(t["rows"]) >= 10 else ""
            print(f" !! {cid}: search sends the domestic rows; using the page's table, {len(t['rows'])} rows{note}")
    return out


def print_tables(base, names, mapping, from_page):
    print("\nTables:")
    for k, tb in enumerate(base):
        n, cid = len(tb["rows"]), tb["container"]
        how = ("from the page (GET), search result is domestic" if cid in from_page else
               f"paged (index {mapping[k]})" if k in mapping else
               "complete on page 1" if n < 10 else "paging index NOT detected, only 10 rows")
        print(f" [{k}] {'SKIP ' if cid in SKIP_CONTAINERS else 'fetch'} | {names[k]} | {len(tb['cols'])} cols | "
              f"{n} rows on page 1 | {how}")


def fetch_table(k, tb, name, index, page_table, full, cutoff):
    """One table -> (table to write or None, rows, note, state); state = 'failed', 'new' (a file that did not exist)
    or ''. index = its payload index (None: not found), page_table = the table to take from the page instead."""
    path = paths.staging(f"{name}.csv")
    exists = os.path.exists(path)
    old = read_csv(path) if exists and not full and page_table is None else None    # page table: replace the file
    if old is not None and DATE_KEY_COL not in old.columns:
        old = None
    n_old = 0 if old is None else len(old)
    print(f"\n== [{k}] {name} ({'full' if old is None else 'incremental'})")
    if page_table is not None:
        cols, rows = page_table["cols"], page_table["rows"]
    elif index is not None:
        cols, rows = fetch_all(k, index, None if old is None else cutoff)
    elif len(tb["rows"]) >= 10:
        print("   !! paging index not detected: only the first 10 rows could be fetched")
        return None, n_old, "FAILED (paging index not detected)", "failed"
    else:
        cols, rows = tb["cols"], tb["rows"]
    if not rows:
        print("   (no rows fetched)")
        return None, n_old, "-" if old is None else "unchanged", ""

    new = clean(pd.DataFrame(rows, columns=cols).drop_duplicates()).astype(str)
    if old is None:
        print(f"   -> {name}.csv: {len(new)} rows{'' if exists else ' (NEW FILE)'}")
        # a new file: a table HNX had left empty until now (e.g. swap, swap_intl)
        note = "" if exists else " !! NEW FILE: no later step reads it yet"
        return new, len(new), f"{name}.csv (full){note}", "" if exists else "new"
    res = H.merge(old, new, cutoff, DATE_KEY_COL)
    if res is None:
        print("   !! columns differ from the existing file. Run with --full.")
        return None, n_old, "FAILED (columns changed)", "failed"
    merged, removed, added = res
    print(f"   -> {name}.csv: {len(merged)} rows (replaced {removed} old rows in window with {added})")
    return merged, len(merged), f"{name}.csv (window: -{removed} old, +{added} new)", ""


def main(session=None, argv=None):
    global s, client
    full, lookback = parse_args(sys.argv[1:] if argv is None else argv)
    secure_ssl()
    s = session or new_session()
    client = TokenClient(s, URL, [])
    os.makedirs(OUT_DIR, exist_ok=True)
    cutoff = pd.Timestamp.now().normalize() - pd.Timedelta(days=lookback)
    print(f"Mode: {'FULL refetch' if full else f'incremental, window = last {lookback} days (since {cutoff:%d-%m-%Y})'}")
    client.refresh()

    ones = [1] * N_TABLES
    base = parse_tables(post_raw(ones, [10] * N_TABLES))
    print(f"Found {len(base)} tables in the HTML (payload has {N_TABLES} indexes).")
    from_page = page_tables(base)
    mapping = table_index(N_TABLES, base, lambda i: parse_tables(post_raw(ones, with_value(N_TABLES, i, PAGE_SIZE, 10))),
                          lambda t, b: len(t["rows"]) != len(b["rows"]))
    names = [TAB_BY_CONTAINER.get(t["container"], f"table_{k}") for k, t in enumerate(base)]
    print_tables(base, names, mapping, from_page)

    # every table is fetched first and written only when none failed: release, repurchase, ... stay one snapshot
    results, tables, by_state = [], {}, {"failed": [], "new": [], "": []}
    for k, (tb, name) in enumerate(zip(base, names)):
        cid = tb["container"]
        if cid in SKIP_CONTAINERS:
            continue
        if cid in from_page and from_page[cid] is None:
            results.append((name, 0, "NOT SAVED (search sends the domestic rows)"))
            continue
        df, n, note, state = fetch_table(k, tb, name, mapping.get(k), from_page.get(cid), full, cutoff)
        results.append((name, n, note))
        by_state[state].append(name)
        if df is not None:
            tables[name] = df

    print("\nSummary:")
    for name, n, note in results:
        print(f" {n:>7} rows | {name} | {note}")
    if by_state["failed"]:
        raise SystemExit(f"\n{', '.join(by_state['failed'])} failed: no file written (data/staging/ unchanged)")
    for name, df in tables.items():
        write_csv(df, paths.staging(f"{name}.csv"), quiet=True)
    print(f"\n{len(tables)} files written to data/staging/")
    if by_state["new"]:
        print(f"\n!! WARNING: HNX now has rows in table(s) never fetched before: {', '.join(by_state['new'])}. "
              f"They are saved in data/staging/ but no step (clean-hnx, master, ...) reads them yet.")


if __name__ == "__main__":
    main()
