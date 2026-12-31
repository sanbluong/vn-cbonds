"""Issuer names: normalisation used to match a name string to the HNX company registry.

fold_ascii() here drops diacritics and maps đ -> d (a different rule from src.text.fold), and
nfc() strips spaces; both are what the entity matching was written and checked with.
"""
import hashlib
import re
import unicodedata

LEGAL_FORMS = ["ngân hàng thương mại cổ phần", "công ty tài chính", "tổng công ty", "công ty",
               "cổ phần", "trách nhiệm hữu hạn", "một thành viên", "hai thành viên"]
ABBREV = [(r"\bnh tmcp\b", "ngân hàng thương mại cổ phần"), (r"\btmcp\b", "thương mại cổ phần"),
          (r"\bctcp\b", "công ty cổ phần"), (r"\bcty\b", "công ty"), (r"\bct\b", "công ty"),
          (r"\bcp\b", "cổ phần"), (r"\bcổ phẩn\b", "cổ phần"), (r"\bbđs\b", "bất động sản"),
          (r"\bmtv\b", "một thành viên"), (r"\btnhh\b", "trách nhiệm hữu hạn")]
FORMER_RE = re.compile(r"[\(,]?\s*\(?\s*tên\s+cũ\s*(?:là)?\s*:?\s*(.+?)\)?\s*$", re.I)
TICKER_RE = re.compile(r"^([A-Z0-9]{2,5})\s+-\s+(.+)$")


def nfc(s):
    return unicodedata.normalize("NFC", str(s)).strip()


def fold_ascii(s):
    s = unicodedata.normalize("NFD", nfc(s).replace("đ", "d").replace("Đ", "D"))
    return "".join(ch for ch in s if unicodedata.category(ch) != "Mn").lower()


def split_former(name):
    """'X (tên cũ: Y, Z)' -> ('X', ['Y', 'Z'])."""
    name = nfc(name)
    m = FORMER_RE.search(name)
    if not m:
        return name, []
    cur = name[:m.start()].strip(" ,(")
    olds = re.split(r",\s*(?=công ty|ctcp|ct\b|cty)|\s+-\s*(?=ctcp|công ty)", m.group(1), flags=re.I)
    return cur, [o.strip(" ()") for o in olds if o.strip(" ()")]


def norm_name(s):
    s = nfc(s).lower()
    s = re.sub(r"[.,;:()\"'“”&/+]|\s-\s|-(?=\s)|(?<=\s)-", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    for pat, rep in ABBREV:
        s = re.sub(pat, rep, s)
    return re.sub(r"\s+", " ", s).strip()


def loose_name(s):
    s = norm_name(s)
    for f in LEGAL_FORMS:
        s = re.sub(rf"\b{f}\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def short_hash(s):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:8]


# ---- standard company name (data/manual/issuers.csv, column company_name)
# Legal form first, short and always the same; then every word capitalised (except a few small
# words); acronyms stay upper case. Patterns run on the lower-case name.
STD_FORMS = [
    (r"(?:ngân hàng|nh) (?:thương mại cổ phần|tmcp)", "Ngân hàng TMCP"),
    (r"ngân hàng (?:tnhh|trách nhiệm hữu hạn) (?:mtv|một thành viên)", "Ngân hàng TNHH MTV"),
    (r"tổng (?:công ty|cty) (?:cổ phần|cp)|tổng ctcp", "Tổng CTCP"),
    (r"tổng (?:công ty|cty)", "Tổng công ty"),
    (r"(?:công ty|cty|ct) (?:tnhh|trách nhiệm hữu hạn) (?:mtv|một thành viên)", "Công ty TNHH MTV"),
    (r"(?:công ty|cty|ct) (?:tnhh|trách nhiệm hữu hạn)(?: hai thành viên)?", "Công ty TNHH"),
    (r"(?:công ty|công tư|cty|ct) (?:cổ phần|cổ phẩn|cp)|ctcp", "CTCP"),
    (r"công ty tài chính", "Công ty tài chính"),
    (r"công ty|cty", "Công ty"),
    (r"ngân hàng", "Ngân hàng"),
]
STD_SUFFIX = (r"\s+-\s+(?:công ty|cty|ct) (?:cổ phần|cp)$|\s+-\s+ctcp$", " - CTCP")   # 'Tập đoàn X - Công ty CP'
STD_SPELLING = [(r"\bThương Mai\b", "Thương Mại")]   # frequent typos on HNX
STD_WORDS = {"bđs": "Bất Động Sản", "đt": "Đầu Tư", "xd": "Xây Dựng", "tm": "Thương Mại", "dv": "Dịch Vụ",
             "xnk": "Xuất Nhập Khẩu", "sx": "Sản Xuất", "pt": "Phát Triển", "tmcp": "TMCP", "tnhh": "TNHH",
             "mtv": "MTV", "&": "và"}
STD_SMALL = {"và", "của", "tại"}
STD_UPPER = {"ABBANK", "HDBANK", "BIDV", "VPBANK", "TPBANK", "MSB", "SHB", "HSBC", "SMBC"}   # always upper case
VN_SYLLABLE = re.compile(r"^(?:ngh|ch|gh|gi|kh|ng|nh|ph|qu|th|tr|[bcdghklmnpqrstvx])?"
                         r"[aeiouy]{1,3}(?:ch|ng|nh|[cmnpt])?$")


def std_name_word(w, first, all_caps, acronyms):
    lw = w.lower()
    if lw in STD_WORDS:
        return STD_WORDS[lw]
    core = re.sub(r"[^\w]", "", w)
    if not core:
        return w
    if core.upper() in acronyms or core.upper() in STD_UPPER or any(ch.isdigit() for ch in core):
        return w.upper()
    camel = any(a.islower() and b.isupper() for a, b in zip(core, core[1:]))
    if not all_caps and len(core) >= 2 and (camel or core.isupper() and (
            len(core) <= 3 or not re.search(r"[aeiouy]", fold_ascii(core)))):
        return w                                    # short acronym or CamelCase written by HNX: keep
    if all_caps and (not re.search(r"[aeiouy]", fold_ascii(core))
                     or len(core) <= 3 and core == fold_ascii(core).upper() and not VN_SYLLABLE.match(core.lower())):
        return w                                    # 'ĐL', 'AIS', 'TNR': no Vietnamese syllable
    if lw in STD_SMALL and not first:
        return lw
    return re.sub(r"[^\W\d_]", lambda m: m.group(0).upper(), lw, count=1)     # '(việt' -> '(Việt'


def std_company_name(raw, acronyms=frozenset()):
    """HNX issuer name -> standard name: 'CÔNG TY CỔ PHẦN ĐẤT XANH MIỀN TRUNG' -> 'CTCP Đất Xanh Miền Trung',
    'CTCP Đầu tư phát triển BĐS TMT' -> 'CTCP Đầu Tư Phát Triển Bất Động Sản TMT'. Former names are dropped.
    acronyms: upper-case words to keep upper case also in all-caps names."""
    m = TICKER_RE.match(nfc(raw))
    s = split_former(m.group(2) if m else raw)[0]
    s = re.sub(r"\s*-\s*", " - ", s)
    s = re.sub(r"\s+", " ", s).strip(" .,-")
    s = re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", s))
    suffix = ""
    m = re.search(STD_SUFFIX[0], s, re.I)
    if m:
        s, suffix = s[:m.start()], STD_SUFFIX[1]
    all_caps = s == s.upper()
    prefix, low = "", s.lower()
    for pat, rep in STD_FORMS:
        mm = re.match(rf"(?:{pat})\b\s*", low)
        if mm:
            prefix, s = rep, s[mm.end():]
            break
    body = " ".join(std_name_word(w, i == 0, all_caps, acronyms) for i, w in enumerate(s.split(" ") if s else []))
    out = f"{prefix} {body}".strip() + suffix
    for pat, rep in STD_SPELLING:
        out = re.sub(pat, rep, out)
    return out


def acronyms_of(names):
    """Short upper-case words with no diacritics and no Vietnamese syllable ('BCG', 'TNR') that HNX writes
    in mixed-case names: kept upper case also in all-caps names."""
    out = set()
    for n in names:
        n = nfc(n)
        if n != n.upper():
            out |= {w for w in re.findall(r"\w+", n) if 2 <= len(w) <= 3 and w.isupper() and w.isalpha()
                    and w == fold_ascii(w).upper() and not VN_SYLLABLE.match(w.lower())}
    return out - {w.upper() for w in STD_WORDS} - {"CTCP", "CP", "CTY", "CT", "MTV", "TNHH", "TMCP"}
