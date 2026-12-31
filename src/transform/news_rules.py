"""Label every disclosure title of the news lists (rules on the title only).

Pure: the step src/steps/classify_news.py reads data/staging/news_*.csv and data/manual/news_labels.csv
and writes data/interim/news_classified.csv (OUT_COLS); this module only computes.
"""
import re, unicodedata

import pandas as pd

from src.text import is_checked

# columns written to news_classified.csv (everything else is internal and dropped)
# (each is read by a later step or kept to find the news on HNX: file_table_type)
OUT_COLS = ["file_ref_id", "file_table_type", "posted_at", "company_name", "bond_codes", "n_codes", "title_clean",
            "source", "label", "detail", "late_stage", "needs_file", "regime", "is_correction", "repost_same_day"]
REGIME_CUTOFF = pd.Timestamp("2026-10-01")   # Circular 138/2026/TT-BTC takes effect

RATE_RESET_LABEL = "int_rate_reset"       # or "int_rate_actual"
MERGE_UPDATE_INTO_LATE = False            # True: payment_late_update -> payment_late (stage kept in late_stage)

# ---- step 1: fine-grained "detail" from the title (first matching rule wins) ----
# Precedence = what the title SAYS HAPPENED, most informative first.
# Generic containers ("nghị quyết người sở hữu trái phiếu", "tình hình thanh toán") come last,
# so a title that names a concrete payment / rate / term event is never swallowed by them.
RULES = [
    # periodic report forms and the new-regime rate notice (fixed phrasing)
    ("interest_rate_actual", r"lãi suất thực tế"),
    ("fin_report", r"báo cáo tài chính"),
    ("use_of_proceeds", r"sử dụng (vốn|số tiền)"),
    ("commitments", r"thực hiện (các )?cam kết"),   # the periodic report only, not events naming a commitment
    # maturity change beats rate / terms (an extension usually drags rate and terms along)
    ("extension_maturity", r"kéo dài (kỳ hạn|thời hạn)|(thay đổi|điều chỉnh)( nội dung)?.{0,30}(kỳ hạn|thời hạn)"
                           r"|(thay đổi|điều chỉnh|sửa đổi).{0,60}(kỳ hạn|ngày đáo hạn)|đổi kỳ hạn"),
    # moving the date of a buyback (early, or "thời gian mua lại gốc / 30% vốn gốc") is neither a buyback nor an
    # extension of the bond: label others (decided 2026-12-22)
    ("repurchase_extension", r"(kéo dài|gia hạn)\s+thời (gian|hạn)\s+mua lại"),
    ("repurchase_extension", r"(?=.*(kéo dài|gia hạn|(điều chỉnh|thay đổi|lùi|dời) thời (gian|hạn) mua lại))(?=.*mua lại)(?=.*trước hạn)"),
    ("extension_other", r"kéo dài|gia hạn"),
    # late-payment story
    ("payment_cd_template", r"mẫu\s*\d+(\.\d+)?\s*c\s*,?\s*d"),
    # paid in full after a delay (decided 2026-12-22); not the form title naming both cases ('bổ sung/hoàn thành')
    ("payment_b_completion", r"^(?!.*bổ sung\s*/\s*hoàn thành)(?!.*chưa hoàn thành).*hoàn thành (việc )?thanh toán.{0,60}chậm"),
    # paid after a delay, not said to be in full: 'thanh toán gốc, lãi sau thời gian bị chậm thanh toán'
    ("payment_d_update", r"sau (khi|thời gian)[^.]{0,30}chậm|cập nhật (việc )?thanh toán|thanh toán bổ sung"),
    ("payment_c_late", r"chậm (thanh )?toán|chậm trả|thanh toán chậm|chưa thanh toán|không thanh toán"
                       r"|mất khả năng thanh toán|(gốc|lãi|trái phiếu) quá hạn"),
    ("payment_in_kind", r"bằng tài sản khác|thành tài sản khác"),
    ("payment_partial", r"(thanh toán|trả) một phần"),
    # rate events
    ("rate_change", r"(điều chỉnh|thay đổi|giảm|tăng).{0,50}lãi suất|biên độ lãi suất|lãi suất.{0,40}(điều chỉnh|thay đổi)"),
    ("rate_reset", r"xác định.{0,30}lãi suất|áp dụng cách tính.{0,30}lãi suất|kỳ lãi suất|lãi suất.{0,40}kỳ\s*(tính lãi|\d)"),
    # terms
    ("payment_schedule_change", r"tiến độ thanh toán|lịch thanh toán|kế hoạch thanh toán|(điều chỉnh|thay đổi).{0,25}thời gian thanh toán|phương án.{0,40}thanh toán"),
    ("terms_change", r"sửa đổi|thay đổi điều (kiện|khoản)|điều khoản"),
    ("collateral_change", r"bảo đảm|thế chấp"),
    # container: a bondholder resolution whose title names no concrete content
    ("bondholder_resolution", r"(nghị quyết|hội nghị).{0,60}(người sở hữu|chủ sở hữu|trái chủ)|đdnshtp"),
    # completion, periodic payment reports, generic payment status
    ("payment_b_completion", r"hoàn thành (việc )?thanh toán|hoàn thành nghĩa vụ|không còn dư nợ|hết dư nợ|^(?!.*trong trường hợp.{0,40}tất toán).*tất toán|kết quả thanh toán|thanh toán toàn bộ|trái phiếu đáo hạn|tại ngày đáo hạn|đáo hạn trái phiếu|đáo hạn tp|cbtt đáo hạn|mẫu\s*\d+(\.\d+)?\s*b\b"),
    ("obligation_fulfilled", r"đầy đủ nghĩa vụ"),
    ("conversion_issue", r"chậm chuyển đổi"),
    ("payment_weekly", r"tuần từ ngày"),
    ("payment_a_periodic", r"báo cáo tình hình thanh toán gốc,? ?lãi.{0,60}(năm|bán niên|kỳ báo cáo)"),
    ("payment_status_other", r"tình hình thanh toán|thanh toán (gốc|lãi|nợ|đến hạn)|trả (nợ|lãi|gốc)|kế hoạch (thanh toán|trả)"),
    # other events
    ("repurchase_mandatory", r"mua lại.{0,40}bắt buộc|bắt buộc.{0,40}mua lại"),
    ("repurchase", r"(?=.*mua lại)(?=.*trước hạn)"),
    # "mua lại" without "trước hạn" and without "bắt buộc": an ordinary buyback (stays in the why_check queue)
    ("repurchase_other", r"mua lại"),
    ("right_exercise", r"thực hiện quyền|quyền bán lại|quyền mua"),
    ("issuance_postponed", r"tạm hoãn"),
    ("offering_correction", r"(đính chính|cải chính).{0,100}(chào bán|phát hành|bản công bố thông tin)"),
    ("rating", r"xếp hạng tín nhiệm"),
    ("bondholder_rep_change", r"đại diện (người )?sở hữu trái phiếu"),
    ("legal_rep_change", r"đại diện (theo )?pháp luật|bổ nhiệm|bãi nhiệm|miễn nhiệm"),
    ("company_info_change", r"đổi tên|trụ sở|đkkd|đăng ký kinh doanh"),
    ("governance_doc", r"đhđcđ|đại hội đồng cổ đông|hđqt|hội đồng quản trị"),
    ("org_status", r"tạm ngừng|đình chỉ|thu hồi|giải thể|phá sản|sáp nhập|hợp nhất|tổ chức lại|\b(chia|tách)\b|chuyển đổi doanh nghiệp"),
    ("penalty", r"xử phạt|xử lý vi phạm|vi phạm hành chính|xphc|truy cứu|khởi tố"),
    ("interest_rate_mention", r"lãi suất"),
    ("irregular_other", r"cbtt bất thường|công bố thông tin bất thường"),
]

# ---- step 2: detail -> (label, family, severity, needs_file) ----
# severity is a heuristic: 0 routine, 1 watch, 2 distress signal. Edit freely.
UPDATE_LABEL = "payment_late" if MERGE_UPDATE_INTO_LATE else "payment_late_update"
M = {
    "payment_a_periodic": ("payment_periodic", "periodic_report", 0, False),
    "payment_weekly": ("payment_periodic", "periodic_report", 0, False),
    "fin_report": ("fin_report", "periodic_report", 0, False),
    "use_of_proceeds": ("use_of_proceeds", "periodic_report", 0, False),
    "commitments": ("commitments", "periodic_report", 0, False),
    "interest_rate_actual": (RATE_RESET_LABEL, "rate", 0, True),
    "rate_reset": (RATE_RESET_LABEL, "rate", 0, True),
    "rate_change": ("int_rate_change", "rate", 2, True),
    "interest_rate_mention": ("int_rate_change", "rate", 1, True),
    "payment_c_late": ("payment_late", "payment", 2, True),
    "payment_cd_template": ("payment_late", "payment", 2, True),
    "payment_d_update": (UPDATE_LABEL, "payment", 2, True),
    "payment_in_kind": ("payment_nonstandard", "payment", 2, True),
    "payment_partial": ("payment_nonstandard", "payment", 2, True),
    "payment_b_completion": ("payment_completion", "payment", 0, False),
    "obligation_fulfilled": ("payment_completion", "payment", 0, False),
    "payment_status_other": ("payment_late", "payment", 1, True),
    "extension_maturity": ("extend", "maturity_terms", 2, True),
    "extension_other": ("extend", "maturity_terms", 2, True),
    "terms_change": ("others", "others", 1, True),
    "collateral_change": ("others", "others", 1, True),
    "payment_schedule_change": ("others", "others", 1, True),
    "bondholder_resolution": ("bondholder_resolution", "maturity_terms", 1, True),
    "repurchase": ("repurchase", "liability_mgmt", 0, False),
    "repurchase_extension": ("others", "liability_mgmt", 1, True),
    "repurchase_other": ("repurchase", "liability_mgmt", 1, True),
    "repurchase_mandatory": ("repurchase_mandatory", "liability_mgmt", 2, True),
    "penalty": ("regulatory_action", "regulatory", 2, True),
    "org_status": ("regulatory_action", "regulatory", 2, True),
    "legal_rep_change": ("others", "others", 0, False),
    "company_info_change": ("others", "others", 0, False),
    "governance_doc": ("others", "others", 0, False),
    "bondholder_rep_change": ("others", "others", 0, False),
    # generic "CBTT bất thường" titles go to others, but stay flagged: only the attachment tells the event
    "irregular_other": ("others", "others", 1, True),
    "right_exercise": ("others", "others", 0, False),
    "offering_correction": ("others", "others", 0, False),
    "issuance_postponed": ("others", "others", 0, False),
    "rating": ("others", "others", 0, False),
    "conversion_issue": ("others", "others", 0, False),
    "unclassified": ("others", "others", 0, False),
}
# stage inside the late-payment story; "unknown" = title only says "Mẫu 3.2 C,D" (forms c and d together)
LATE_STAGE = {"payment_c_late": "notice", "payment_d_update": "update", "payment_cd_template": "unknown",
              "payment_status_other": "status"}

# labels used in older hand-checked sets -> current labels
LABEL_ALIAS = {"term_change": "others", "corporate_change": "others",
               "payment_unspecified": "payment_late", "irregular_unspecified": "others"}

# ---- topic tags: every topic the title mentions, regardless of the primary label ----
TAG_PATTERNS = {
    "rate": r"lãi suất|biên độ",
    "payment": r"thanh toán|trả (gốc|lãi|nợ)",
    "late": r"chậm|trễ|không thanh toán|mất khả năng",
    "in_kind": r"tài sản khác|một phần",
    "extend": r"kéo dài|gia hạn|(thay đổi|điều chỉnh).{0,25}(kỳ hạn|thời hạn|ngày đáo hạn)",
    "terms": r"điều khoản|điều kiện|sửa đổi|bảo đảm|thế chấp",
    "resolution": r"nghị quyết|hội nghị|người sở hữu|chủ sở hữu|trái chủ",
    "regulatory": r"xử phạt|vi phạm|đình chỉ|thu hồi|khởi tố",
    "repurchase": r"mua lại|hoán đổi",
}
TOPIC_OF_TAG = {"rate": "rate", "payment": "payment", "late": "payment", "in_kind": "payment",
                "extend": "extend", "terms": "terms", "regulatory": "regulatory", "repurchase": "repurchase"}

CODE_RE = re.compile(r"\b(?=[A-Za-z0-9._-]*\d)[A-Z][A-Za-z0-9._-]{4,}\b")

# labels that deserve more gold-set rows (rule precedence matters most there)
RISKY = {"bondholder_resolution", "int_rate_change",
         "payment_nonstandard", "others", "payment_late", "payment_late_update", "extend", "int_rate_reset"}


def nfc(x):
    return unicodedata.normalize("NFC", str(x))


def strip_company(title, company):
    t, c = nfc(title).strip(), nfc(company).strip()
    if c and t.lower().startswith(c.lower()):
        t = t[len(c):].strip()
    return t


# bond codes the HNX column gives by mistake, by notice id: the title names only RHGCH2124005, the column also
# RHGCH2122001 (matured 09/2022). No general rule: most notices whose title omits a code of the column are right
WRONG_CODES = {"34372": {"RHGCH2122001"}}

# details the title cannot tell, by notice id, read in the notice itself (decided 2026-12-21): 28913 'tình hình thanh
# toán gốc, lãi HPXH2125007' is a late notice, not a status report (its label, payment_late, is the same)
FIXED_DETAILS = {"28913": "payment_c_late"}


def classify_detail(title):
    t = title.lower()
    for detail, pat in RULES:
        if re.search(pat, t):
            return detail
    return "unclassified"


def tags_of(title_lower):
    return [k for k, p in TAG_PATTERNS.items() if re.search(p, title_lower)]


def n_topics(tags):
    return len({TOPIC_OF_TAG[t] for t in tags if t in TOPIC_OF_TAG})


def bond_codes(col, title):
    codes = [p.strip() for p in re.split(r"[;,]", nfc(col)) if p.strip()]
    for c in CODE_RE.findall(nfc(title)):
        if c not in codes:
            codes.append(c)
    return codes


def gold_key(company, title):
    return nfc(company).lower().strip() + "|" + re.sub(r"\s+", " ", nfc(title).lower().strip())


def safe_cell(t):
    # a leading = + - @ makes Excel read the cell as a formula (#NAME?)
    return " " + t if t[:1] in "=+-@" else t


def classify(df):
    """Labels, flags, codes of the concatenated news lists (adds columns to df, returns it)."""
    df["title_clean"] = [strip_company(t, c) for t, c in zip(df["title"], df["company_name"])]
    low = df["title_clean"].str.lower()
    df["is_correction"] = low.str.contains("đính chính|cải chính")
    df["detail"] = df["title_clean"].map(classify_detail)
    ids = None
    if "file_ref_id" in df:
        ids = df["file_ref_id"].astype(str).str.replace(r"\.0$", "", regex=True)
        df["detail"] = [FIXED_DETAILS.get(i, d) for i, d in zip(ids, df["detail"])]
    meta = df["detail"].map(M)
    df["label"] = meta.map(lambda m: m[0])
    df["family"] = meta.map(lambda m: m[1])
    df["severity"] = meta.map(lambda m: m[2])
    df["needs_file"] = meta.map(lambda m: m[3])
    df["late_stage"] = df["detail"].map(LATE_STAGE).fillna("")

    # topic tags (periodic reports are fixed forms: no tags)
    tg = [tags_of(t) if fam != "periodic_report" else [] for t, fam in zip(low, df["family"])]
    df["tags"] = [";".join(x) for x in tg]
    df["n_topics"] = [n_topics(x) for x in tg]
    df["mixed"] = df["n_topics"] >= 2

    dt = pd.to_datetime(df["posted_date"], format="%d-%m-%Y %H:%M", errors="coerce")
    df["posted_at"] = dt.dt.strftime("%Y-%m-%d %H:%M")
    df["day"] = dt.dt.strftime("%Y-%m-%d")
    df["regime"] = ["tt138" if (pd.notna(d) and d >= REGIME_CUTOFF) else "tt76" for d in dt]
    df["expired"] = df["status"].str.strip().eq("Hết hiệu lực")

    codes = [bond_codes(c, t) for c, t in zip(df["related_bond_codes"], df["title_clean"])]
    if ids is not None:
        codes = [[x for x in c if x not in WRONG_CODES.get(i, ())] for c, i in zip(codes, ids)]
    df["bond_codes"] = [";".join(c) for c in codes]
    df["n_codes"] = [len(c) for c in codes]
    df["has_code"] = df["n_codes"] > 0

    # same company + same title + same bond code(s) + same day => repost (keep first row)
    df["repost_same_day"] = df.duplicated(
        ["company_name", "title_clean", "related_bond_codes", "day"], keep="first")

    df["_gk"] = [gold_key(c, t) for c, t in zip(df["company_name"], df["title_clean"])]
    return df


def print_summary(df, old):
    """What the run found; old = labels of the previous run by posted_at|company|title (or None)."""
    print("Total rows:", len(df))
    print("\n== family / label summary ==")
    print(df.groupby(["family", "label"]).agg(
        rows=("label", "size"), severity_max=("severity", "max"), needs_file=("needs_file", "max"),
        first=("posted_at", "min"), last=("posted_at", "max")).to_string())

    print("\n== label x source table ==")
    print(pd.crosstab(df["label"], df["source"], margins=True).sort_values("All", ascending=False).to_string())
    print("\n== label x regime (tt76 = before 2026-10-01, tt138 = from 2026-10-01) ==")
    print(pd.crosstab(df["label"], df["regime"], margins=True).to_string())

    if old is not None:
        key = df["posted_at"] + "|" + df["company_name"] + "|" + df["title_clean"]
        df["_old"] = key.map(old)
        mv = df[df["_old"].notna() & (df["_old"] != df["label"])]
        print(f"\n== rows whose label changed vs the previous run: {len(mv)} ==")
        if len(mv):
            print(pd.crosstab(mv["_old"], mv["label"], margins=True).to_string())
            print("\nexamples (up to 15):")
            print(mv[["_old", "label", "title_clean"]].head(15).to_string(index=False))

    print("\n== mixed-topic titles (title names 2+ topics among rate/payment/extend/terms/regulatory/repurchase) ==")
    nonper = df[df["family"] != "periodic_report"]
    print(f" mixed: {int(nonper['mixed'].sum())} of {len(nonper)} non-periodic rows")
    print(pd.crosstab(nonper["label"], nonper["mixed"], margins=True).to_string())
    print("\n most common tag combinations among mixed rows:")
    print(nonper[nonper["mixed"]].groupby(["label", "tags"]).size().sort_values(ascending=False).head(15).to_string())

    print("\n== payment_late: late_stage x regime ==")
    pl = df[df["label"] == "payment_late"]
    print(pd.crosstab(pl["late_stage"], pl["regime"], margins=True).to_string())

    print("\n== corrections:", int(df["is_correction"].sum()),
          "| reposts:", int(df["repost_same_day"].sum()),
          "| 'Hết hiệu lực':", int(df["expired"].sum()),
          "| rows with several bond codes:", int((df["n_codes"] > 1).sum()))

    nf = df[df["needs_file"] & ~df["repost_same_day"]]
    print("\n== rows that need the attachment (without reposts), by label and regime ==")
    print(pd.crosstab(nf["label"], nf["regime"], margins=True).to_string())
    print("\n== rows that need the attachment but have no bond code (column or title) ==")
    print(nf[~nf["has_code"]].groupby("label").size().to_string())


LABEL_COLUMNS = ["posted_at", "company_name", "title_clean", "label", "why_check", "checked", "note"]
# the detail a hand label implies when it differs from the rule label (a detail the label cannot say: FIXED_DETAILS)
HAND_DETAIL = {"extend": "extension_maturity", "payment_late": "payment_c_late", "others": "irregular_other",
               "repurchase_mandatory": "repurchase_mandatory"}

# ---- queue of news the rules may get wrong (why_check), found in the 2026-12-14 title review ----
LATE_LABELS = {"payment_late", "payment_late_update", "payment_completion", "payment_nonstandard"}
WHY_LATE = re.compile(r"chậm (thanh )?toán|thanh toán chậm|chậm trả|chưa thanh toán|chưa trả|không thanh toán"
                      r"|quá hạn|mất khả năng thanh toán")
WHY_EXTEND = re.compile(r"kéo dài|gia hạn|(thay đổi|điều chỉnh|sửa đổi).{0,60}(kỳ hạn|ngày đáo hạn)")
WHY_GENERIC = {"irregular_other": "title names no event",
               "unclassified": "no rule matches the title",
               "repurchase_other": "buyback without 'trước hạn': ordinary buyback or part of a late-payment workout?",
               "repurchase_mandatory": "mandatory buyback: after a breach or a late payment?"}
# single notices to check by hand, by notice id: 'early buyback' titles posted after the bond's maturity date
# (H79CH2124017, HTL-H2023-010, H79CH2123021, HTL-H2023-004; decided 2026-12-22)
WHY_NOTICES = dict.fromkeys(("22327", "22328", "22330", "22335"),
                            "'early buyback' posted after the maturity date: a late payment being settled?")


def why_check(title, label, detail):
    """Why a rule label may be wrong ('' = no reason): late or extension words under another label,
    or a title too vague to label."""
    t = nfc(title).lower()
    if WHY_LATE.search(t) and label not in LATE_LABELS | {"extend", "regulatory_action"}:
        return f"late-payment words but label {label}"
    if WHY_EXTEND.search(t) and label not in LATE_LABELS | {"extend", "repurchase"} and detail != "repurchase_extension":
        return f"extension words but label {label}"
    return WHY_GENERIC.get(detail, "")


def label_table(t):
    """news_labels.csv as read -> every LABEL_COLUMNS column; a file without 'checked' predates the queue:
    all its rows were checked by hand."""
    t = t.copy()
    old = "checked" not in t.columns
    for c in LABEL_COLUMNS:
        if c not in t.columns:
            t[c] = "y" if (c == "checked" and old) else ""
    return t


def check_labels(df, t):
    """Hand-checked labels (data/manual/news_labels.csv: label = the right label once checked = y) vs the
    rule labels. Returns t with _gk, label_rule; prints the agreement and the rows the rules still get wrong."""
    t = label_table(t)
    t["_gk"] = [gold_key(c, x.strip()) for c, x in zip(t["company_name"], t["title_clean"])]
    t["label"] = [LABEL_ALIAS.get(x.strip(), x.strip()) for x in t["label"]]
    t["label_rule"] = t["_gk"].map(df.drop_duplicates("_gk").set_index("_gk")["label"])
    known = t[t["label_rule"].notna() & t["label"].ne("") & t["checked"].map(is_checked)]
    bad = known[known["label"] != known["label_rule"]]
    print(f"\n== hand-checked labels: {len(known)} checked of {len(t)} rows | agreement of the rules: "
          f"{len(known) - len(bad)}/{len(known)} ({(len(known) - len(bad)) / max(len(known), 1):.1%}) ==")
    if len(bad):
        print(" rules still wrong (hand label vs rule label; the hand label is used):")
        print(bad[["label", "label_rule", "title_clean"]].to_string(index=False))
    return t


def apply_labels(df, t):
    """The hand label of a checked row wins: every news row with the same company and title gets it. A changed
    label takes HAND_DETAIL's detail (late_stage follows the detail).
    -> (df, rows changed)."""
    ok = t[t["checked"].map(is_checked) & t["label"].ne("")]
    hand = dict(zip(ok["_gk"], ok["label"]))
    df = df if "detail" in df else df.assign(detail="")
    labels, details = [], []
    for k, lb, de in zip(df["_gk"], df["label"], df["detail"]):
        hl = hand.get(k, "")
        labels.append(hl or lb)
        details.append(HAND_DETAIL.get(hl, de) if hl and hl != lb else de)
    n = int(sum(a != b or c != d for a, b, c, d in zip(labels, df["label"], details, df["detail"])))
    df = df.copy()
    df["label"], df["detail"] = labels, details
    df["late_stage"] = df["detail"].map(LATE_STAGE).fillna("")
    return df, n


def queue_labels(df, t):
    """Add every news title with a why_check reason that is not yet in t (rule label filled in, checked
    empty) and refresh why_check (machine column) of the rows already there. df: rule labels.
    -> (t in LABEL_COLUMNS, rows added)."""
    u = df.drop_duplicates("_gk")
    u = u.assign(why_check=[why_check(x, lb, de) for x, lb, de in zip(u["title_clean"], u["label"], u["detail"])])
    if "file_ref_id" in u:
        ids = u["file_ref_id"].astype(str).str.replace(r"\.0$", "", regex=True)
        u["why_check"] = [w or WHY_NOTICES.get(i, "") for i, w in zip(ids, u["why_check"])]
    t = label_table(t) if t is not None else pd.DataFrame(columns=LABEL_COLUMNS)
    gk = [gold_key(c, x.strip()) for c, x in zip(t["company_name"], t["title_clean"])]
    every = dict(zip(u["_gk"], u["why_check"]))
    t["why_check"] = [every.get(k, w) for k, w in zip(gk, t["why_check"])]
    d = df[df["repost_same_day"].astype(str).ne("True")].drop_duplicates("_gk")
    d = d.assign(why_check=d["_gk"].map(every))
    d = d[d["why_check"].ne("")]
    new = d[~d["_gk"].isin(set(gk))].sort_values("posted_at")
    add = new[["posted_at", "company_name", "title_clean", "label", "why_check"]].copy()
    add["title_clean"] = add["title_clean"].map(safe_cell)
    add["checked"] = ""
    add["note"] = ""
    return pd.concat([t[LABEL_COLUMNS], add[LABEL_COLUMNS]], ignore_index=True), len(add)


def new_labels(df, t):
    """A fresh fixed sample of news rows not yet in t (more of the labels that are easy to confuse),
    appended to t with the rule label filled in, to be checked by hand."""
    used = set(t["_gk"]) if t is not None else set()
    pool = df[~df["_gk"].isin(used)]
    parts = [x.sample(min(len(x), 10 if lb in RISKY else 5), random_state=1) for lb, x in pool.groupby("label")]
    mp = pool[pool["mixed"] & (pool["family"] != "periodic_report")]
    parts.append(mp.sample(min(len(mp), 20), random_state=2))
    new = pd.concat(parts).drop_duplicates("_gk")
    g2 = new[["posted_at", "company_name", "title_clean", "label"]].copy()
    g2["title_clean"] = g2["title_clean"].map(safe_cell)
    g2["why_check"] = "random sample"
    g2["checked"] = ""
    g2["note"] = ""
    if t is not None:
        g2 = pd.concat([label_table(t)[LABEL_COLUMNS], g2], ignore_index=True)
    return g2[LABEL_COLUMNS]
