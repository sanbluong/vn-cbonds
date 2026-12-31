"""Pure pieces of ledger, bond master and bond_month."""
from datetime import date

import pandas as pd

from src.report import payment_summary as S
from src.transform import bond_month as B
from src.transform import payment_ledger as L
from src.transform import bond_master as M


def test_ledger_notices_and_attach():
    n = pd.DataFrame({"label": ["payment_late", "payment_completion", "others"], "bond_codes": ["A1;B2", "A1", "A1"],
                      "repost_same_day": ["False"] * 3, "posted_at": ["2024-05-03 10:00", "2024-07-01 08:00", "2024-01-01"],
                      "late_stage": ["notice", "", ""], "file_ref_id": ["1", "2", "3"], "is_correction": ["False"] * 3,
                      "company_name": ["X"] * 3, "title_clean": ["t"] * 3})
    notes = L.load_notices(n)
    assert notes[["code", "kind"]].values.tolist() == [["A1", "late_notice"], ["B2", "late_notice"], ["A1", "completion"]]
    assert len(L.load_notices(n, asof=date(2024, 6, 1))) == 2
    led = pd.DataFrame({"code": ["A1", "A1"], "scheduled_date": [date(2024, 5, 1), date(2024, 11, 1)],
                        "outstanding": [True, True]})
    att = L.attach(led, notes)
    assert att == [{"idx": 0, "unmapped": ""}, {"idx": None, "unmapped": "bond_not_in_schedule"},
                   {"idx": 0, "unmapped": ""}]


def test_summary_helpers():
    assert S.pct(1, 4) == "25.0%" and S.pct(1, 0) == "-"
    assert S.md(pd.DataFrame({"a": [1], "b": ["x"]})) == "| a | b |\n|---|---|\n| 1 | x |"
    assert S.md(pd.DataFrame({"year": [2024], "payments": [1234]})) == "| Year | Payments due |\n|---|---|\n| 2024 | 1,234 |"


def test_master_helpers():
    assert M.to_int(" 1000.0 ") == 1000 and M.to_int("") == 0
    assert M.tenor_years("2020-08-28", "2027-11-28") == "7.25" and M.tenor_years("2024-01-01", "2024-07-01") == "0.50" \
        and M.tenor_years("", "2027-01-01") == ""
    a = pd.DataFrame({"x": ["1"]})
    assert M.compare_with_staging(a, a.copy()) == ""
    assert M.compare_with_staging(a, pd.DataFrame({"x": ["2"]})) == "1 rows differ"
    led = pd.DataFrame({"bond_code": ["A", "A", "B"], "credit_event": ["True", "True", "False"],
                        "scheduled_date": ["2024-05-01", "2023-01-01", "2024-01-01"],
                        "extended": ["False", "True", "False"], "n_late_notice": ["1", "0", "0"]})
    first, kind = L.first_credit_events(led)
    assert first.to_dict() == {"A": "2023-01-01"} and kind.to_dict() == {"A": "extended"}
    led = pd.DataFrame({"bond_code": ["A", "A", "B"], "scheduled_date": ["2023-01-01", "2024-01-01", "2024-01-01"],
                        "extended": ["True", "False", "False"], "first_extend_notice": ["", "", ""],
                        "first_late_notice": ["", "2024-01-05", ""], "first_late_update": ["", "", ""],
                        "first_pay_change": ["", "", "2024-02-01"]})
    ev = L.credit_event_dates(led)
    assert ev.values.tolist() == [["A", "ext", "2023-01-01", "extended"], ["A", "late", "2024-01-05", "late_notice"],
                                  ["B", "pay", "2024-02-01", "pay_change"]]


def test_tenor_buckets():
    assert B.tenor_bucket(pd.Timestamp("2024-01-01"), pd.Timestamp("2025-06-01")) == "1-3y"
    assert B.tenor_bucket(pd.Timestamp("2024-01-01"), pd.Timestamp("2023-06-01")) == "overdue"


def test_issue_events():
    row = {"code": "A", "issue": pd.Timestamp("2021-01-01"), "list_issued": 100}
    assert B.issue_events(row, {}) == ([(pd.Timestamp("2021-01-01"), 100.0)], "bond_list")
    tr = {"A": [(pd.Timestamp("2021-03-01"), 60)]}
    assert B.issue_events(row, tr) == ([(pd.Timestamp("2021-01-01"), 40.0), (pd.Timestamp("2021-03-01"), 60.0)],
                                       "release+bond_list")



def test_hnx_corrections_rules_sync_and_apply():
    from src.transform import hnx_corrections as F
    b = pd.DataFrame({"bond_code": ["A", "B", "C"], "issue_rate": ["520", "8.5", "9"],
                      "issued_quantity": ["10", "0", "5"], "issue_date": ["01-01-2020", "01-01-2020", "01-01-2020"],
                      "maturity_date": ["01-01-2022", "01-01-2023", "01-01-2020"],
                      "tenor": ["2 Năm", "3 Năm", "731 Năm"]})
    s = F.suspects("bond_list", b)
    assert set(zip(s["row_key"], s["rule"])) == {("A", "rate_over_25"), ("B", "issued_zero"),
                                                ("C", "issue_not_before_maturity"), ("C", "tenor_number_too_big")}
    assert s.loc[s["rule"].eq("rate_over_25"), "suggested_value"].item() == "5.2"
    rep = pd.DataFrame({"bond_code": ["X", "X"], "posted_date": ["02-01-2021"] * 2, "issue_date": ["01-01-2021"] * 2,
                        "buyback_date": ["01-01-2020", "01-01-2020"],
                        "value_bought_back": ["5", "1"],
                        "value_before_buyback": ["3", "3"],
                        "value_after_buyback": ["-2", "2"]})
    assert list(F.row_keys("repurchase", rep)) == ["X|02-01-2021|01-01-2020", "X|02-01-2021|01-01-2020#2"]
    sr = F.suspects("repurchase", rep)
    assert sorted(sr["rule"]) == ["event_before_issue", "event_before_issue", "outstanding_is_after_buyback",
                                  "outstanding_is_after_buyback"]
    after = sr[sr["rule"].eq("outstanding_is_after_buyback")].set_index("column")["suggested_value"]
    assert after.to_dict() == {"value_before_buyback": "8",
                               "value_after_buyback": "3"}
    t, n, d = F.sync(None, {"bond_list": b})
    assert n == 4 and d == 0 and "status" not in t
    assert set(F.states(t, {"bond_list": b})) == {"open"}
    same, k = F.apply("bond_list", b, t)          # nothing checked: nothing applied
    assert k == 0 and same.drop(columns=F.FULL_BUYBACK).equals(b)   # + the blank hand-filled column
    t.loc[t["rule"].eq("rate_over_25"), ["fixed_value", "checked"]] = ["5.2", "y"]
    t2, n2, d2 = F.sync(t, {"bond_list": b})      # person columns kept, nothing new
    assert n2 == 0 and d2 == 0
    assert F.states(t2, {"bond_list": b})[t2["row_key"].eq("A")].item() == "applied"
    fixed, k = F.apply("bond_list", b, t2)
    assert k == 1 and fixed.loc[0, "issue_rate"] == "5.2"
    b2 = b.copy()
    b2.loc[0, "issue_rate"] = "5.3"   # HNX corrected it: fix kept but no longer applied
    b2.loc[1, "issued_quantity"] = "7"                    # HNX fixed B: its untouched row is dropped
    t3, _, d3 = F.sync(t2, {"bond_list": b2})
    assert d3 == 1 and "B" not in set(t3["row_key"])
    assert F.states(t3, {"bond_list": b2})[t3["row_key"].eq("A")].item() == "hnx_changed"
    assert F.apply("bond_list", b2, t3)[1] == 0


def test_principal_left_reported_by_the_company():
    """No Va Thảo Điền 2026: HNX shows 2,300 bn outstanding and no buyback, the company 2,021 then 997 bn left."""
    from src.transform import hnx_corrections as F
    b = pd.DataFrame([{**dict.fromkeys(F.REQUIRED_COLUMNS["bond_list"], ""), "bond_code": c, "face_value": "100000", "currency": "VNĐ",
                       "issued_quantity": "23000000", "outstanding_quantity": "23000000", "issue_date": "05-09-2022",
                       "maturity_date": "05-09-2027", "status": "Lưu hành toàn bộ"} for c in ("A", "B")])
    rep = pd.DataFrame([{**dict.fromkeys(F.REQUIRED_COLUMNS["repurchase"], ""), "bond_code": "B", "status": "Hiệu lực",
                         "buyback_date": "01-06-2026"}])
    def rows(*left, code="A", hnx="23000000", checked="y"):
        return pd.DataFrame([{**dict.fromkeys(F.COLUMNS, ""), "table": "bond_list", "row_key": code, "column": f"principal_left {d}",
                              "hnx_value": hnx, "fixed_value": v, "checked": checked} for d, v in left])
    two = rows(("24-12-2026", "997"), ("29-05-2026", "2021,2582"))
    tables = {"bond_list": b, "repurchase": rep}
    assert F.bad_fixes(two, tables, "2026-12-27") == [] and F.states(two, tables).tolist() == ["applied"] * 2
    assert F.sync(two, tables)[0]["column"].tolist() == two["column"].tolist()
    fb, fr, n = F.with_principal_left(b, rep, two)
    assert n == 2 and fb["outstanding_quantity"].tolist() == ["9970000", "23000000"]
    new = fr[fr["bond_code"].eq("A")]
    assert new["buyback_date"].tolist() == ["29-05-2026", "24-12-2026"]
    assert new["quantity_bought_back"].tolist() == ["2787418", "10242582"]
    assert new["quantity_after_buyback"].tolist() == ["20212582", "9970000"]
    assert F.below_hnx(b, fb) == (1, 1303.0)
    assert F.with_principal_left(b, rep, rows(("24-12-2026", "997"), checked=""))[2] == 0        # not checked: not used
    # HNX has its own numbers: a buyback row since the first report, or another outstanding
    theirs = {**tables, "repurchase": rep.assign(**{"bond_code": "A"})}
    assert F.states(two, theirs).tolist() == ["hnx_changed"] * 2 and F.with_principal_left(b, theirs["repurchase"], two)[2] == 0
    moved = b.assign(**{"outstanding_quantity": "9000000"})
    assert F.with_principal_left(moved, rep, two)[2] == 0
    ended = b.assign(**{"outstanding_quantity": "0", "status": "Hết lưu hành"})                    # the maturity: the past stays
    fb, fr, n = F.with_principal_left(ended, rep, two)
    assert n == 2 and fb["outstanding_quantity"].tolist() == ["0", "0"]
    for bad in (rows(("24-12-2026", "1.004")), rows(("24-12-2026", "2500")), rows(("28-12-2026", "997")), rows(("24-12-2026", "997"), code="Z"),
                rows(("29-05-2026", "997"), ("24-12-2026", "1004")), rows(("32-12-2026", "997")), rows(("24-12-2026", "997"), hnx="")):
        assert len(F.bad_fixes(bad, tables, "2026-12-27")) == 1


def test_hnx_corrections_excel_repair_and_checks():
    from src.transform import hnx_corrections as F
    assert F.excel_repair("value_bought_back", "2.4E+11") == "240000000000"
    assert F.excel_repair("buyback_date", "30-12-20") == "30-12-2020"
    assert F.excel_repair("tenor", "2577 Ngày") == "2577 Ngày"
    assert F.same_value("-90.0", "-90") and not F.same_value("5.2", "5.3")
    b = pd.DataFrame({"bond_code": ["A"], "face_value": ["100000"], "issued_quantity": ["0"],
                      "issue_date": ["01-01-2020"], "maturity_date": ["01-01-2022"]})
    fx = pd.DataFrame([{"table": "bond_list", "row_key": "A", "column": "issued_quantity", "hnx_value": "0",
                        "rule": "", "suggested_value": "", "fixed_value": "300000000000", "checked": "y", "note": ""}])
    assert "number of bonds" in F.bad_fixes(fx, {"bond_list": b})[0]
    fx.loc[0, "fixed_value"] = "3000000"
    assert F.bad_fixes(fx, {"bond_list": b}) == []


def test_master_maturity_change():
    from src.transform.bond_master import maturity_change as mc
    asof = "2026-12-07"
    assert mc("2028-12-19", "2028-12-19", 0, ("2022-09-16", "buyback"), asof) == ("2022-09-16", "buyback")   # YMGH
    assert mc("2029-02-02", "2029-02-02", 0, ("2026-03-12", "conversion"), asof) == ("2026-03-12", "conversion")
    assert mc("2025-05-28", "2027-03-06", 5, None, asof) == ("2027-03-06", "extend")
    assert mc("2025-05-28", "2027-03-06", 0, ("2026-01-01", "buyback"), asof) == ("2026-01-01", "extend+buyback")
    assert mc("2024-01-01", "2024-01-01", 0, ("2023-12-20", "buyback"), asof) == ("2023-12-20", "buyback")   # days before: still a buyback
    assert mc("2024-01-01", "2024-01-01", 0, ("2024-01-01", "buyback"), asof) == ("", "")   # on the maturity date: repaid at maturity
    assert mc("2030-01-01", "2030-01-01", 0, None, asof) == ("", "unknown")
    assert mc("2024-01-01", "2024-01-01", 0, None, asof) == ("", "")


def test_staging_cross_rules():
    from src.transform import hnx_corrections as F
    b = pd.DataFrame({"bond_code": ["A", "B"], "status": ["Hết lưu hành"] * 2, "issue_date": ["01-01-2020"] * 2,
                      "maturity_date": ["01-01-2029", "01-01-2029"], F.RATE: ["0", "0"]})
    r = pd.DataFrame({"bond_code": ["B"], F.REMAINING: ["0"]})
    rel = pd.DataFrame({"bond_code": ["A"], "status": ["Hiệu lực"], "issue_date": ["02-01-2020"]})
    x = F.cross_suspects({"bond_list": b, "repurchase": r, "release": rel.assign(**{"interest_type": ["Zero coupon"]})}, "2026-12-07")
    assert set(zip(x["row_key"], x["rule"])) == {("A", "retired_early_no_buyback"), ("A", "issue_date_differs_release"),
                                                 ("B", "rate_zero_not_zero_coupon")}


def test_staging_full_buyback_date_by_hand():
    from src.transform import hnx_corrections as F
    from src.transform.bond_master import first_full_buyback
    b = pd.DataFrame({"bond_code": ["A"], "status": ["Hết lưu hành"], "issue_date": ["01-01-2020"],
                      "maturity_date": ["01-01-2029"]})
    t, _, _ = F.sync(None, {"bond_list": b}, "2026-12-07")
    assert list(t["column"]) == [F.FULL_BUYBACK] and F.states(t, {"bond_list": b}).tolist() == ["open"]
    t.loc[0, ["fixed_value", "checked"]] = ["15-03-2024", "y"]
    assert F.bad_fixes(t, {"bond_list": b}) == []
    fixed, n = F.apply("bond_list", b, t)
    assert n == 1 and fixed.loc[0, F.FULL_BUYBACK] == "15-03-2024"
    rep = pd.DataFrame(columns=["bond_code", "buyback_date", "value_after_buyback"])
    assert first_full_buyback(rep, fixed) == {"A": ("2024-03-15", "buyback")}
    conv = pd.DataFrame({"bond_code": ["A"], "conversion_date": ["12-03-2023"],
                         "value_after_conversion": ["0"]})
    assert first_full_buyback(rep, fixed, conv) == {"A": ("2023-03-12", "conversion")}


def test_typo_pairs_and_full_buyback_rule():
    th = pd.DataFrame({"bond_code": ["G", "G", "I", "I"], "maturity": ["2024-04-15", "2024-03-20", "2023-02-14", "2022-02-14"],
                       "first_seen": ["2021-04-28", "2024-03-26", "2021-08-02", "2021-08-10"],
                       "terms_version": ["0", "1", "0", "1"], "change": ["original_observed", "possible_typo"] * 2,
                       "in_force": ["False", "True", "True", "False"]})
    r = B.typo_pairs_resolved(th)
    assert r[["bond_code", "maturity", "terms_version"]].values.tolist() == [["G", "2024-03-20", "0"], ["I", "2023-02-14", "0"]]
    rep = pd.DataFrame({"bond_code": ["X", "X", "X", "Y"], "status": ["Hết hiệu lực", "Hiệu lực", "Hiệu lực", "Hiệu lực"],
                        "buyback_date": ["06-02-2024", "06-02-2024", "24-08-2026", "01-01-2023"],
                        "left": ["0", "4410", "0", "0"]})
    assert M._first_zero(rep, "bond_code", "buyback_date", "left") == {"X": "2026-08-24", "Y": "2023-01-01"}


def test_unattached_extension_notices():
    """An extension notice no payment took becomes one event row at the posted date (decided 2026-12-19): not when
    the bond already shows an extension, not after a full buyback; a notice after maturity still counts."""
    d = date.fromisoformat
    notes = pd.DataFrame({"code": ["A", "A", "B", "C", "D", "E"], "file_ref_id": ["1", "2", "3", "4", "5", "6"],
                          "posted": [d("2023-05-09"), d("2023-06-01"), d("2023-05-09"), d("2024-03-01"),
                                     d("2023-10-30"), d("2023-01-01")],
                          "kind": "extend_notice", "unmapped": ["no_payment_in_window"] * 5 + [""]})
    led = pd.DataFrame({"code": ["B", "D"], "extended": [True, False], "n_extend_notice": [0, 0]})
    names = {c: c + "_BOND" for c in "ABCDE"}
    rows, excluded = L.unattached_extensions(notes, led, {"C": "2024-02-10"}, names)
    assert list(rows["code"]) == ["A", "D"]                      # B already extended, C bought back, E attached
    a = rows.iloc[0]
    assert (a["bond_code"], a["scheduled_date"], a["n_extend_notice"]) == ("A_BOND", d("2023-05-09"), 2)
    assert "1,2" in a["note"] and "posted date" in a["note"] and a["credit_event"]
    assert [e["code"] for e in excluded] == ["C"]
    assert L.unattached_extensions(notes, led, {}, names, extended_codes={"A"})[0]["code"].tolist() == ["C", "D"]
    # a bond with a later notice on a payment keeps an earlier notice no payment took (NPECH2126001, 2026-12-21)
    led2 = pd.DataFrame({"code": ["B", "D", "A"], "extended": [True, False, False], "n_extend_notice": [0, 0, 1],
                         "first_extend_notice": [None, None, d("2023-05-20")]})
    r2 = L.unattached_extensions(notes, led2, {"C": "2024-02-10"}, names)[0]
    assert list(r2["code"]) == ["A", "D"] and r2.iloc[0]["n_extend_notice"] == 1     # only notice 1 is earlier
    # the check: every extension notice shows up in the ledger
    ledger = pd.DataFrame({"bond_code": ["A", "B"], "event_type": ["extend_notice", "principal"],
                           "in_force": ["True", "False"], "n_extend_notice": ["2", "0"]})
    assert L.uncovered_extensions(ledger, notes, {"C": "2024-02-10"}) == ["D", "E"]


def test_event_source_notices():
    """Each credit event carries its source notice (H, 2026-12-19): same-kind notice on its date, or for a
    replaced maturity the latest extension notice from 400 days before it to 31 days after it."""
    d = date.fromisoformat
    ev = pd.DataFrame({"code": ["A", "A", "B"], "kind": ["late", "ext", "ext"],
                       "date": ["2023-05-30", "2024-08-16", "2024-08-16"],
                       "source": ["late_notice", "extended", "extended"]})
    notes = pd.DataFrame({"code": ["A", "A", "A", "B"], "kind": ["late_notice", "extend_notice", "extend_notice",
                                                                  "extend_notice"],
                          "posted": [d("2023-05-30"), d("2023-09-28"), d("2024-10-01"), d("2022-01-01")],
                          "file_ref_id": ["11", "12", "13", "14"]})
    out = L.with_notices(ev, notes)
    assert list(out["notice_id"]) == ["11", "12", ""]            # 13 is 46 days after the maturity, 14 too long before
    assert list(out["notice_date"]) == ["2023-05-30", "2023-09-28", ""]
    # a notice posted a few days after the maturity it replaced (TNK.H.20.26.001: 12/10 -> notice 2026-10-19)
    late_notice = notes.assign(posted=[d("2023-05-30"), d("2020-01-01"), d("2024-08-23"), d("2022-01-01")])
    assert list(L.with_notices(ev, late_notice)["notice_id"]) == ["11", "13", ""]


def test_small_or_earlier_maturity_change_is_not_an_extension():
    """Decided 2026-12-21: a maturity replaced by one at most 31 days later (a corrected date) or by an earlier one
    (the bond ended sooner) is not an extension."""
    led = pd.DataFrame({"bond_code": ["V", "V", "H", "H", "X", "X"], "event_type": "principal",
                        "in_force": ["False", "True"] * 3,
                        "scheduled_date": ["2026-08-16", "2026-08-19", "2026-12-30", "2026-03-26", "2026-10-12", "2027-04-12"]})
    for c in ("first_extend_notice", "first_late_notice", "first_late_update", "first_pay_change"):
        led[c] = ""
    assert L.credit_event_dates(led)["code"].tolist() == ["X"]


def test_extension_dated_at_earlier_notice():
    """an extension seen from a replaced maturity is dated at its notice when that is
    earlier; the replaced maturity stays in replaced_maturity; a maturity still ahead takes the notice posted."""
    led = pd.DataFrame({"bond_code": ["A", "A", "B", "B"], "event_type": "principal",
                        "in_force": ["False", "True", "False", "True"],
                        "scheduled_date": ["2024-08-16", "2026-08-16", "2028-01-01", "2030-01-01"]})
    for c in ("first_extend_notice", "first_late_notice", "first_late_update", "first_pay_change"):
        led[c] = ""
    d = date.fromisoformat
    notes = pd.DataFrame({"code": ["A", "B"], "kind": "extend_notice", "posted": [d("2024-05-20"), d("2025-03-01")],
                          "file_ref_id": ["7", "8"]})
    e = L.credit_event_dates(led, notes, "2026-12-07").set_index("code")
    assert e.loc["A", "date"] == "2024-05-20" and e.loc["A", "replaced_maturity"] == "2024-08-16"
    assert e.loc["B", "date"] == "2025-03-01" and e.loc["B", "notice_id"] == "8"
    assert list(e["date_basis"]) == ["notice", "notice"]
    e2 = L.credit_event_dates(led, notes.iloc[:0], "2026-12-07").set_index("code")   # no notice: old maturity, not before
    assert list(e2["date_basis"]) == ["old_maturity", "old_maturity"] and e2.loc["B", "date"] == "2028-01-01"
    assert L.credit_event_dates(led).set_index("code").loc["A", "date"] == "2024-08-16"   # without notices: as before


def test_term_extension_notices_as_source():
    """an extension_other notice about the bond's term is the source of a replaced maturity
    only when no extension_maturity notice is there; coupon-date extensions are not; a notice is used once."""
    news = pd.DataFrame({"detail": "extension_other", "bond_codes": ["A", "A", "B"], "repost_same_day": "False",
                         "file_ref_id": ["1", "2", "3"], "posted_at": ["2024-03-06", "2024-04-01", "2024-01-10"],
                         "title_clean": ["Nghị quyết thông qua gia hạn thời hạn trái phiếu",
                                         "gia hạn thời gian thanh toán lãi trái phiếu", "Gia hạn kỳ hạn Trái phiếu"]})
    te = L.term_extension_notices(news)
    assert list(te["file_ref_id"]) == ["1", "3"] and set(te["kind"]) == {"extend_other"}
    ev = pd.DataFrame({"code": ["A", "A", "B"], "kind": "ext", "date": ["2024-05-31", "2024-09-30", "2024-03-01"],
                       "source": "extended"})
    out = L.with_notices(ev, te)
    assert list(out["notice_id"]) == ["1", "", "3"]           # notice 1 is not used again for the second extension


def test_staging_required_columns():
    from src import paths
    from src.transform import hnx_corrections as F
    assert set(F.REQUIRED_COLUMNS) == set(paths.HNX_CLEAN)          # one entry per staging table checked
    full = {t: pd.DataFrame(columns=list(cols) + ["note"]) for t, cols in F.REQUIRED_COLUMNS.items()}
    assert F.missing_columns(full) == []
    renamed = dict(full, release=full["release"].rename(columns={"posted_date": "Ngày công bố", "status": "TT"}),
                   warrant=full["warrant"].drop(columns=["exercise_date"]))
    assert F.missing_columns(renamed) == ["release: posted_date (HNX: Ngày đăng tin), status (HNX: Tình trạng)",
                                         "warrant: exercise_date (HNX: Ngày thực hiện quyền)"]
    assert F.missing_columns({"swap": pd.DataFrame(columns=["x"])}) == []      # a table no code reads: no rule



def test_late_spells():
    """Principal late at maturity: until a payment notice, else open; coupon late: until the next payment with no
    late notice or a payment notice (decided 2026-12-21: CTCP Thái Sơn - Long An)."""
    d = pd.Timestamp
    led = pd.DataFrame({"bond_code": ["A"] * 4 + ["B"] * 2,
                        "event_type": ["coupon", "coupon", "coupon", "principal", "coupon", "principal"],
                        "scheduled_date": ["2023-05-26", "2023-11-26", "2024-05-26", "2024-05-26",
                                           "2023-06-01", "2023-12-01"],
                        "in_force": "True", "n_late_notice": ["1", "1", "0", "0", "0", "1"]})
    notes = pd.DataFrame({"code": ["A", "A", "B", "B"], "kind": ["late_notice", "late_notice", "late_notice", "completion"],
                          "posted": [d("2023-05-30"), d("2023-11-28"), d("2023-11-30"), d("2024-03-01")],
                          "title_clean": ["chậm trả lãi", "chậm trả lãi", "chậm thanh toán gốc, lãi", "hoàn thành"]})
    s = L.late_spells(led, notes)
    assert list(map(tuple, s.values)) == [("A", "coupon", d("2023-05-30"), d("2024-05-26")),   # 26/11 also late
                                          ("A", "coupon", d("2023-11-28"), d("2024-05-26")),
                                          ("B", "principal", d("2023-11-30"), d("2024-03-01"))]
    s2 = L.late_spells(led, notes[notes["kind"].ne("completion")])
    assert pd.isna(s2.iloc[-1]["end"])                           # no payment notice: still late


def _late(rows):
    return pd.DataFrame([{"code": c, "kind": k, "posted": pd.Timestamp(p), "title_clean": t} for c, k, p, t in rows])


def test_principal_late_until_paid_in_full():
    """Decided 2026-12-22: only a notice of full payment ends a late principal; other payments and a new date do not."""
    led = pd.DataFrame({"bond_code": ["A"], "event_type": "principal", "scheduled_date": "2024-06-11",
                        "in_force": "True", "n_late_notice": "1"})
    base = [("A", "late_notice", "2024-06-12", "chậm thanh toán gốc, lãi trái phiếu"),
            ("A", "pay_change", "2025-03-10", "thanh toán gốc trái phiếu bằng tài sản khác"),
            ("A", "late_update", "2025-04-01", "thanh toán bổ sung gốc, lãi sau khi chậm thanh toán"),
            ("A", "completion", "2025-05-01", "hoàn thành thanh toán lãi trái phiếu"),
            ("A", "extend_notice", "2025-06-01", "điều chỉnh thời gian thanh toán gốc, lãi")]
    s = L.late_spells(led, _late(base))
    assert list(s["kind"]) == ["principal"] and pd.isna(s["end"].iloc[0])
    s = L.late_spells(led, _late(base + [("A", "completion", "2026-01-05", "hoàn thành thanh toán gốc, lãi")]))
    assert s["end"].iloc[0] == pd.Timestamp("2026-01-05")


def test_late_after_maturity_without_the_word_principal():
    led = pd.DataFrame({"bond_code": ["A"], "event_type": "principal", "scheduled_date": "2025-08-13",
                        "in_force": "True", "n_late_notice": "1"})
    kind = lambda p, t: L.late_spells(led, _late([("A", "late_notice", p, t)]))["kind"].iloc[0]
    assert kind("2025-08-22", "chưa thanh toán nghĩa vụ trái phiếu tại ngày đến hạn") == "principal"
    assert kind("2025-08-22", "chậm thanh toán lãi trái phiếu") == "coupon"
    assert kind("2025-08-10", "chưa thanh toán nghĩa vụ trái phiếu") == "coupon"      # before the maturity


def test_unattached_late_and_payment_method_notices():
    """Decided 2026-12-22: a notice no payment can take is an event at its date; not after a full buyback, not for a
    code HNX does not list, not when the bond has an event of that kind."""
    d = date.fromisoformat
    notes = pd.DataFrame({"code": ["A", "A", "B", "C", "X", "A"], "file_ref_id": list("123456"),
                          "posted": [d("2023-08-01"), d("2025-08-06"), d("2024-01-01"), d("2024-01-01"), d("2024-01-01"),
                                     d("2025-01-01")],
                          "kind": ["late_notice"] * 5 + ["pay_change"], "unmapped": "no_payment_in_window"})
    led = pd.DataFrame({"code": ["B"], "n_late_notice": [0], "n_late_update": [1], "n_pay_change": [0]})
    r = L.unattached_events(notes, led, {"C": "2023-12-01"}, {c: c + "_BOND" for c in "ABC"})
    assert r[["bond_code", "event_type"]].values.tolist() == [["A_BOND", "late_notice"], ["A_BOND", "pay_change"]]
    assert r["scheduled_date"].tolist() == [d("2023-08-01"), d("2025-01-01")] and r["n_late_notice"].iloc[0] == 2
