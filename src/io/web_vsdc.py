"""Fetch from VSDC (vsdc.vn): public corporate bond list and one detail page per bond (REQUESTS TO VSDC).

Run only through `python run.py pull-public vsdc` (src/steps/pull_public.py), which hands in a
RawSession on raw/public/: every answer is kept byte for byte and logged in raw/public/manifest.csv.
This module writes no other file; the pages are read later from raw/public/ (step 2 of the plan).

One run = the list page (token), every list page of bond type 5, then the detail page of every bond in that
list (unless --list-only). PAUSE seconds between requests. Any answer other than 200 stops the run (the run
ends 'failed' and is never used: src/io/manifest.py complete_run).
"""
import time

from src.io.web_session import text_of
from src.transform.vsdc_html import PUBLIC, list_body, list_rows, list_total, page_count, vp_token

ORIGIN = "https://vsdc.vn"
LIST_PAGE = ORIGIN + "/vi/ibl"
SEARCH = ORIGIN + "/vi/ibl/search"
DETAIL = ORIGIN + "/vi/s-detail/{}"
PAUSE = 1.5


def plan(n_bonds, list_only=False):
    """Requests of one run for a list of n_bonds: (list page GETs, search POSTs, detail GETs)."""
    return 1, page_count(n_bonds), 0 if list_only else n_bonds


def main(session, argv=()):
    list_only = "--list-only" in argv
    page = text_of(lambda: session.get(LIST_PAGE, timeout=30), LIST_PAGE)
    token = vp_token(page)
    if not token:
        raise SystemExit("VSDC: __VPToken not found on the list page")
    headers = {"__VPToken": token, "Content-Type": "application/json;charset=utf-8",
               "X-Requested-With": "XMLHttpRequest", "Referer": LIST_PAGE}

    def search(p):
        time.sleep(PAUSE)
        return text_of(lambda: session.post(SEARCH, json=list_body(p, PUBLIC), headers=headers, timeout=30),
                       f"VSDC list page {p}")

    first = search(1)
    total = list_total(first)
    if total is None:
        raise SystemExit("VSDC: record count not found on list page 1")
    rows = list_rows(first)
    for p in range(2, page_count(total) + 1):
        rows += list_rows(search(p))
    ids = list(dict.fromkeys(r["detail_id"] for r in rows))
    print(f"VSDC list: {total} records said, {len(rows)} rows read, {len(ids)} detail pages")
    if len(rows) != total:
        raise SystemExit(f"VSDC: the list says {total} records but {len(rows)} rows were read")
    if list_only:
        return
    for k, did in enumerate(ids, 1):
        time.sleep(PAUSE)
        text_of(lambda: session.get(DETAIL.format(did), timeout=30), f"VSDC detail {did}")
        if k % 25 == 0:
            print(f"  {k}/{len(ids)} detail pages")
