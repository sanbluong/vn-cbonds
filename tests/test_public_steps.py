"""Public bonds, step 4: registration history states, VBMA date readings, choice of fetched copy, matching,
the master table, and VBMA data kept out of git. Made-up rows only (never the VBMA history file)."""
import os
import subprocess

import pandas as pd
import pytest

from conftest import ROOT
from src import paths
from src.io.public_rawstore import latest_by_key
from src.transform.public_bond_master import master, vbma_side, vsdc_side
from src.transform.public_match import match, name_sim, tier_of
from src.transform.vbma_report import date_reading
from src.transform.vsdc_html import registration_status, registrations

TAB = ('<div id="Detail_TCPH_TTDKCK" class="tab-pane fade"><table><thead><tr><th>STT</th></tr></thead>'
       '<tbody>{}</tbody></table></div>')
ROW = ('<tr><td>{}</td><td><span>{}</span></td><td>{}</td><td>{}</td><td>X/GCN</td><td>01/02/2021</td></tr>')
TOTAL = '<tr><td colspan="3"><span id="SUM_TTDKCK">Tổng cộng:</span></td><td><span id="SUM_SL_DKCK">{}</span></td></tr>'


# ---------------------------------------------------------------- registration history: absent is not zero
def test_empty_history_is_absent_not_zero():
    page = TAB.format("")
    assert registrations(page) is None
    assert registration_status(None, None, 29953240) == "absent"


def test_history_rows_and_their_state():
    page = TAB.format(ROW.format(1, "", "Đăng ký lần đầu", "1.000") + ROW.format(2, "Điều chỉnh lần 1", "Mua lại",
                                                                                  "-200") + TOTAL.format("800"))
    rows = registrations(page)
    assert [r["quantity"] for r in rows] == [1000, -200]
    assert registration_status(rows, 800, 800) == "ok"
    assert registration_status(rows, 800, 900) == "mismatch"


@pytest.mark.parametrize("page", ["<div>no tab</div>", TAB.format("<tr><td>1</td><td>x</td></tr>"),
                                  TAB.format(ROW.format(1, "", "Đăng ký lần đầu", "N/A"))])
def test_unreadable_history_stops(page):
    with pytest.raises(ValueError):
        registrations(page)


# ---------------------------------------------------------------- VBMA dates keep how they were read
@pytest.mark.parametrize("text, want", [("03/11/2026", ("2026-11-03", "dmy")), ("11/23/2026", ("2026-11-23", "mdy")),
                                        ("11/11/2026", ("2026-11-11", "same")), ("28/10/2026", (None, "unread")),
                                        ("", (None, "unread"))])
def test_date_reading(text, want):
    assert date_reading(text, "2026-11") == want


# ---------------------------------------------------------------- which fetched copy
def test_latest_ok_run_per_month():
    cols = ["script", "kind", "status", "set_name", "link_name", "path"]
    rows = [["vbma_monthly", "attachment", "200", "r1", "2026-10", "a"],
            ["vbma_monthly", "attachment", "200", "r1", "2026-11", "b"],
            ["vbma_monthly", "run_end", "ok", "r1", "", ""],
            ["vbma_monthly", "attachment", "200", "r2", "2026-11", "c"],      # run r2 failed: never used
            ["vbma_monthly", "run_end", "failed", "r2", "", ""],
            ["vbma_monthly", "attachment", "200", "r3", "2026-11", "d"],
            ["vbma_monthly", "attachment", "200", "r3", "2026-12", "e"],
            ["vbma_monthly", "run_end", "ok", "r3", "", ""]]
    got = latest_by_key(pd.DataFrame(rows, columns=cols), "vbma_monthly", "attachment", "link_name")
    assert list(zip(got["link_name"], got["path"])) == [("2026-10", "a"), ("2026-11", "d"), ("2026-12", "e")]


# ---------------------------------------------------------------- matching
def sides():
    t = pd.Timestamp
    vsdc = pd.DataFrame({"vsdc_code": ["AAA12601", "BBB12601", "BVBS12601", "CCC12201", "DDD12601"],
                         "issuer": ["CTCP Alpha", "Ngân hàng TMCP Beta", "Ngân hàng Chính sách Xã hội", "CTCP Gamma",
                                    "CTCP Delta"],
                         "issue_date": [t("2026-03-01"), t("2026-04-01"), t("2026-04-01"), t("2022-05-21"),
                                        t("2026-06-01")],
                         "maturity_date": [t("2029-03-01"), t("2033-04-01"), t("2031-04-01"), t("2025-05-21"),
                                           t("2029-06-01")],
                         "value_bn": [500.0, 1000.0, 3000.0, 80.0, 100.0]})
    vbma = pd.DataFrame({"row": [10, 11, 12, 13, 14],
                         "code": ["AAA12601", "BETA2026", "GAMMA22", "OLD2010", "BVBS-X"],
                         "issuer": ["CTCP ALPHA", "NHTMCP BETA", "CTCP GAMMA", "CTCP OMEGA", "NHCSXH"],
                         "issue_date": [t("2026-03-01"), t("2026-04-03"), t("2022-05-01"), t("2010-01-01"),
                                        t("2026-04-01")],
                         "maturity_date": [t("2029-03-01"), t("2033-04-03"), t("2025-05-01"), t("2015-01-01"),
                                           t("2031-04-01")],
                         "value_bn": [500.0, 1000.0, 200.0, 50.0, 3000.0]})
    return vsdc, vbma


def test_match_tiers_exclusions_and_loose_pairs():
    vsdc, vbma = sides()
    lk = match(vsdc, vbma).set_index("vsdc_code", drop=False)
    assert lk.loc["AAA12601", "match_tier"] == "code" and lk.loc["AAA12601", "used"]
    assert lk.loc["BBB12601", "match_tier"] == "close" and lk.loc["BBB12601", "vbma_row"] == 11
    gamma = lk.loc["CCC12201"]
    assert gamma["match_tier"] == "loose" and not gamma["used"]           # waits for confirm_match
    assert "BVBS12601" not in lk.index and 14 not in set(lk["vbma_row"].dropna())   # BVBS excluded
    assert lk.loc["DDD12601", "note"] == "vsdc only"
    assert list(lk.loc[lk["note"].eq("vbma only"), "vbma_row"]) == [13]


def test_fixes_confirm_reject_exclude():
    vsdc, vbma = sides()
    fx = pd.DataFrame({"kind": ["confirm_match", "reject_match", "exclude"],
                       "vsdc_code": ["CCC12201", "BBB12601", "DDD12601"], "vbma_row": ["12", "11", ""]})
    lk = match(vsdc, vbma, fx).set_index("vsdc_code", drop=False)
    assert lk.loc["CCC12201", "used"] and lk.loc["CCC12201", "note"] == "confirmed by public_fixes"
    assert lk.loc["BBB12601", "note"] == "vsdc only" and "DDD12601" not in lk.index
    with pytest.raises(ValueError, match="unknown kind"):
        match(vsdc, vbma, fx.assign(kind="typo"))


def test_match_does_not_depend_on_row_order():
    vsdc, vbma = sides()
    a = match(vsdc, vbma)
    b = match(vsdc.iloc[::-1].reset_index(drop=True), vbma.iloc[::-1].reset_index(drop=True))
    pd.testing.assert_frame_equal(a, b)


def test_name_sim_aliases_and_tiers():
    assert name_sim("Ngân hàng TMCP Bưu điện Liên Việt", "NHTMCP Lộc Phát Việt Nam") == 1.0
    assert name_sim("CTCP Alpha", "CTCP Beta") == 0.0
    assert tier_of(False, 30, 30, 1.0, 1.0) == "shifted" and tier_of(False, 0, 2, 0.0, 1.001) == "numeric"
    assert tier_of(False, 30, 200, 1.0, 1.0) is None


# ---------------------------------------------------------------- master: VSDC first, VBMA fills
def staging_rows():
    lst = pd.DataFrame({"vsdc_code": ["AAA12601", "SHB410030"], "isin": ["VN1", "VN2"],
                        "issuer": ["CTCP Alpha", "NH SHB"], "term": ["03 năm", "10 năm"],
                        "issue_date": ["01/03/2026", "01/01/2020"], "maturity_date": ["01/03/2029", "01/01/2030"],
                        "quantity": ["4.000", "29.953.240"], "status": ["Hiệu lực", "Hiệu lực"], "detail_id": ["1", "2"]})
    det = pd.DataFrame({"vsdc_code": ["AAA12601", "SHB410030"], "bond_name": ["x", "y"],
                        "face_value": ["100000", "100000"], "registered_quantity": ["4000", "29953240"],
                        "first_quantity": ["5000", ""], "registration_status": ["ok", "absent"],
                        "rate_text": ["Lãi suất cố định 8,2%/năm", "Theo Bản cáo bạch"], "coupon_text": ["", ""]})
    vb = pd.DataFrame({"row": ["10", "11"], "code": ["AAA12601", "OLD"], "issuer": ["CTCP ALPHA", "CTCP OMEGA"],
                       "sector": ["XÂY DỰNG", "BẤT ĐỘNG SẢN"], "issue_date": ["2026-02-27", "2010-01-01"],
                       "maturity_date": ["2029-02-27", "2015-01-01"], "value_bn": ["0.6", "50"], "rate": ["0.09", "0.1"],
                       "bond_kind": ["", ""], "collateral": ["", ""], "term_years": ["3", "5"]})
    return lst, det, vb


def test_master_vsdc_wins_and_vbma_fills():
    lst, det, vb = staging_rows()
    links = pd.DataFrame({"vsdc_code": ["AAA12601", "SHB410030", None], "vbma_row": pd.array([10, None, 11], "Int64"),
                          "match_tier": ["code", "", ""], "used": [True, False, False]})
    out = master(vsdc_side(lst, det), vbma_side(vb), links, list(paths.PUBLIC_MASTER_COLUMNS)).set_index("code")
    a = out.loc["AAA12601"]
    assert a["issue_date"] == "2026-03-01" and a["sector"] == "XÂY DỰNG" and a["source"] == "vsdc+vbma"
    assert a["issued_value"] == 5000 * 100000 and a["registered_value"] == 4000 * 100000   # first registration
    assert a["rate_source"] == "vsdc" and a["issue_date_diff_days"] == 2
    assert a["vbma_value"] == 600_000_000 and a["value_ratio"] == round(5 / 6, 4) and a["value_check"] == "differs"
    assert old_check(out) == ""
    shb = out.loc["SHB410030"]
    assert shb["value_source"] == "vsdc_registered" and shb["issued_quantity"] == 29953240
    assert shb["registration_status"] == "absent" and shb["rate_source"] == ""
    old = out.loc["OLD"]
    assert old["source"] == "vbma" and old["issued_value"] == 50_000_000_000 and pd.isna(old["registered_value"])
    assert old["rate_source"] == "vbma" and old["rate_text"] == "0.1"
    assert list(out.reset_index().columns) == list(paths.PUBLIC_MASTER_COLUMNS)


def old_check(out):
    return out.loc["OLD", "value_check"]


def test_master_splits_an_unconfirmed_loose_pair():
    lst, det, vb = staging_rows()
    links = pd.DataFrame({"vsdc_code": ["AAA12601", "SHB410030"], "vbma_row": pd.array([10, 11], "Int64"),
                          "match_tier": ["loose", "code"], "used": [False, True]})
    out = master(vsdc_side(lst, det), vbma_side(vb), links, list(paths.PUBLIC_MASTER_COLUMNS))
    alpha = out[out["code"].str.startswith("AAA12601")]       # the VBMA row has the same code: own key '<code>#<row>'
    assert sorted(alpha["source"]) == ["vbma", "vsdc"] and set(alpha["match_tier"]) == {"loose_unconfirmed"}
    assert sorted(alpha["code"]) == ["AAA12601", "AAA12601#10"] and out["code"].is_unique


# ---------------------------------------------------------------- VBMA data stays out of git
def test_vbma_data_files_are_ignored_by_git():
    files = [paths.rel(p) for p in paths.VBMA_DATA_FILES]
    try:
        r = subprocess.run(["git", "check-ignore", *files], cwd=ROOT, capture_output=True, text=True)
        tracked = subprocess.run(["git", "ls-files", *files], cwd=ROOT, capture_output=True, text=True).stdout
    except FileNotFoundError:
        pytest.skip("git not found")
    assert sorted(r.stdout.split()) == sorted(files) and tracked == ""
    assert set(paths.VBMA_DATA_FILES) <= set(paths.PUBLIC_FILES)
    assert all(os.path.commonpath([p, paths.DATA]) == paths.DATA for p in paths.PUBLIC_FILES)
