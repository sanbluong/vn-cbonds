"""Pure readers of the public-bond sources: VSDC detail page, VBMA monthly report, VBMA history file.
Fixtures: tests/fixtures/ (trimmed real pages of 2026-12-20). The VBMA history file is not in git
and is never copied into tests: its test uses a made-up sheet with the same header."""
import os

import pandas as pd
import pytest

from conftest import FIXTURES
from src.transform.vbma_history import COLUMNS, HEADER, public_rows, standard
from src.transform.vbma_report import appendix_rows, date_reading, headline
from src.transform.vsdc_html import detail_fields, registration_total, registrations, vn_int



def fixture(name):
    return open(os.path.join(FIXTURES, name), encoding="utf-8").read()


# ---------------------------------------------------------------- VSDC detail page
def test_vsdc_detail_fields():
    d = detail_fields(fixture("vsdc_detail_16591.html"))
    assert d["vsdc_code"] == "CII42013" and d["isin"].startswith("VN")
    assert d["bond_type"] == "Trái phiếu doanh nghiệp phát hành ra công chúng"
    assert d["face_value"] == 1000000 and d["registered_quantity"] == 12817
    assert d["issue_date"] == "02/11/2020" and d["maturity_date"] == "02/11/2025"


def test_vsdc_registration_history_sums_to_its_total():
    page = fixture("vsdc_detail_16591.html")
    rows = registrations(page)
    assert [r["quantity"] for r in rows] == [393876, -944, -2299, -18116, -359700]
    assert rows[0]["reason"] == "Đăng ký lần đầu" and rows[0]["date"] == "20/01/2021"
    assert rows[1]["round"] == "Điều chỉnh lần 1" and rows[4]["certificate"] == "N/A"
    assert sum(r["quantity"] for r in rows) == registration_total(page) == 12817


def test_vsdc_rate_text_keeps_its_lines():
    rate = detail_fields(fixture("vsdc_detail_8591.html"))["rate_text"]
    assert rate.startswith("+ Lãi suất áp dụng cho 02 kỳ hạn 06 tháng đầu tiên: 9,8%/năm\n+ Lãi suất")


@pytest.mark.parametrize("text, want", [("12.000.000", 12000000), ("-944", -944), ("100.000 đồng", 100000),
                                        ("- 3.427.161", -3427161), ("N/A", None), ("", None)])
def test_vn_int(text, want):
    assert vn_int(text) == want


# ---------------------------------------------------------------- VBMA monthly report
def report_pages():
    return fixture("vbma_2026_11_pages.txt").split("\n\f\n")


def test_vbma_headline():
    assert headline(report_pages()) == {"month": "2026-11", "issues": 28, "value_bn": 54083.0,
                                        "public_issues": 6, "public_value_bn": 21673.0, "public_ytd_bn": 81478.0}


def test_vbma_appendix_rows():
    rows = appendix_rows(report_pages(), "2026-11")
    assert len(rows) == 8 and [r["method"] for r in rows].count("CÔNG CHÚNG") == 2
    cii = rows[2]
    assert (cii["issuer"], cii["code"], cii["value_bn"], cii["issue_date"], cii["term_years"]) == (
        "CTCP ĐẦU TƯ HẠ TẦNG KỸ THUẬT THÀNH PHỐ HỒ CHÍ MINH", "CII426001", 5217.7121, "2026-11-23", 25.0)
    assert cii["sector"] == "XÂY DỰNG" and cii["rate"] == "12 KỲ ĐẦU: 0%/NĂM CÁC KỲ SAU: 14.5%/NĂM"


def test_vbma_appendix_code_and_method_on_one_line():
    page = ("TRÁI PHIẾU DOANH NGHIỆP PHÁT HÀNH TRONG THÁNG 9/2026\nKỲ HẠN \n(năm)\nCTCP A\nNGÂN HÀNG\n500\n"
            "FNACPO2631001 CÔNG CHÚNG\n9/14/2026\n7.5%/NĂM\n5\n")
    (row,) = appendix_rows([page], "2026-09")
    assert (row["code"], row["method"], row["issue_date"]) == ("FNACPO2631001", "CÔNG CHÚNG", "2026-09-14")


def test_vbma_appendix_stops_on_a_row_it_cannot_read():
    page = "TRÁI PHIẾU DOANH NGHIỆP PHÁT HÀNH TRONG THÁNG 9/2026\n(năm)\nX\n500\nABC1\nRIÊNG LẺ\n01/09/2026\n8%\n"
    with pytest.raises(ValueError, match="ABC1"):
        appendix_rows([page], "2026-09")


@pytest.mark.parametrize("text, month, want", [("03/11/2026", "2026-11", "2026-11-03"),
                                               ("9/14/2026", "2026-09", "2026-09-14"),
                                               ("11/9/2026", "2026-09", "2026-09-11"),
                                               ("05/06/2026", "2026-07", None), ("x", "2026-07", None)])
def test_date_reading_takes_the_report_month(text, month, want):
    assert date_reading(text, month)[0] == want


# ---------------------------------------------------------------- VBMA history file (made-up rows)
def sheet(**change):
    row = {h: "" for h in HEADER}
    row.update({"TÊN DOANH NGHIỆP": "CTCP A", "GTPH (TỶ ĐỒNG)": 500, "MÃ TRÁI PHIẾU": " AAA12601 ",
                "CÁCH THỨC PHÁT HÀNH": "công chúng ", "NGÀY PHÁT HÀNH": "2026-01-05", "KỲ HẠN (NĂM)": 3})
    row.update(change)
    return pd.DataFrame([row, {**row, "CÁCH THỨC PHÁT HÀNH": "RIÊNG LẺ", "MÃ TRÁI PHIẾU": "BBB"}])


def test_vbma_file_standard_columns_and_public_rows():
    df = standard(sheet())
    assert list(df.columns) == ["row", *COLUMNS] and list(df["row"]) == [2, 3]
    pub = public_rows(df)
    assert list(pub["code"]) == ["AAA12601"] and pub["issue_date"][0] == pd.Timestamp("2026-01-05")


def test_vbma_file_layout_change_stops():
    with pytest.raises(ValueError, match="missing"):
        standard(sheet().drop(columns=["MÃ TRÁI PHIẾU"]))
    with pytest.raises(ValueError, match="unknown"):
        standard(sheet().assign(NEW=1))
