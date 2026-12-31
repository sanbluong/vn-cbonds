"""Paging shared by the cbonds.hnx.vn scrapers (no request is sent from here: each scraper passes its own)."""
import time

MAX_PAGES = 3000
SLEEP = 1.0              # seconds between pages


def all_pages(fetch, page_size, old_enough=lambda cols, rows: False):
    """Every page of one list. fetch(page) -> (columns, rows, total the page reports or None).
    Ends at an empty page, a repeated page (the server sends the last one again), a short page, the reported total,
    or when old_enough(columns, rows) says so. -> (columns, all rows, total)."""
    cols, rows_all, total, seen_first = None, [], None, set()
    for page in range(1, MAX_PAGES + 1):
        c, rows, t = fetch(page)
        total = t or total
        if not rows or tuple(rows[0]) in seen_first:
            break
        seen_first.add(tuple(rows[0]))
        cols = c
        rows_all += rows
        print(f"   page {page}: {len(rows)} rows (total {len(rows_all)}{f'/{total}' if total else ''})")
        if len(rows) < page_size or (total and len(rows_all) >= total) or old_enough(cols, rows):
            break
        time.sleep(SLEEP)
    return cols, rows_all, total


def with_value(n, i, value, default):
    """[default] * n with `value` at position i: the paging state of a page that holds several tables."""
    return [value if j == i else default for j in range(n)]


def table_index(n, base, probe, changed):
    """Which position of the paging state drives which table: {table: position}. probe(i) = the tables after changing
    position i only; changed(new table, base table) -> bool. A position counts when it moves exactly one table."""
    out = {}
    for i in range(n):
        t = probe(i)
        moved = [k for k in range(len(base)) if changed(t[k], base[k])] if len(t) == len(base) else []
        if len(moved) == 1:
            out.setdefault(moved[0], i)
        time.sleep(0.5)
    return out
