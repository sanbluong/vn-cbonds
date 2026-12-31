"""VSDC list pages: session token, record count, table rows. Pure (text in, values out).

The list "Công cụ nợ và trái phiếu doanh nghiệp" (https://vsdc.vn/vi/ibl) loads its table with
POST /vi/ibl/search, JSON body {SearchKey, CurrentPage, RecordOnPage, OrderBy, OrderType}; the server
answers 400 unless the request carries the page's token in a header named __VPToken (from
<meta name="__VPToken" content="...">). It returns 10 rows a page whatever RecordOnPage says.

SearchKey = issuerId|code|stockType|market|status|lang|term|issueMonth|maturityMonth|issuer|bondType
stockType is always "2,4" (as the page sends it); the last field picks the bond type (see BOND_TYPES).
"""
import html as _html
import math
import re

BOND_TYPES = {1: "Trái phiếu Chính phủ", 2: "Trái phiếu được Chính phủ bảo lãnh", 3: "Tín phiếu Kho bạc",
              4: "Trái phiếu khác", 5: "Trái phiếu doanh nghiệp phát hành ra công chúng",
              6: "Trái phiếu Chính quyền địa phương", 7: "Trái phiếu doanh nghiệp riêng lẻ"}
PUBLIC = 5
PAGE_SIZE = 10
LIST_COLUMNS = ["vsdc_code", "isin", "issuer", "term", "issue_date", "maturity_date", "quantity", "status",
                "detail_id"]


def search_key(bond_type=PUBLIC, lang="VI"):
    return f"||2,4|||{lang}|||||{bond_type}"


def list_body(page, bond_type=PUBLIC):
    """JSON body of POST /vi/ibl/search for one list page (no token: it goes in a header)."""
    return {"SearchKey": search_key(bond_type), "CurrentPage": int(page), "RecordOnPage": PAGE_SIZE,
            "OrderBy": "", "OrderType": ""}


def vp_token(page_html):
    """The __VPToken of the list page, or None."""
    m = re.search(r'name="__VPToken"\s+content="([^"]+)"', page_html) or \
        re.search(r'__VPToken"\s*content="([^"]+)"', page_html)
    return m.group(1) if m else None


def list_total(fragment):
    """Number of records the list says it has ('Hiển thị: 1 - 10 / 212 bản ghi'), or None."""
    m = re.search(r"/\s*(\d+)\s*bản ghi", _html.unescape(fragment))
    return int(m.group(1)) if m else None


def page_count(total):
    return math.ceil(total / PAGE_SIZE) if total else 0


def _cell(td):
    return _html.unescape(re.sub(r"<[^>]+>", "", td)).strip()


def list_rows(fragment):
    """Table rows of one list answer: dicts with LIST_COLUMNS (text as shown; detail_id from the code's link)."""
    rows = []
    for tr in re.findall(r"<tr[\s\S]*?</tr>", fragment):
        tds = [_cell(td) for td in re.findall(r"<td[\s\S]*?</td>", tr)]
        link = re.search(r'href="/s-detail/(\d+)"', tr)
        if len(tds) >= 9 and link:
            rows.append(dict(zip(LIST_COLUMNS, tds[1:9] + [link.group(1)])))
    return rows


# ---------------------------------------------------------------- detail page /vi/s-detail/<id>
# Fields: label (as shown, without the colon) -> column. Seen on all 212 public bonds, 2026-12-20.
DETAIL_FIELDS = {
    "Tên Tổ chức đăng ký chứng khoán": "issuer", "Tên chứng khoán": "bond_name", "Mã chứng khoán": "vsdc_code",
    "Mã ISIN": "isin", "Loại chứng khoán": "bond_type", "Mệnh giá": "face_value_text",
    "Giấy chứng nhận ĐKCK": "certificate", "Tổng số chứng khoán đăng ký": "registered_text",
    "Hình thức phát hành": "offer_form", "Lãi suất": "rate_text", "Cách thức trả lãi": "coupon_text",
    "Kỳ hạn": "term", "Ngày phát hành": "issue_date", "Ngày đáo hạn": "maturity_date",
    "Nơi quản lý tại VSDC": "vsdc_office",
}
REGISTRATION_COLUMNS = ["seq", "round", "reason", "quantity", "certificate", "date"]
_FIELD = re.compile(r'class="col-md-4 col-sm-6 item-info">\s*([^<]*?)\s*:?\s*</div>\s*'
                    r'<div class="col-md-8 col-sm-6 item-info item-info-main"[^>]*>([\s\S]*?)</div>')
MULTILINE = ("rate_text", "coupon_text")      # shown with white-space:pre-wrap: line breaks kept


def _text(s, keep_lines=False):
    t = _html.unescape(re.sub(r"<[^>]+>", " ", s))
    if keep_lines:
        return "\n".join(re.sub(r"[ \t\r\f\v]+", " ", x).strip() for x in t.split("\n")).strip()
    return re.sub(r"\s+", " ", t).strip()


def vn_int(s):
    """'12.000.000' / '-944' / '100.000 đồng' -> int (dots are thousands separators); None when no digits."""
    m = re.search(r"-?\s*[\d.]+", str(s))
    if not m:
        return None
    digits = m.group(0).replace(" ", "").replace(".", "")
    return int(digits) if digits.strip("-") else None


def detail_fields(page_html):
    """{column: text} of the detail page's fields (DETAIL_FIELDS); unknown labels are kept under their label."""
    out = {}
    for label, value in _FIELD.findall(page_html):
        label = _html.unescape(label).strip().rstrip(":").strip()
        col = DETAIL_FIELDS.get(label, label)
        out[col] = _text(value, keep_lines=col in MULTILINE)
    if "face_value_text" in out:
        out["face_value"] = vn_int(out["face_value_text"])
    if "registered_text" in out:
        out["registered_quantity"] = vn_int(out["registered_text"])
    return out


def registrations(page_html):
    """Rows of the 'Thông tin đăng ký chứng khoán' table: the first registration and every change after it
    (negative quantity = part cancelled: repurchase before maturity, conversion). The 'Tổng cộng' row is left out.

    None when the table is there but empty (SHB410030 on 2026-12-20: no history, only the total field), which is
    not the same as no change: callers must not read it as zero. Raises ValueError when the tab is missing or a
    row of the table cannot be read, so a layout change never passes as 'no history'."""
    m = re.search(r'id="Detail_TCPH_TTDKCK"[\s\S]*?</table>', page_html)
    if not m:
        raise ValueError("registration tab (Detail_TCPH_TTDKCK) not found")
    body = re.search(r"<tbody>([\s\S]*?)</tbody>", m.group(0))
    rows = []
    for tr in re.findall(r"<tr>([\s\S]*?)</tr>", body.group(1) if body else ""):
        cells = [_text(td) for td in re.findall(r"<td[\s\S]*?</td>", tr)]
        if cells and cells[0].startswith("Tổng cộng"):
            continue
        if len(cells) != 6 or not cells[0].isdigit() or vn_int(cells[3]) is None:
            raise ValueError(f"registration row cannot be read: {cells}")
        seq, rnd, reason, qty, cert, date = cells
        rows.append(dict(zip(REGISTRATION_COLUMNS, [int(seq), rnd, reason, vn_int(qty), cert, date])))
    return rows or None


def registration_status(rows, total, registered):
    """'ok' when the rows add up to the table's total and to the 'Tổng số chứng khoán đăng ký' field,
    'absent' when the page has no rows (None), else 'mismatch'."""
    if rows is None:
        return "absent"
    s = sum(r["quantity"] for r in rows)
    return "ok" if s == total == registered else "mismatch"


def registration_total(page_html):
    """The table's 'Tổng cộng' quantity, or None."""
    m = re.search(r'id="SUM_SL_DKCK">([^<]*)<', page_html)
    return vn_int(m.group(1)) if m else None


# ---------------------------------------------------------------- news list of the detail page
NEWS_COLUMNS = ["news_id", "title", "updated"]
_NEWS = re.compile(r'<h3><a href="/ad/(\d+)">([\s\S]*?)</a></h3>\s*<div class="time-news">([\s\S]*?)</div>')


def news_items(page_html):
    """VSDC notices listed on a bond's detail page (block divlistArticlesTCPH_TCDK): dicts news_id, title,
    updated ('YYYY-MM-DD' of 'Cập nhật ngày dd/mm/yyyy - hh:mm:ss'). Only the notices the page lists."""
    m = re.search(r'id="divlistArticlesTCPH_TCDK"([\s\S]*?)</ul>', page_html)
    out = []
    for nid, title, when in _NEWS.findall(m.group(1) if m else ""):
        d = re.search(r"(\d{2})/(\d{2})/(\d{4})", when)
        out.append({"news_id": nid, "title": _text(title),
                    "updated": f"{d.group(3)}-{d.group(2)}-{d.group(1)}" if d else None})
    return out


def redemption_signal(title):
    """'cancel' for a notice that the whole bond is cancelled ('<code>: Hủy đăng ký trái phiếu', 'Huỷ ...',
    'Hủy chứng khoán đăng ký'), 'buyback_all' for 'mua lại toàn bộ' (the whole bond bought back early), else ''.
    A partial cancellation ('hủy 1 phần', 'một phần') is not a signal: the registration table has it."""
    t = title.lower().replace("huỷ", "hủy")
    if re.search(r"(1|một) phần", t):
        return ""
    if "mua lại toàn bộ" in t:
        return "buyback_all"
    if re.search(r"hủy (đăng ký|chứng khoán đăng ký)", t):
        return "cancel"
    return ""
