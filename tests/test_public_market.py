"""Public bonds, step 5: news signals, the month roll-forward, the market merge, the dashboard's public rows and
its extra data blocks. Made-up rows only."""
import json
import re

import pandas as pd
import pytest

from src.report import dashboard_data
from src.transform import public_market as K
from src.transform import public_bond_month as M
from src.transform.vsdc_html import news_items, redemption_signal


# ---------------------------------------------------------------- VSDC notices
def test_news_items_and_signals():
    page = ('<div id="divlistArticlesTCPH_TCDK"><ul class="list-news"><li><h3><a href="/ad/176509">BID121027: Hủy '
            'đăng ký trái phiếu </a></h3><div class="time-news">Cập nhật ngày 08/11/2024 - 16:21:41</div></li>'
            '</ul></div>')
    assert news_items(page) == [{"news_id": "176509", "title": "BID121027: Hủy đăng ký trái phiếu",
                                 "updated": "2024-11-08"}]
    assert news_items("<div>none</div>") == []
    assert redemption_signal("SHT119009: Huỷ đăng ký trái phiếu") == "cancel"
    assert redemption_signal("TNG119007: Hủy chứng khoán đăng ký") == "cancel"
    assert redemption_signal("HDB124006: Tổ chức Đăng ký chứng khoán mua lại toàn bộ trái phiếu trước thời gian") == "buyback_all"
    assert redemption_signal("X: Đăng ký hủy 1 phần") == ""
    assert redemption_signal("X: Thanh toán lãi trái phiếu kỳ 01") == ""


# ---------------------------------------------------------------- month roll-forward
def master_rows():
    base = {"vsdc_code": "", "vsdc_status": "", "face_value": "100000", "registered_value": "", "issued_value": ""}
    rows = [{**base, "code": "ACT", "vsdc_code": "ACT", "vsdc_status": "Hiệu lực", "issue_date": "2026-01-15",
             "maturity_date": "2029-01-15", "issued_value": "1000000000", "registered_value": "800000000"},
            {**base, "code": "CALL", "vsdc_code": "CALL", "vsdc_status": "Hủy đăng ký", "issue_date": "2025-03-01",
             "maturity_date": "2032-03-01", "issued_value": "500000000", "registered_value": "500000000"},
            {**base, "code": "MAT", "vsdc_code": "MAT", "vsdc_status": "Hủy đăng ký", "issue_date": "2025-01-10",
             "maturity_date": "2026-01-10", "issued_value": "300000000", "registered_value": "300000000"},
            {**base, "code": "OLD", "issue_date": "2010-01-01", "maturity_date": "2015-01-01",
             "issued_value": "200000000", "face_value": ""},
            {**base, "code": "LIVE", "issue_date": "2020-05-01", "maturity_date": "2030-05-01",
             "issued_value": "700000000", "face_value": ""}]
    regs = pd.DataFrame({"vsdc_code": ["ACT", "ACT"], "seq": ["1", "2"], "quantity": ["10000", "-2000"],
                         "date": ["15/01/2026", "20/06/2026"]})
    news = pd.DataFrame({"vsdc_code": ["CALL", "CALL"], "updated": ["2026-04-02", "2026-05-01"],
                         "signal": ["cancel", ""], "title": ["", ""]})
    return pd.DataFrame(rows), regs, news


def test_month_ends_each_kind_of_bond():
    ms, regs, news = master_rows()
    bm = M.build(ms, regs, news, "2026-12-20")
    assert M.check(bm, ms) == []
    end = bm.drop_duplicates("bond_code").set_index("bond_code")["end_basis"]
    assert end.to_dict() == {"ACT": "vsdc_active", "CALL": "vsdc_notice", "LIVE": "vbma_assumed_live",
                             "MAT": "maturity", "OLD": "vbma_maturity"}
    g = bm.set_index(["bond_code", "month"])
    assert g.loc[("ACT", "2026-06"), "bought_value"] == 200000000 and g.loc[("ACT", "2026-12"), "closing_value"] == 800000000
    assert g.loc[("CALL", "2026-04"), "bought_value"] == 500000000 and bm[bm["bond_code"].eq("CALL")]["month"].max() == "2026-04"
    assert g.loc[("MAT", "2026-01"), "matured_value"] == 300000000
    assert g.loc[("OLD", "2015-01"), "matured_value"] == 200000000
    assert g.loc[("LIVE", "2026-12"), "closing_value"] == 700000000


def test_corrected_buyback_ends_a_vbma_only_bond_but_never_a_vsdc_one():
    ms, regs, news = master_rows()
    ms["vbma_row"] = ["5", "6", "", "", "9"]
    ch = pd.DataFrame({"row": ["9", "6", "7"], "corrected_maturity_date": ["2025-05-01", "2024-01-01", "2026-01-01"],
                       "change": ["earlier", "earlier", "same"]})
    ends = M.corrected_ends(ch)
    assert ends == {"9": pd.Timestamp("2025-05-01"), "6": pd.Timestamp("2024-01-01")}
    bm = M.build(ms, regs, news, "2026-12-20", ends)
    assert M.check(bm, ms) == []
    end = bm.drop_duplicates("bond_code").set_index("bond_code")["end_basis"]
    assert end["LIVE"] == "corrected_buyback" and end["CALL"] == "vsdc_notice"     # VSDC wins
    live = bm[bm["bond_code"].eq("LIVE")]
    assert live["month"].max() == "2025-05" and live["bought_value"].sum() == 700000000
    assert M.corrected_ends(pd.DataFrame(columns=["row", "corrected_maturity_date", "change"])) == {}


def test_san_copy_of_the_vbma_file_pairs_rows_by_issuer_date_value():
    from src.transform import vbma_workbook as W
    from src.transform.vbma_history import HEADER, standard
    def sheet(rows, alias=False):
        d = pd.DataFrame([dict(zip(HEADER, r)) for r in rows])
        return d.rename(columns={"MÃ TRÁI PHIẾU": "MÃ TP"}) if alias else d
    base = ["", "NGÂN HÀNG", 100, "A1", "", "CÔNG CHÚNG", "", 12, "2020-01-01", 10, "2030-01-01", "", ""]
    other = ["", "NGÂN HÀNG", 50, "B1", "", "CÔNG CHÚNG", "", 12, "2019-01-01", 7, "2026-01-01", "", ""]
    priv = ["", "", 9, "C1", "", "RIÊNG LẺ", "", 12, "2019-01-01", 3, "2022-01-01", "", ""]
    original = standard(sheet([["BANK A", *base[1:]], ["BANK B", *other[1:]], ["X", *priv[1:]]]))
    corr_rows = [["X", *priv[1:]], ["BANK B", *other[1:10], None, "", ""], ["BANK A", *base[1:10], "2025-01-01", "", ""]]
    corr = sheet(corr_rows, alias=True).assign(Active=["EXPIRED", "ACTIVE", "EXPIRED"], extra=1)
    got = W.changes(original, W.sheet_rows(corr)).set_index("code")
    assert got.loc["A1", "change"] == "earlier" and got.loc["A1", "corrected_maturity_date"] == "2025-01-01"
    assert got.loc["A1", "row"] == 2 and got.loc["A1", "corrected_active"] == "EXPIRED"
    assert got.loc["B1", "change"] == "blank" and len(got) == 2
    moved = [corr_rows[0], corr_rows[1], ["BANK A", base[1], 101, *base[3:]]]        # value typed differently
    with pytest.raises(ValueError, match="not found"):
        W.changes(original, W.sheet_rows(sheet(moved, alias=True)))
    # a partial sheet (only the corrected rows): rows not in the history file are 'unmatched', never used
    part = W.changes(original, W.sheet_rows(sheet([["BANK A", *base[1:10], "2024-06-01", "", ""],
                                                 ["BANK Z", *base[1:]]])), partial=True)
    assert list(part["change"]) == ["unmatched", "earlier"] and list(part["row"]) == [-1, 2]
    both = W.combine(original, [("full", got.reset_index()), ("part", W.changes(original, W.sheet_rows(sheet(
        [["BANK A", *base[1:10], "2025-01-01", "", ""]])), partial=True))]).set_index("code")
    assert both.loc["A1", "source"] == "full; part" and both.loc["B1", "change"] == "blank"     # same date: agree
    with pytest.raises(ValueError, match="disagree"):
        W.combine(original, [("full", got.reset_index()), ("part", part)])


def test_month_check_catches_a_wrong_as_of_value():
    ms, regs, news = master_rows()
    bm = M.build(ms, regs, news, "2026-12-20")
    ms.loc[ms["code"].eq("ACT"), "registered_value"] = "900000000"
    assert "as-of value differs" in M.check(bm, ms)[0]


# ---------------------------------------------------------------- the dashboard's public rows
@pytest.mark.parametrize("text, kind, rate", [
    ("Lãi suất cố định 8,2%/năm", "Cố định", 8.2), ("0.09", "Cố định", 9.0),
    ("Lãi suất = Lãi suất tham chiếu + biên độ 1,6% /năm", "Thả nổi", None),
    ("LSTC + 2.25%/NĂM", "Thả nổi", None),
    ("+ Lãi suất áp dụng cho 02 kỳ hạn 06 tháng đầu tiên: 9,8%/năm\n+ các kỳ tiếp theo: tham chiếu + 3,2%", "Kết hợp", 9.8),
    ("04 KỲ ĐẦU: 12.5%/NĂM  CÁC KỲ SAU: LSTC + 6.23%/NĂM", "Kết hợp", 12.5), ("Theo Bản cáo bạch", "", None),
    # margins are not coupons: decomposed Unicode (VSDC), VBMA's deposit-rate words, a margin 'for the first years'
    ('Lãi suất trái phiếu = Lãi suất tham chiếu + 1,2%/năm', "Thả nổi", None),
    ("BQLSTKCN 12M của CTG, BIDV, VCB, Agribank + 1.2%", "Thả nổi", None),
    ("Năm đầu: 7.57%\nCác năm sau:12M deposit +1%", "Kết hợp", 7.57),
    ("+ Biên độ 5 năm đầu: 2,8%/năm\n+ Biên độ 5 năm cuối: 3,8%/năm", "Thả nổi", None),
    ("+ Năm năm đầu: Lãi Suất Tham Chiếu + 2,50%\n+ Hai năm cuối: Lãi Suất Tham Chiếu + 3,50%", "Thả nổi", None),
    ("2 kỳ đầu: TB LSTKCN 12M của BIDV, VCB + 2.6%\nCác kỳ sau: TB LSTKCN 12M + 3.6%", "Thả nổi", None),
    ("2 kỳ đầu: 2.3% + LSTC hay TBC LSTKCN của BIDV\nCác kỳ sau: 3.3% + LSTC", "Thả nổi", None),
    ("+ Lãi suất áp dụng tại ngày phát hành là: 10,5%/năm;\n+ kỳ tiếp theo: biên độ 3,7%/năm và lãi suất tiền gửi",
     "Kết hợp", 10.5)])
def test_rate_type_and_initial_rate(text, kind, rate):
    assert K.rate_type(text) == kind and K.initial_rate(text, kind) == rate


def test_one_name_per_issuer_but_bank_and_broker_apart():
    ms = pd.DataFrame({"vsdc_code": ["A1", "B1", "", "", ""],
                       "issuer": ["Ngân hàng TMCP Công thương Việt Nam", "Công ty cổ phần Chứng khoán Kỹ Thương",
                                  "NHTMCP CÔNG THƯƠNG VIỆT NAM", "NHTMCP KỸ THƯƠNG VIỆT NAM", "CTCP ĐẦU TƯ VÀ PHÁT TRIỂN NHÀ HÀ NỘI 22"]})
    assert K.same_issuer_names(ms) == {"NHTMCP CÔNG THƯƠNG VIỆT NAM": "Ngân hàng TMCP Công thương Việt Nam"}


def test_float_margin():
    assert K.float_margin("LSTC + 1.3%", "Thả nổi") == 1.3
    assert K.float_margin("+ Biên độ 5 năm đầu: 2,8%/năm", "Thả nổi") == 2.8
    assert K.float_margin("Kỳ đầu: 8.5%\nCác kỳ sau: LSTC + 2%", "Kết hợp") is None    # has an initial coupon
    assert K.float_margin("Lãi suất tiền gửi 10 tỷ đến 200 tỷ: 7,5%", "Thả nổi") is None   # 7.5 is no margin


def test_public_issuer_takes_its_hnx_name():
    hnx = pd.DataFrame({"issuer": ["Ngân hàng TMCP Công Thương Việt Nam", "CTCP Chứng Khoán Ngân Hàng Công Thương Việt Nam",
                                   "Ngân hàng TMCP Phát Triển Thành Phố Hồ Chí Minh (HDBANK)",
                                   "CTCP Đầu Tư Địa Ốc No Va", "CTCP Tập Đoàn Đầu Tư Địa Ốc No Va", "CTCP Tập Đoàn Đầu Tư Địa Ốc No Va"],
                        "issued_value": [1, 1, 1, 5, 3, 3]})
    names = ["Ngân hàng Thương mại cổ phần Công thương Việt Nam", "Ngân hàng Thương mại cổ phần Phát triển thành phố Hồ Chí Minh",
             "Công ty cổ phần Tập đoàn Đầu tư Địa ốc No Va", "Công ty cổ phần Chứng khoán Vndirect"]
    assert K.hnx_issuer_names(names, hnx) == {
        "Ngân hàng Thương mại cổ phần Công thương Việt Nam": "Ngân hàng TMCP Công Thương Việt Nam",
        "Ngân hàng Thương mại cổ phần Phát triển thành phố Hồ Chí Minh": "Ngân hàng TMCP Phát Triển Thành Phố Hồ Chí Minh (HDBANK)",
        "Công ty cổ phần Tập đoàn Đầu tư Địa ốc No Va": "CTCP Tập Đoàn Đầu Tư Địa Ốc No Va"}


def test_market_month_keeps_each_bond_once():
    cols = K.MONTH_COLUMNS
    row = dict.fromkeys(cols, 0) | {"month": "2026-12", "bond_code": "X1"}
    priv = pd.DataFrame([row])
    pub = pd.DataFrame([row | {"bond_code": "X1"}, row | {"bond_code": "P1"}])
    assert K.overlap(priv["bond_code"], pub["bond_code"]) == ["X1"]
    out = K.market_month(priv, pub, drop=["X1"])
    assert out.set_index("bond_code")["segment"].to_dict() == {"X1": "private", "P1": "public"}
    with pytest.raises(ValueError, match="both segments"):
        K.market_month(priv, pub)


# ---------------------------------------------------------------- page: the private block stays as it was
def test_render_adds_views_without_touching_the_private_block():
    page = f"<html>{dashboard_data.CDN_TAG}</html>"
    a = dashboard_data.render(page, "js", {"q": 1})
    b = dashboard_data.render(page, "js", {"q": 1}, {"public": {"q": 2}, "all": {"q": 3}})
    blob = lambda h, i: re.search(rf'id="{i}">(.*?)</script>', h).group(1)
    assert blob(a, "pulse-data") == blob(b, "pulse-data") == '{"q":1}'
    assert json.loads(blob(b, "pulse-data-public")) == {"q": 2} and json.loads(blob(b, "pulse-data-all")) == {"q": 3}


def test_public_issuer_takes_its_hnx_sector_and_group():
    hnx = pd.DataFrame({"issuer": ["A", "A", "B"], "sector": ["Xây dựng", "Bất động sản", "Năng lượng"],
                        "issued_value": ["1", "5", "2"], "group_name": ["", "G", ""]})
    assert K.issuer_sector_group(hnx) == ({"A": "Bất động sản", "B": "Năng lượng"}, {"A": "G"})


def test_whole_market_reads_private_bonds_at_the_hnx_date():
    """HNX read on 07/12, VSDC on 12/12: a private bond late until 10/12, and one issued on 09/12, count as on 07/12."""
    bond = {"issuer": "A", "group_name": "", "sector": "Bất động sản", "currency": "VND", "maturity_date": "2029-01-01",
            "new_maturity_date": "", "maturity_change": "", "face_value": 1, "issued_value": 10**9,
            "outstanding_value": 10**9, "initial_issued_rate": "9", "tenor_original": "3"}
    m = pd.DataFrame([bond | {"bond_code": c, "issue_date": d} for c, d in (
        ("LATE1", "2026-01-05"), ("NEW1", "2026-12-09"), ("PUB1", "2026-12-09"))])
    month = {"month": "2026-12", "currency": "VND", "rate_type": "Cố định", "status": "outstanding",
             "remaining_tenor": "1-3y", "bought_value": 0, "matured_value": 0, "closing_value": 10**9, "break_value": 0}
    bm = pd.DataFrame([month | {"bond_code": c, "opening_value": 10**9 - new, "issued_value": new}
                       for c, new in (("LATE1", 0), ("NEW1", 10**9), ("PUB1", 10**9))])
    events = pd.DataFrame({"code": ["LATE1"], "kind": ["late"], "date": ["2026-12-01"]})
    notices = pd.DataFrame(columns=["code", "posted", "title_clean"])
    spells = pd.DataFrame({"code": ["LATE1"], "kind": ["coupon"], "start": ["2026-12-01"], "end": ["2026-12-10"]})

    def late_and_new(**dates):
        out = dashboard_data.build(m, bm, events, notices, "2026-12-12", spells, no_events={"PUB1"}, **dates)
        return dashboard_data.summary(out)["outstanding_credit_event_bn"], sum(r[out["iss_cols"].index("nb")] for r in out["iss"])
    assert late_and_new(private_asof="2026-12-07") == (1.0, 1)
    assert late_and_new() == (0, 2)

    def status(no_events):
        out = dashboard_data.build(m, bm, events, notices, "2026-12-12", spells, no_events=no_events)
        return out["status"][0], out["credit_event_data_available"]
    assert status(()) == ("Performing", True)
    assert status({"PUB1"}) == ("Performing", True)
    assert status({"PUB1", "LATE1", "NEW1"}) == ("Performing", False)
    with pytest.raises(AssertionError, match="one as-of month"):
        late_and_new(private_asof="2026-11-30")
