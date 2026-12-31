"""The whole market: HNX private placements and the public bonds in one bond x month table (segment column),
and the public bonds in the shape the dashboard builder (src/report/dashboard_data.py) reads.

A code in both parts (seen 2026-12-20: SHT119008, SHT119009, TNG119007, TSP119001, 2019 bonds HNX lists as
private and the VBMA file marks RIÊNG LẺ, while VSDC lists them with the public bonds; all settled) is kept
in the private segment only (decided 2026-12-20): it is never counted twice. overlap() lists them; the market step prints them.

Sector and group: those of the issuer in the HNX data when it is there (one company, one sector and group in every
view; decided 2026-12-22); else the VBMA sector of the bond mapped to the dashboard's HNX sector groups (SECTOR_MAP), or
'Other activities' when VBMA gives none (VSDC-only), and no group. Rate: the first '% number' of the rate text (VSDC, else VBMA:
0.09 = 9 %) of a fixed bond, or of the fixed first periods of a mixed one; none for a floating bond (initial_rate);
rate type from the words of the text (FLOAT_WORDS, FIXED_FIRST). A VBMA-only row takes the VSDC name of the same
issuer when there is one (same_issuer_names), and an issuer HNX also lists takes its HNX name
(hnx_issuer_names): one company, one name in every view. Pure.
"""
import re
import unicodedata

import pandas as pd

from src.text import norm_code

SEGMENTS = ("private", "public")
# VBMA sector -> HNX sector label used by the dashboard (src/report/dashboard_data.py SECT); others: 'Lĩnh vực khác'
SECTOR_MAP = {"NGÂN HÀNG": "Tổ chức tín dụng", "BẤT ĐỘNG SẢN": "Bất động sản", "CHỨNG KHOÁN": "Kinh doanh chứng khoán",
              "XÂY DỰNG": "Xây dựng", "NĂNG LƯỢNG": "Năng lượng", "TIỆN ÍCH": "Năng lượng",
              "CÔNG NGHIỆP": "Sản xuất", "NGUYÊN VẬT LIỆU": "Sản xuất", "NÔNG NGHIỆP, THỦY SẢN": "Sản xuất",
              "Y TẾ - DƯỢC PHẨM": "Sản xuất", "TIÊU DÙNG": "Thương mại, dịch vụ"}
# reference rate + margin: 'Lãi suất tham chiếu + 1,2%', 'BQLSTKCN 12M của CTG, BIDV ... + 1%' (VBMA)
FLOAT_WORDS = r"thả nổi|tham chiếu|lstc|lstk|biên độ|bình quân|trung bình cộng|cộng thêm|tiết kiệm|tiền gửi|huy động|tkcn|deposit"
# a fixed rate for the first periods: '02 kỳ hạn 06 tháng đầu tiên: 9,8%/năm', '12 KỲ ĐẦU: 0%/NĂM',
# 'Lãi suất áp dụng tại ngày phát hành là: 10,5%/năm'; not when its line names a reference rate or a margin
# ('5 năm đầu: Lãi suất tham chiếu + 2,5%', 'Biên độ 5 năm đầu: 2,8%': margins, see fixed_first)
FIXED_FIRST = r"(?:(?:kỳ|năm|tháng)[^%\n;.]{0,40}đầu|ngày phát hành)[^%\n;.]{0,30}?(\d+(?:[.,]\d+)?)\s*%"
MONTH_COLUMNS = ["month", "bond_code", "issue_source", "offer_type", "terms_version", "maturity_date", "status",
                 "remaining_tenor", "opening_value", "issued_value", "bought_value", "matured_value", "closing_value",
                 "break_value"]


def _low(text):
    """Lower-case text in composed Unicode (some VSDC texts come decomposed: 'tham chiếu' would not match)."""
    return unicodedata.normalize("NFC", str(text or "")).lower()


def fixed_first(text):
    """The fixed rate in % of the first periods, or None: not a number the words before it on its line call a
    reference rate or a margin ('Biên độ 5 năm đầu: 2,8%'), nor one added to a reference rate ('2 kỳ đầu: 2.3% +
    LSTC')."""
    t = _low(text)
    for m in re.finditer(FIXED_FIRST, t):
        head = t[t.rfind("\n", 0, m.start()) + 1:m.end()]
        if not re.search(FLOAT_WORDS, head) and not t[m.end():].lstrip().startswith("+"):
            return float(m.group(1).replace(",", "."))
    return None


def first_rate(text):
    """First rate in % of a rate text ('9,8%/năm' -> 9.8; '0.09' -> 9.0); None when there is none."""
    t = _low(text).strip()
    if re.fullmatch(r"0?\.\d+", t):
        return round(float(t) * 100, 4)
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*%", t)
    return float(m.group(1).replace(",", ".")) if m else None


def rate_type(text):
    """'Cố định' / 'Kết hợp' / 'Thả nổi' / '' from the words of a rate text (HNX's three labels): floating words
    with a fixed rate for the first periods = Kết hợp; floating words alone = Thả nổi; else a rate = Cố định."""
    t = _low(text)
    fl = re.search(FLOAT_WORDS, t)
    if fl and fixed_first(text) is not None:
        return "Kết hợp"
    if fl:
        return "Thả nổi"
    if "cố định" in t or first_rate(text) is not None:
        return "Cố định"
    return ""


def initial_rate(text, kind):
    """Initial coupon in % as HNX would list it: the rate of a fixed bond, the fixed first-period rate of a mixed
    one; None for a floating bond (the number in its text is the margin over the reference rate, not a coupon)."""
    if kind == "Cố định":
        return first_rate(text)
    if kind == "Kết hợp":
        return fixed_first(text)
    return None


def _issuer_key(name):
    """Name words (match.name_words; a short name in brackets at the end left out) and the kind of firm those
    words leave out: a bank and the securities firm
    of the same brand ('NHTMCP Kỹ Thương' and 'Chứng khoán Kỹ Thương') stay apart."""
    from src.text import fold
    from src.transform.public_match import name_words
    name = re.sub(r"\s*\([^)]*\)\s*$", "", unicodedata.normalize("NFC", str(name)))  # HNX: '... (HDBANK)'
    f = fold(name).lower()
    # securities first: 'Công ty TNHH Chứng khoán Ngân hàng TMCP Ngoại thương' is not the bank
    kind = "securities" if "chung khoan" in f else "bank" if re.search(r"ngan hang|nhtm|\bnh\b", f) else ""
    return frozenset(name_words(name)), kind


def same_issuer_names(master):
    """{VBMA name of a VBMA-only row: the VSDC name of the same issuer} (same _issuer_key), so that one issuer is
    listed once."""
    vs = master[master["vsdc_code"].ne("")]
    by_key = {}
    for n in sorted(set(vs["issuer"])):
        by_key.setdefault(_issuer_key(n), n)
    only = master[master["vsdc_code"].eq("")]
    return {n: by_key[_issuer_key(n)] for n in sorted(set(only["issuer"])) if _issuer_key(n) in by_key}


def hnx_issuer_names(names, hnx_master):
    """{public issuer name: the HNX name of the same issuer} (same _issuer_key), so that a company is listed once
    in the whole-market view, under its HNX name; several HNX names (a rename): the one with the most issued."""
    v = pd.to_numeric(hnx_master["issued_value"], errors="coerce").fillna(0)
    by_value = v.groupby(hnx_master["issuer"]).sum().sort_values(ascending=False, kind="stable")
    by_key = {}
    for n in by_value.index:
        by_key.setdefault(_issuer_key(n), n)
    return {n: by_key[_issuer_key(n)] for n in sorted(set(names))
            if _issuer_key(n) in by_key and by_key[_issuer_key(n)] != n}


def float_margin(text, kind):
    """Margin in % over the reference rate of a floating bond (kind 'Thả nổi'): the first rate of its text, when
    it is at most 6 ('LSTC + 1.3%' -> 1.3; 'Biên độ 5 năm đầu: 2,8%/năm' -> 2.8); None otherwise. Shown in the
    issuer table as 'Ref + margin' where the bond has no initial coupon (decided 2026-12-21)."""
    if kind != "Thả nổi":
        return None
    r = first_rate(text)
    return r if r is not None and 0 < r <= 6 else None


def tenor_years(term, issue, maturity):
    m = re.search(r"(\d+)\s*năm", str(term or ""))
    if m:
        return float(m.group(1))
    if issue and maturity:
        return round((pd.Timestamp(maturity) - pd.Timestamp(issue)).days / 365.25, 2)
    return None


def overlap(private_codes, public_codes):
    """Public codes also in the private part (compared as norm_code)."""
    priv = {norm_code(c) for c in private_codes}
    return sorted(c for c in set(public_codes) if norm_code(c) in priv)


def issuer_sector_group(hnx_master):
    """({issuer: HNX sector of most of its issued value}, {issuer: group_name}) of the HNX bond master."""
    x = hnx_master.assign(v=pd.to_numeric(hnx_master["issued_value"], errors="coerce").fillna(0))
    s = x.groupby(["issuer", "sector"])["v"].sum().reset_index().sort_values("v", kind="stable")
    g = x[x["group_name"].fillna("").ne("")].drop_duplicates("issuer")
    return dict(zip(s["issuer"], s["sector"])), dict(zip(g["issuer"], g["group_name"]))


def pulse_master(master, month, drop=(), hnx_master=None):
    """public_bond_master (text) + public month -> rows with the bond_master columns the dashboard reads; with
    hnx_master, an issuer HNX also lists takes its HNX name (hnx_issuer_names), sector and group."""
    ms = master[~master["code"].isin(set(drop))].copy()
    last = month[month["month"].eq(month["month"].max())].set_index("bond_code")["closing_value"]
    kinds = ms["rate_text"].map(rate_type)
    names = same_issuer_names(master)
    if hnx_master is not None:
        to_hnx = hnx_issuer_names({names.get(n, n) for n in master["issuer"]}, hnx_master)
        names = {n: to_hnx.get(names.get(n, n), names.get(n, n)) for n in set(master["issuer"])}
    sector, group = issuer_sector_group(hnx_master) if hnx_master is not None else ({}, {})
    issuer = ms["issuer"].map(lambda n: names.get(n, n))
    out = pd.DataFrame({
        "bond_code": ms["code"], "issuer": issuer, "group_name": issuer.map(group).fillna(""),
        "currency": "VND",
        "sector": issuer.map(sector).fillna(ms["sector"].map(SECTOR_MAP)).fillna("Lĩnh vực khác"),
        "issue_date": ms["issue_date"], "maturity_date": ms["maturity_date"], "new_maturity_date": "",
        "maturity_change": "", "face_value": pd.to_numeric(ms["face_value"], errors="coerce").fillna(0).astype("int64"),
        "issued_value": pd.to_numeric(ms["issued_value"], errors="coerce").fillna(0).astype("int64"),
        "outstanding_value": ms["code"].map(last).fillna(0).astype("int64"),
        "initial_issued_rate": [("" if r is None else str(r)) for r in map(initial_rate, ms["rate_text"], kinds)],
        "tenor_original": [("" if t is None else str(t)) for t in
                           map(tenor_years, ms["term"], ms["issue_date"], ms["maturity_date"])],
        "rate_type": kinds,
        "rate_margin": [("" if r is None else str(r)) for r in map(float_margin, ms["rate_text"], kinds)]})
    return out.reset_index(drop=True)


def market_month(private, public, drop=()):
    """HNX bond_month + public month (bond_month columns) with segment = private / public."""
    pub = public[~public["bond_code"].isin(set(drop))][MONTH_COLUMNS]
    out = pd.concat([private[MONTH_COLUMNS].assign(segment="private"), pub.assign(segment="public")],
                    ignore_index=True)
    dup = out.groupby(["bond_code", "month"]).size()
    if (dup > 1).any():
        raise ValueError(f"a bond is in both segments: {list(dup[dup > 1].index[:5])}")
    return out
