"""Parse the HTML that cbonds.hnx.vn returns and clean the tables (no network, no files).

The scrapers in src/io/web_*.py fetch the pages; everything that turns a page into rows lives here, so
it can be replayed on the pages stored in raw/ (the master step, src/steps/build_bond_master.py, does that for the bond list).
"""
import re
from urllib.parse import urljoin

import pandas as pd
from bs4 import BeautifulSoup

DATE_FMT = "%d-%m-%Y"
DATETIME_FMT = "%d-%m-%Y %H:%M"
DATE_COL = re.compile(r"^Ngày", re.I)                       # columns starting with "Ngày"
TOKEN_RE = re.compile(r'name="__RequestVerificationToken"\s+content="([^"]+)"')
TOTAL_RE = re.compile(r"Tổng số\s*([\d.,]+)\s*bản ghi")

# the list pages: url, id of the result table, and which columns are numbers
BOND_LIST_URL = "https://cbonds.hnx.vn/to-chuc-phat-hanh/danh-sach-trai-phieu"
BOND_LIST_TABLE = "tbBond"
BOND_LIST_NUM = re.compile(r"Khối lượng|^KL |Mệnh giá|Giá trị|Số lượng|Lãi suất|Kỳ hạn còn lại", re.I)

COMPANY_LIST_URL = "https://cbonds.hnx.vn/to-chuc-phat-hanh/danh-sach-doanh-nghiep"
COMPANY_LIST_TABLE = "tbCompanyProfiles"
COMPANY_LIST_NUM = re.compile(r"Vốn điều lệ", re.I)       # phone / fax stay as text (leading zeros)

CBONDS_URL = "https://cbonds.hnx.vn/to-chuc-phat-hanh/thong-tin-phat-hanh"
CBONDS_NUM = re.compile(r"Khối lượng|Mệnh giá|Giá trị|Số lượng|Lãi suất|Kỳ hạn còn lại", re.I)
CBONDS_DATE_KEY = "Ngày đăng tin"

NEWS_FILE_RE = re.compile(r"ViewFile(?:HNX)?\(\s*['\"]?([\d.]+)['\"]?\s*,\s*['\"]?(\d+)['\"]?")


def token_from_html(html):
    """The anti-forgery token of a page (its <meta> tag), or None."""
    m = TOKEN_RE.search(html)
    return m.group(1) if m else None


def uniq(cols):
    """Make duplicate column names unique (name, name_2, ...)."""
    seen, out = {}, []
    for c in cols:
        n = seen.get(c, 0)
        out.append(c if n == 0 else f"{c}_{n + 1}")
        seen[c] = n + 1
    return out


def _header(tbl):
    thead = tbl.find("thead")
    return thead.find_all("tr")[-1] if thead else tbl.find("tr")


def _body_rows(tbl):
    tbody = tbl.find("tbody")
    return tbody.find_all("tr") if tbody else tbl.find_all("tr")[1:]


def _read_table(tbl, attachment):
    """(columns as written, rows) of a <table>, 'no data' placeholder rows left out. attachment(column name in lower
    case, cell) -> text of a cell that holds a file link, or None for the cell's own text."""
    hrow = _header(tbl)
    cols = [c.get_text(" ", strip=True) for c in hrow.find_all(["th", "td"])] if hrow else []
    rows = []
    for tr in _body_rows(tbl):
        tds = tr.find_all("td")
        if len(tds) < 3:                    # "no data" placeholder row
            continue
        vals = [attachment(head.lower(), td) for head, td in zip(cols + [""] * len(tds), tds)]
        vals = [td.get_text(" ", strip=True) if v is None else v for v, td in zip(vals, tds)]
        rows.append((vals + [""] * len(cols))[:len(cols)])
    return cols, rows


def _links(page_url):
    """Attachment column ('đính kèm'): the absolute links joined by ' | '."""
    def read(head, td):
        links = [urljoin(page_url, a["href"]) for a in td.find_all("a", href=True)] if "đính kèm" in head else []
        return " | ".join(links) or None
    return read


def _news_file(head, td):
    """Attachment column of the news: '<ref id>|<table type>' read from the ViewFile(...) call."""
    if "file đính kèm" not in head:
        return None
    m = NEWS_FILE_RE.search(str(td))
    return f"{m.group(1)}|{m.group(2)}" if m else ""


def parse_list_table(html, table_id, page_url):
    """One page of a list (bond list, company list): (columns, rows, total reported by the page)."""
    soup = BeautifulSoup(html, "html.parser")
    m = TOTAL_RE.search(soup.get_text(" "))
    total = int(re.sub(r"\D", "", m.group(1))) if m else None
    tbl = soup.find("table", id=table_id) or soup.find("table")
    if tbl is None:
        return None, [], total
    cols, rows = _read_table(tbl, _links(page_url))
    return uniq(cols), rows, total


def parse_cbonds_tables(html, containers, page_url=CBONDS_URL):
    """Every <table> of the issuance page: {cols, rows, container}; container = id of the enclosing
    block that is a key of `containers` (or None)."""
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for tbl in soup.find_all("table"):
        cols, rows = _read_table(tbl, _links(page_url))
        if len(cols) < 3:
            continue
        container = next((p["id"] for p in tbl.parents if p.get("id") in containers), None)
        out.append({"cols": uniq(cols), "rows": rows, "container": container})
    return out


FOREIGN_SUFFIX = "-foreign"


def _row_keys(tbl):
    """Rows of a cbonds table as tuples of (posting date, company, bond code): the first columns
    after STT, which the domestic and the international tables share."""
    return {tuple(r[1:4]) for r in tbl["rows"]}


def misfiled_foreign(tables):
    """Containers of international tables whose rows are the rows of their domestic counterpart
    (same container id without '-foreign'). The search endpoint of cbonds.hnx.vn does this for
    'convert-result-foreign' (seen 2026-12-07): it sends the domestic conversions there, while the
    page itself (GET) shows the real international ones."""
    by_id = {t["container"]: t for t in tables if t["container"]}
    out = set()
    for cid, t in by_id.items():
        dom = by_id.get(cid[:-len(FOREIGN_SUFFIX)]) if cid.endswith(FOREIGN_SUFFIX) else None
        if dom and t["rows"] and dom["rows"] and _row_keys(t) == _row_keys(dom):
            out.add(cid)
    return out


def parse_news_tables(html):
    """Every <table> of the news fragment: {id, cols, rows, total}; the attachment column becomes
    '<ref id>|<table type>' read from the ViewFile(...) call."""
    soup = BeautifulSoup(html, "html.parser")
    totals = [int(re.sub(r"\D", "", x)) for x in TOTAL_RE.findall(soup.get_text(" "))]
    out = []
    for tbl in soup.find_all("table"):
        cols, rows = _read_table(tbl, _news_file)
        if len(cols) < 3:
            continue
        out.append({"id": tbl.get("id"), "cols": cols, "rows": rows})
    for k, t in enumerate(out):
        t["total"] = totals[k] if k < len(totals) else None
    return out


# ---------------------------------------------------------------- cleaning
def clean_table(df, num_col, keep_time=True):
    """Dates -> dd-mm-yyyy (hh:mm kept when keep_time), columns matching num_col -> numbers.
    Unparseable values stay as they are."""
    df = df.copy()
    for c in df.columns:
        col = df[c].astype(str).str.strip()
        if DATE_COL.search(c):
            with_time = pd.to_datetime(col, format="%d/%m/%Y %H:%M", errors="coerce")
            date_only = pd.to_datetime(col, format="%d/%m/%Y", errors="coerce")
            df[c] = (with_time.dt.strftime(DATETIME_FMT if keep_time else DATE_FMT)
                     .fillna(date_only.dt.strftime(DATE_FMT)).fillna(col))
        elif num_col.search(c):
            num = col.str.replace(",", "", regex=False).str.replace(r"[^\d.\-]", "", regex=True)
            val = pd.to_numeric(num, errors="coerce")
            df[c] = [(int(v) if float(v).is_integer() else v) if pd.notna(v) else o
                     for v, o in zip(val, col)]
        else:
            df[c] = col
    return df


def clean_news(df):
    """Posting date -> dd-mm-yyyy hh:mm; split the file column into ref id + table type."""
    df = df.copy()
    c = "Ngày đăng tin"
    if c in df.columns:
        col = df[c].astype(str).str.strip()
        d = pd.to_datetime(col, format="%d/%m/%Y %H:%M", errors="coerce")
        df[c] = d.dt.strftime(DATETIME_FMT).fillna(col)
    fc = "File đính kèm"
    if fc in df.columns:
        parts = df[fc].astype(str).str.split("|", n=1, expand=True)
        df["file_ref_id"] = parts[0]
        df["file_table_type"] = parts[1] if parts.shape[1] > 1 else ""
        df = df.drop(columns=[fc])
    return df


def list_frame(rows, cols, clean):
    """Rows of every page -> one table: duplicates (ignoring STT) dropped, cleaned, STT renumbered."""
    df = pd.DataFrame(rows, columns=cols)
    subset = [c for c in df.columns if c != "STT"]
    df = clean(df.drop_duplicates(subset=subset).reset_index(drop=True))
    if "STT" in df.columns:
        df["STT"] = range(1, len(df) + 1)
    return df


def bond_list_frame(rows, cols):
    return list_frame(rows, cols, lambda d: clean_table(d, BOND_LIST_NUM))


# ---------------------------------------------------------------- incremental update (cbonds)
def to_dt(series):
    """Parse posting dates from either the site format (dd/mm/yyyy) or the CSV format (dd-mm-yyyy)."""
    series = series.astype(str).str.strip()
    out = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    for f in ("%d/%m/%Y %H:%M", "%d/%m/%Y", "%d-%m-%Y %H:%M", "%d-%m-%Y"):
        out = out.fillna(pd.to_datetime(series, format=f, errors="coerce"))
    return out


def page_all_older(cols, rows, cutoff, date_col=CBONDS_DATE_KEY):
    """True if every row on the page has a posting date older than the cutoff."""
    if cutoff is None or date_col not in cols or not rows:
        return False
    j = cols.index(date_col)
    d = to_dt(pd.Series([r[j] for r in rows]))
    return bool(d.notna().all() and (d < cutoff).all())


def merge(old, new, cutoff, date_col=CBONDS_DATE_KEY):
    """Keep old rows posted before the cutoff, replace everything posted since with new rows.
    Returns (merged, old rows removed, new rows added), or None when the columns differ."""
    if list(old.columns) != list(new.columns) or date_col not in new.columns:
        return None
    keep_old = old[~(to_dt(old[date_col]) >= cutoff)]   # also keeps unparseable dates
    add_new = new[~(to_dt(new[date_col]) < cutoff)]
    merged = pd.concat([add_new, keep_old], ignore_index=True)
    subset = [c for c in merged.columns if c != "STT"]
    merged = merged.drop_duplicates(subset=subset)
    merged = (merged.assign(_k=to_dt(merged[date_col]))
                    .sort_values("_k", ascending=False, kind="mergesort", na_position="last")
                    .drop(columns="_k")
                    .reset_index(drop=True))
    if "STT" in merged.columns:
        merged["STT"] = [str(n) for n in range(1, len(merged) + 1)]
    return merged, len(old) - len(keep_old), len(add_new)
