"""VBMA monthly report list (https://vbma.org.vn/vi/reports/monthly?page=N): which PDF is which month.

Each card links its PDF under /storage/reports/<MonthYYYY>/<file>.pdf, where <MonthYYYY> is the month of the
upload, not of the report. Seen 2026-12-20:
    /storage/reports/December2026/VIE_Báo cáo tháng 11_cn.pdf     (report 11/2026, uploaded 12/2026)
    /storage/reports/December2026/VIE_Báo cáo tháng 4_cn.pdf      (report 4/2026, uploaded late, 12/2026)
    /storage/reports/January2026/VBMA_BAO CAO TTTP THANG 12 2025.pdf
Report month = the number after "tháng"/"THANG"; year = the year written after it, else the upload year,
minus one when that month is after the upload month (a December report uploaded in January).
"""
import html as _html
import re
from urllib.parse import unquote, urljoin

ORIGIN = "https://vbma.org.vn"
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                      "September", "October", "November", "December"], start=1)}
_PDF = re.compile(r'href="([^"]*/storage/reports/[^"]+\.pdf)"', re.I)
_UPLOAD = re.compile(r"/storage/reports/([A-Za-z]+)(\d{4})/")
_MONTH = re.compile(r"th(?:á|a)ng\s*(\d{1,2})(?:\D+(\d{4}))?", re.I)


def report_month(url):
    """'YYYY-MM' of the report a PDF link holds, or None when the name does not say."""
    name = unquote(url)
    up = _UPLOAD.search(name)
    m = _MONTH.search(name.rsplit("/", 1)[-1])
    if not m:
        return None
    month = int(m.group(1))
    if not 1 <= month <= 12:
        return None
    if m.group(2):
        year = int(m.group(2))
    elif up and up.group(1) in MONTHS:
        year = int(up.group(2)) - (1 if month > MONTHS[up.group(1)] else 0)
    else:
        return None
    return f"{year:04d}-{month:02d}"


def report_links(page_html):
    """[(report month or None, absolute PDF url)] in page order, Vietnamese reports only, no repeats."""
    out, seen = [], set()
    for href in _PDF.findall(page_html):
        url = urljoin(ORIGIN, _html.unescape(href))
        name = unquote(url)
        if url in seen or ("/VIE_" not in name and "BAO CAO" not in name.upper()):
            continue
        seen.add(url)
        out.append((report_month(url), url))
    return out
