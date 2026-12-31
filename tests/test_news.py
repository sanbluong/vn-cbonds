"""Pure rules of the news classifier."""
import pandas as pd

from src.transform import news_rules as N


def test_news_rules():
    assert N.classify_detail("Công bố thông tin chậm thanh toán lãi trái phiếu") == "payment_c_late"
    assert N.classify_detail("Thông báo lãi suất thực tế áp dụng") == "interest_rate_actual"
    assert N.classify_detail("Kéo dài kỳ hạn trái phiếu ABC") == "extension_maturity"
    assert N.classify_detail("xyz") == "unclassified"
    assert N.strip_company("Công ty A Thông báo", "công ty a") == "Thông báo"
    assert N.bond_codes("ABC12301; DEF", "về mã XYZ2024001") == ["ABC12301", "DEF", "XYZ2024001"]
    assert N.safe_cell("=1+1") == " =1+1"


def test_classify_frame():
    df = pd.DataFrame({"title": ["A Báo cáo tài chính năm 2025", "A Chậm thanh toán lãi", "A Chậm thanh toán lãi"],
                       "company_name": ["A", "A", "A"], "posted_date": ["01-11-2026 08:00"] * 3,
                       "status": ["", "", ""], "related_bond_codes": ["", "ABC12301", "ABC12301"]})
    out = N.classify(df)
    assert out["label"].tolist() == ["fin_report", "payment_late", "payment_late"]
    assert out["regime"].tolist() == ["tt138"] * 3
    assert out["repost_same_day"].tolist() == [False, False, True]


def test_hand_labels_win():
    df = pd.DataFrame({"company_name": ["A", "A", "B"], "title_clean": ["T1", "T1", "T2"],
                       "label": ["others", "others", "extend"]})
    df["_gk"] = [N.gold_key(c, t) for c, t in zip(df["company_name"], df["title_clean"])]
    t = pd.DataFrame({"posted_at": [""], "company_name": ["a"], "title_clean": ["T1 "],
                      "label": ["payment_unspecified"], "note": [""]})
    t = N.check_labels(df, t)
    assert t.at[0, "label"] == "payment_late" and t.at[0, "label_rule"] == "others"
    out, n = N.apply_labels(df, t)
    assert n == 2 and out["label"].tolist() == ["payment_late", "payment_late", "extend"]
    # the same label keeps the rule detail; a changed label takes the detail that label implies
    df2 = df.assign(detail=["payment_status_other", "payment_status_other", "extension_maturity"],
                    label=["payment_late", "payment_late", "extend"])
    t2 = N.check_labels(df2, t.drop(columns=["_gk", "label_rule"]).assign(label="payment_late", checked="y"))
    out2, n2 = N.apply_labels(df2, t2)
    assert n2 == 0 and out2["detail"].tolist() == df2["detail"].tolist()
    out3, _ = N.apply_labels(df2, t2.assign(label="extend"))
    assert out3["detail"].tolist() == ["extension_maturity"] * 3


def test_fixed_detail_of_one_notice():
    """28913 (HPXH2125007) is a late notice although its title reads like a status report; no other notice is."""
    title = "Công bố thông tin về tình hình thanh toán gốc, lãi HPXH2125007"
    df = pd.DataFrame({"file_ref_id": ["28913.0", "1"], "company_name": "A", "title": title,
                       "posted_date": "10-09-2025 11:10", "status": "", "related_bond_codes": "HPXH2125007"})
    out = N.classify(df)
    assert out["label"].tolist() == ["payment_late"] * 2 and out["late_stage"].tolist() == ["notice", "status"]


def test_every_ordinary_buyback_is_queued():
    """A title read as an ordinary buyback may be a late payment or an extension: it always waits for a hand check."""
    title = "CBTT bất thường - về việc: mua lại trái phiếu ABCH2123001"
    detail = N.classify_detail(title)
    assert detail == "repurchase_other" and N.why_check(title, "repurchase", detail)
    assert "detail" not in N.LABEL_COLUMNS
    title = "Phải thực hiện mua lại trái phiếu trước hạn bắt buộc"
    assert N.why_check(title, "repurchase_mandatory", N.classify_detail(title))
    # Decided 2026-12-22: moving the date of an early buyback is 'others', and settled: no hand check
    for title in ("Gia hạn thời gian mua lại trái phiếu trước hạn", "gia hạn thanh toán đợt mua lại trái phiếu trước hạn",
                  "điều chỉnh thời gian mua lại trái phiếu trước hạn mã TDGH2427001",
                  "Gia hạn thời gian mua lại gốc trái phiếu", "Gia hạn  thời gian mua lại 30% vốn gốc"):
        d = N.classify_detail(title)
        assert N.M[d][0] == "others" and N.why_check(title, "others", d) == "", title
    assert N.classify_detail("điều chỉnh kỳ hạn Trái Phiếu và phương án mua lại Trái Phiếu trước hạn") == "extension_maturity"
    assert N.why_check("Kết quả mua lại trái phiếu trước hạn", "repurchase", "repurchase") == ""


def test_label_queue():
    assert N.why_check("chậm toán gốc, lãi trái phiếu tuần từ ngày 01/06", "payment_periodic", "payment_weekly")
    assert N.why_check("Sửa đổi các nội dung liên quan đến Kỳ hạn, Ngày Đáo Hạn", "others", "terms_change")
    assert N.why_check("chậm thanh toán gốc, lãi", "payment_late", "payment_c_late") == ""
    assert N.why_check("CBTT bất thường - về việc:", "others", "irregular_other") == "title names no event"
    df = pd.DataFrame({"posted_at": ["2024-01-02", "2024-01-01", "2024-01-03"],
                       "company_name": ["A", "B", "C"],
                       "title_clean": ["CBTT bất thường", "Thanh toán chậm gốc", "Báo cáo tài chính"],
                       "label": ["others", "others", "fin_report"],
                       "detail": ["irregular_other", "terms_change", "fin_report"],
                       "repost_same_day": [False, False, False]})
    df["_gk"] = [N.gold_key(c, t) for c, t in zip(df["company_name"], df["title_clean"])]
    old = pd.DataFrame({"posted_at": [""], "company_name": ["A"], "title_clean": ["CBTT bất thường"],
                        "label": ["payment_late"], "note": ["by hand"]})   # file from before the queue
    t, added = N.queue_labels(df, old)
    assert added == 1 and t["title_clean"].tolist() == ["CBTT bất thường", "Thanh toán chậm gốc"]
    assert t["checked"].tolist() == ["y", ""] and t.at[0, "label"] == "payment_late"
    assert t.at[0, "why_check"] == "title names no event"
    t2, added2 = N.queue_labels(df, t)                    # a second run adds nothing, keeps hand cells
    assert added2 == 0 and t2.equals(t)
    t2.loc[1, "label"] = "payment_late"                     # unchecked: the hand label is not used yet
    out, n = N.apply_labels(df, N.check_labels(df, t2))
    assert out["label"].tolist() == ["payment_late", "others", "fin_report"]


def test_rule_fixes_2026_12_15():
    d = lambda t: N.classify_detail(t)
    assert d("Điều chỉnh kéo dài kỳ hạn trái phiếu HP2; bổ sung cam kết mua lại") == "extension_maturity"
    assert d("Báo cáo Tình hình thực hiện các cam kết của doanh nghiệp phát hành") == "commitments"
    assert d("chậm toán gốc, lãi trái phiếu tuần từ ngày 01/06/2023") == "payment_c_late"
    assert d("Thanh toán chậm Gốc, lãi Trái phiếu TRECB2223001") == "payment_c_late"
    assert d("Sửa đổi, bổ sung các nội dung liên quan đến Kỳ hạn, Ngày Đáo Hạn") == "extension_maturity"
    assert N.M[d("CBTT kết quả mua lại trái phiếu BVBCH2123001")][0] == "repurchase"


def test_rule_fixes_2026_12_22():
    """Paid after a delay is not a new late notice; a payment said to be in full is a completion."""
    d = N.classify_detail
    assert d("Thanh toán gốc, lãi trái phiếu sau thời gian bị chậm thanh toán") == "payment_d_update"
    assert d("Hoàn thành thanh toán sau chậm trả HPXH2125007") == "payment_b_completion"
    assert d("(cập nhật thanh toán bổ sung/hoàn thành thanh toán gốc, lãi trái phiếu sau khi chậm thanh toán)") == "payment_d_update"
    assert d("lãi suất trong hạn trong trường hợp Công ty tất toán toàn bộ gốc") != "payment_b_completion"
    assert d("Tất toán trái phiếu ABC") == "payment_b_completion"
    assert d("Chưa hoàn thành thanh toán, chậm trả gốc") == "payment_c_late"
