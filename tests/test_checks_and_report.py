"""Pure pieces of the reconcile checks and the dashboard."""
from datetime import date

import pandas as pd

from src.report import dashboard_data as PU
from src.transform import bond_checks as MC


def test_master_check_reconcile():
    bm = pd.DataFrame({"bond_code": ["A", "B"], "status": ["Đang lưu hành"] * 2, "face_value": ["100000"] * 2,
                       "issued_value": ["1000000", "1000000"], "outstanding_value": ["800000", "500000"],
                       "maturity_date": ["2030-01-01"] * 2, "new_maturity_date": [""] * 2,
                       "maturity_change": [""] * 2, "issue_date": ["2024-01-01"] * 2,
                       "currency": ["VND"] * 2})
    rp = pd.DataFrame({"bond_code": ["A"], "status": ["Hiệu lực"], "quantity_bought_back": ["2"],
                       "quantity_after_buyback": ["8"], "buyback_date": ["01-06-2024"],
                       "posted_date": ["02-06-2024"]})
    r, flags = MC.reconcile(bm, [rp, rp.iloc[0:0]], date(2026, 12, 7))
    assert r["recon_reason"].tolist() == ["", "reduction_without_repurchase_record"]
    assert flags["invalid_face_value"] == 0


def test_dashboard_render():
    page = "<html>" + PU.CDN_TAG + "<script>main()</script></html>"
    html = PU.render(page, "var Chart=1;", {"asof": "2026-12-07", "x": "</script>"})
    assert '<script type="application/json" id="pulse-data">{"asof":"2026-12-07","x":"\\u003c/script>"}</script>' in html
    assert "<script>var Chart=1;</script><script>main()</script>" in html and "cdn.jsdelivr" not in html


def test_pulse_helpers():
    assert PU.qidx("2021-01") == 0 and PU.qidx("2021-12") == 3 and PU.qidx("2026-12") == 23
    assert [PU.tenor_bucket(x) for x in (0.5, 3, 3.5, 5, 7, 10, 15)] == [0, 0, 1, 1, 2, 2, 3]
    assert PU.late_what("Thanh toán gốc, lãi trái phiếu chậm") == "both"
    assert PU.late_what("Chậm thanh toán lãi trái phiếu") == "coupon"
    assert PU.late_what("Chậm trả nợ gốc") == "principal"
    assert PU.late_what("Thông báo khác") == ""
