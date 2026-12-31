"""Fetch VBMA monthly reports (vbma.org.vn): list pages, then the PDF of each month asked for (REQUESTS TO VBMA).

Run only through `python run.py pull-public vbma --since=YYYY-MM` (src/steps/pull_public.py),
which hands in a RawSession on raw/public/ (list pages -> raw/public/pages, PDFs -> raw/public/files).

The list is newest report month first (seen 2026-12-20: 11, 10, ..., 1 of 2026, then 12/2025, whatever the
upload month). Pages are read until one reaches a month before --since (or has no report), at most
MAX_PAGES. Every PDF of a month >= --since is downloaded; a link whose month cannot be read from its name is
reported and skipped.
"""
import time

from src.io.web_session import text_of
from src.transform.vbma_report_list import ORIGIN, report_links

LIST = ORIGIN + "/vi/reports/monthly?page={}"
PAUSE = 1.5
MAX_PAGES = 10


def since_of(argv):
    """'YYYY-MM' from --since=YYYY-MM (checked by fetch_public.parse_args)."""
    return next(a.split("=", 1)[1] for a in argv if a.startswith("--since="))


def main(session, argv=()):
    since = since_of(argv)
    wanted = []
    for p in range(1, MAX_PAGES + 1):
        if p > 1:
            time.sleep(PAUSE)
        links = report_links(text_of(lambda: session.get(LIST.format(p), timeout=30), f"VBMA list page {p}"))
        months = [m for m, _ in links if m]
        for m, url in links:
            if m is None:
                print(f"  month not readable, skipped: {url}")
            elif m >= since:
                wanted.append((m, url))
        if not months or min(months) < since:
            break
    print(f"VBMA: {len(wanted)} reports from {since}: {', '.join(m for m, _ in wanted)}")
    for m, url in wanted:
        time.sleep(PAUSE)
        r = session.get(url, timeout=120, raw_meta={"kind": "attachment", "link_name": m})
        if r.status_code != 200:
            raise SystemExit(f"VBMA report {m}: HTTP {r.status_code}")
