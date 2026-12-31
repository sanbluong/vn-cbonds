"""Edge cases of the 12-month event rate (incidence of a first event, agreed 2026-12-20), on a small made-up market
whose answers are counted by hand below; the same page data is run through the page script in Node (when Node is
installed) so that Python and JavaScript are held to the same hand counts.

Market: one sector, quarters Q1 2021 (q0) .. Q2 2022 (q5). 10 bonds outstanding in January 2021.
    B1  outstanding throughout             first late payment q2
    B2  outstanding throughout             first late payment q0  (before the window of q4 and q5)
    B5  outstanding at q0, repaid in q1    first late payment q1  (no longer outstanding at the end)
    B3  issued q3                          first late payment q4  (issued in the window)
    B4  issued q2                          first late payment q5
    B6  issued q2, N1 issued q0, N2 issued q1, P1..P7 outstanding throughout: no event
Bonds outstanding at the quarter end: q0 11 (10 + N1), q1 11 (B5 repaid, N2 issued), q2 13, q3 14, q4 14, q5 14.
New bonds per quarter: q0 1, q1 1, q2 2, q3 1, q4 0, q5 0.

Expected late-payment rate (at risk = outstanding at the window start - earlier late payers + new bonds):
    q0 (window q0, start = Jan 2021 stock 10): earlier 0, new 1 -> at risk 11; first in window: B2 -> 1/11
    q4 (window q1..q4, start = end q0, 11):  earlier B2, new 1+2+1+0 = 4 -> 14; B5, B1, B3 -> 3/14
    q5 (window q2..q5, start = end q1, 11):  earlier B2 (B5 is repaid: not in the start stock), new 2+1 = 3
                                             -> 13; B1, B3, B4 -> 3/13
"""
import importlib.util
import os

import pytest

from src import paths as P
from src.report import dashboard_data

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("check_dashboard", os.path.join(ROOT, "tools", "check_dashboard.py"))
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)

ALL = [-1, 0, 1, 2, 3, 4, 5]
MONTH = {0: "2021-02", 1: "2021-05", 2: "2021-08", 3: "2021-11", 4: "2022-02", 5: "2022-05"}
EXPECTED = {0: (1, 11, 10, 0, 1), 4: (3, 14, 11, 1, 4), 5: (3, 13, 11, 1, 3)}   # bonds, at risk, start, earlier, new


def market():
    n = [11, 11, 13, 14, 14, 14]
    nb = [1, 1, 2, 1, 0, 0]

    def ev(code, first_q, live, iq=None):
        e = {"c": code, "i": 0, "s": 0, "q": {"late": [first_q]}, "f": {"late": [MONTH[first_q], 100.0]},
             "lq": live, "n": {"late": ["1", MONTH[first_q] + "-15"]}}
        if iq is not None:
            e["iq"] = iq
        return e

    return {
        "asof": "2022-06-30", "last_month": "2022-06", "n_bonds": 20,
        "quarters": ["Q1 2021", "Q2 2021", "Q3 2021", "Q4 2021", "Q1 2022", "Q2 2022"],
        "sectors": ["Banks"], "rates": ["Fixed", "Mixed", "Floating", "Not stated"],
        "tenors": ["Up to 3y", "3-5y", "5-10y", "Over 10y"], "remaining": ["Under 1y", "1-3y", "3-5y", "Over 5y"],
        "status": ["Performing", "Extended", "Late payment", "Payment-method change"],
        "cube_cols": ["q", "s", "e", "out", "ext", "late", "pay", "n", "iss", "buy", "mat", "gap", "nx", "ox"],
        "cube": [[q, 0, 0, 100.0 * n[q], 0.0, 0.0, 0.0, n[q], 100.0 * nb[q], 10.0, 100.0 if q == 1 else 0.0, 0.0, 0, 0.0]
                 for q in range(6)],
        "open_cols": ["s", "e", "v", "n", "nx"], "open": [[0, 0, 1000.0, 10, 0]],
        "comp_cols": ["q", "s", "e", "dim", "class", "v"], "comp": [],
        "iss_cols": ["q", "s", "e", "tenor", "v", "rw", "rv", "tw", "tv", "nb", "nt", "nx"],
        "iss": [[q, 0, 0, 0, 100.0 * nb[q], 900.0 * nb[q], 100.0 * nb[q], 300.0 * nb[q], 100.0 * nb[q], nb[q], nb[q], 0]
                for q in range(6) if nb[q]],
        "iss_by_cols": ["q", "issuer", "e", "v", "rw", "rv", "tw", "tv", "nb"], "iss_by": [],
        "cohort_cols": ["year", "s", "e", "iss", "mat", "buy", "out", "gap"], "cohorts": [],
        "fut_cols": ["month", "s", "e", "status", "issuer", "v"], "fut": [["2022-09", 0, 0, 0, 0, 200.0]],
        "events": [ev("B1", 2, ALL), ev("B2", 0, ALL), ev("B5", 1, [-1, 0]),
                   ev("B3", 4, [3, 4, 5], iq=3), ev("B4", 5, [2, 3, 4, 5], iq=2)],
        "issuers": [{"n": "Issuer A", "g": "", "s": 0, "o0": [100.0 * x for x in n], "o1": [0.0] * 6}],
        "fx": [], "notes": {"rate_excluded_since_2021": 0, "issuers_listed": 1},
    }


def late(k):
    r = k["event_rate_12m"]["late"]
    return r["bonds"], r["at_risk"], r["stock_start"], r["earlier"], r["new_bonds"]


@pytest.mark.parametrize("q", sorted(EXPECTED))
def test_event_rate_edges_python(q):
    k = dashboard_data.kpis(market(), q)
    assert late(k) == EXPECTED[q]
    assert k["event_rate_12m"]["late"]["rate"] == EXPECTED[q][0] / EXPECTED[q][1]
    assert k["event_rate_12m"]["ext"] == {"rate": 0.0, "bonds": 0, "at_risk": EXPECTED[q][2] + EXPECTED[q][4],
                                          "stock_start": EXPECTED[q][2], "earlier": 0, "new_bonds": EXPECTED[q][4]}


def test_event_rate_edges_page(tmp_path):
    node = check.find_node()
    if not node:
        pytest.skip("NOT RUN: Node.js not found, the page script was not tested")
    out = market()
    out["kpi_check"] = dashboard_data.kpis(out)
    page = tmp_path / "dashboard_template.html"
    with open(P.DASHBOARD_TEMPLATE, encoding="utf-8") as f:
        page.write_text(dashboard_data.render(f.read(), "", out), encoding="utf-8")
    res = check.run_page(node, str(page))
    assert res["self_check"]["ok"], res["self_check"]
    for q, js in enumerate(res["kpis"]):
        assert check.differences(dashboard_data.kpis(out, q), js) == [], q
        if q in EXPECTED:
            assert late(js) == EXPECTED[q]


def test_without_node_the_check_says_not_run(monkeypatch, capsys):
    monkeypatch.setattr(check, "find_node", lambda: None)
    with pytest.raises(SystemExit) as e:
        check.main()
    assert e.value.code == check.NOT_RUN
    assert "NOT RUN" in capsys.readouterr().out


def test_due_12m_at_the_last_quarter_is_the_as_of_window():
    """The same months as the table Largest maturities: the as-of month and the 11 after it (decided 2026-12-22)."""
    out = market()
    out["fut"] = [[m, 0, 0, 0, 0, v] for m, v in (("2022-06", 1.0), ("2022-09", 2.0), ("2023-05", 4.0), ("2023-06", 8.0))]
    assert dashboard_data.kpis(out)["due_12m_bn"] == 7.0


def test_bonds_without_event_data_are_not_at_risk():
    out = market()
    for r in out["cube"]:
        r[out["cube_cols"].index("nx")] = r[out["cube_cols"].index("n")]
    out["open"][0][4] = out["open"][0][3]
    for r in out["iss"]:
        r[-1] = r[-3]
    out["events"] = []
    assert dashboard_data.kpis(out)["event_rate_12m"]["late"]["rate"] is None


def test_event_rules_agree():
    """A late state without a late event, and a whole market with less under events than its private part, are errors."""
    import pandas as pd
    out, whole = market(), market()
    for o in (out, whole):
        o["cube_cols"].append("lx")
        o["cube"] = [r + [5.0] for r in o["cube"]]
    ev = pd.DataFrame({"code": ["A"], "kind": ["late"]})
    sp = pd.DataFrame({"code": ["A", "B", "X"]})
    assert dashboard_data.event_errors(ev, sp, ["A"], out, whole) == []
    assert "B" in dashboard_data.event_errors(ev, sp, ["A", "B"], out)[0]
    whole["cube"][-1][-1] = 0.0
    assert len(dashboard_data.event_errors(ev, sp, ["A"], out, whole)) == 1
