"""VBMA monthly report (PDF, text layer): headline public-offering totals and the issue list in Appendix 2 ('Phụ lục 2').

Input: the text of each PDF page (native text layer, read by the caller). Pure.

Headline, page 1 and the corporate-bond page (seen 06-11/2026):
    "... trong tháng 9/2026 đã có 38 đợt phát hành ... và 5 đợt phát hành ra công chúng đạt 4,917 tỷ đồng."
    "... 57,955 tỷ đồng được phát hành ra công chúng."              (year to date)
Phụ lục 2 "TRÁI PHIẾU DOANH NGHIỆP PHÁT HÀNH TRONG THÁNG M/YYYY": one line per cell, columns
    issuer (1+ lines) | sector | value (bn VND) | code | method | issue date | rate (1+ lines) | term (years)
The code and the method may share a line ("FNACPO2631001 CÔNG CHÚNG"). Dates are written d/m/yyyy or m/d/yyyy
in the same table ("9/14/2026"): read as the reading whose month is the report month.
Numbers: headline "4,917" (comma = thousands); appendix "1099.955" (dot = decimal).
"""
import re

APPENDIX_COLUMNS = ["issuer", "sector", "value_bn", "code", "method", "issue_date_text", "issue_date", "date_read",
                    "rate", "term_years"]
_METHOD = re.compile(r"^(?:(\S+)\s+)?(RIÊNG LẺ|CÔNG CHÚNG|QUỐC TẾ)$")
_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")
_DATE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def headline(pages):
    """{'month': 'YYYY-MM', 'issues', 'value_bn' (all methods), 'public_issues', 'public_value_bn',
    'public_ytd_bn' (year to date)}; None where not found."""
    t = "\n".join(pages)
    flat = re.sub(r"\s+", " ", t)
    out = {"month": None, "issues": None, "value_bn": None, "public_issues": None, "public_value_bn": None,
           "public_ytd_bn": None}
    m = re.search(r"trong tháng (\d{1,2})/(\d{4}) đã có", flat)
    if m:
        out["month"] = f"{int(m.group(2)):04d}-{int(m.group(1)):02d}"
    m = re.search(r"đã có (\d+) đợt phát hành trái phiếu với tổng giá trị ([\d,]+(?:\.\d+)?) tỷ", flat)
    if m:
        out["issues"], out["value_bn"] = int(m.group(1)), float(m.group(2).replace(",", ""))
    m = re.search(r"(\d+) đợt phát hành ra công chúng đạt ([\d,]+(?:\.\d+)?) tỷ", flat)
    if m:
        out["public_issues"], out["public_value_bn"] = int(m.group(1)), float(m.group(2).replace(",", ""))
    m = re.search(r"([\d,]+(?:\.\d+)?) tỷ đồng được phát hành ra công chúng", flat)
    if m:
        out["public_ytd_bn"] = float(m.group(1).replace(",", ""))
    return out


def date_reading(text, month):
    """('YYYY-MM-DD', how) for an Appendix 2 date; how = 'dmy' or 'mdy' (the reading whose month is the report
    month `month`, 'YYYY-MM'), 'same' (day = month: both readings agree), 'unread' (no reading fits: date None).
    A bond disclosed late (issued the month before) whose date reads both ways would be taken in the report
    month: the match step compares these dates with VSDC and the VBMA file."""
    m = _DATE.match(str(text).strip())
    if not m:
        return None, "unread"
    a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    want = int(month[5:]) if month else None
    if a == b and 1 <= a <= 12:
        return f"{y:04d}-{a:02d}-{a:02d}", "same"
    for day, mon, how in ((a, b, "dmy"), (b, a, "mdy")):
        if 1 <= mon <= 12 and 1 <= day <= 31 and (want is None or mon == want):
            return f"{y:04d}-{mon:02d}-{day:02d}", how
    return None, "unread"


def _appendix_lines(page):
    lines = [x.strip() for x in page.split("\n") if x.strip()]
    for k, x in enumerate(lines):          # the rows start after the last header cell "(năm)"
        if x == "(năm)":
            return lines[k + 1:]
    return []


def appendix_rows(pages, month):
    """Rows of Appendix 2 (all methods), dicts with APPENDIX_COLUMNS plus 'page'. Raises ValueError when a row
    cannot be read (a cell missing), so a layout change never passes silently."""
    rows = []
    for no, page in enumerate(pages):
        if "PHÁT HÀNH TRONG THÁNG" not in page:
            continue
        lines = _appendix_lines(page)
        anchors = [k for k, x in enumerate(lines) if _METHOD.match(x)]
        start = 0
        for i, k in enumerate(anchors):
            code_inline, method = _METHOD.match(lines[k]).groups()
            code_at = k if code_inline else k - 1
            code = code_inline or lines[k - 1]
            value_at, sector_at = code_at - 1, code_at - 2
            end = anchors[i + 1] if i + 1 < len(anchors) else len(lines)
            term_at = next((j for j in range(k + 2, end) if _NUMBER.match(lines[j])), None)
            if sector_at < start or term_at is None or not _NUMBER.match(lines[value_at]):
                raise ValueError(f"page {no + 1}: row with code '{code}' cannot be read")
            rows.append({"issuer": " ".join(lines[start:sector_at]), "sector": lines[sector_at],
                         "value_bn": float(lines[value_at]), "code": code, "method": method,
                         "issue_date_text": lines[k + 1],
                         "issue_date": date_reading(lines[k + 1], month)[0],
                         "date_read": date_reading(lines[k + 1], month)[1],
                         "rate": " ".join(lines[k + 2:term_at]), "term_years": float(lines[term_at]),
                         "page": no + 1})
            start = term_at + 1
    return rows
