"""Hand-filled outcome of late principals (src/transform/late_status.py) and the value still owed (dashboard_data.last_owed)."""
import pandas as pd
import pytest

from src.report import dashboard_data
from src.transform import late_status as S

ASOF = "2026-12-07"
D = pd.Timestamp


def master(*codes):
    return pd.DataFrame({"bond_code": codes, "issuer": [f"CTCP {c}" for c in codes], "maturity_date": "2023-11-19",
                         "issue_date": "2021-11-19", "outstanding_value": "100",
                         "new_maturity_date": "", "status": "Hết lưu hành"})      # the status of HNX is not the hand cell


def news(*rows):
    return pd.DataFrame([dict(zip(("file_ref_id", "posted_at", "company_name", "bond_codes", "title_clean", "label",
                                   "detail"), r)) for r in rows]).assign(repost_same_day="False")


def report(name, end):
    return ("9", end, name, "", f"Báo cáo tình hình thanh toán gốc lãi (Kỳ báo cáo từ 01/01/2025 đến {end[8:10]}/{end[5:7]}/{end[:4]})",
            "payment_periodic", "payment_a_periodic")


def spells(*codes):
    return pd.DataFrame({"code": codes, "kind": "principal", "start": D("2024-05-23"), "end": pd.NaT})


def test_due_periods():
    assert S.due_periods(ASOF) == [D("2025-12-31"), D("2026-06-30")]
    assert S.due_periods("2026-10-01") == [D("2025-06-30"), D("2025-12-31")]      # the June report is not due yet


def buybacks(*rows):
    return pd.DataFrame(rows, columns=["bond_code", "posted_date", "status"])


def ask(t, late, n, asof="2026-12-27", codes="ABC"):
    return S.ask(t, late.assign(source=""), n, master(*codes), buybacks(), asof)


def one(status="", codes="A", **kw):
    """The table after the only row was filled in."""
    return pd.DataFrame([{**dict.fromkeys(S.COLUMNS, ""), "bond_code": codes, "status": status, **kw}])


FORM, DONE = "Báo cáo tình hình thanh toán gốc lãi khác (Mẫu 3.2 C,D)", "Báo cáo tại ngày trái phiếu không còn dư nợ"
FILED = [report(f"CTCP {x}", "2026-06-30") for x in "ABC"]


def test_only_silent_bonds_of_issuers_that_stopped_filing_are_reminded():
    n = news(("1.0", "2024-05-23 08:38", "Công ty cổ phần A", "A", "Chậm thanh toán gốc", "payment_late", "payment_c_late"),
             ("2.0", "2024-05-23 08:38", "CTCP B", "B", "Chậm thanh toán gốc", "payment_late", "payment_c_late"),
             ("3.0", "2026-08-01 08:00", "CTCP C", "C", "Tình hình thanh toán gốc", "payment_late", "payment_status_other"),
             ("4.0", "2026-08-01 08:00", "CTCP A", "A", "Xử phạt vi phạm hành chính", "regulatory_action", "penalty"),
             report("CTCP A", "2023-12-31"), report("Công ty CP B", "2026-06-30"))
    t, again = ask(None, spells("A", "B", "C"), n, ASOF)      # B's issuer still files, C: recent notice
    assert t["bond_code"].tolist() == ["A"] and t.at[0, "question"] == S.SILENT and t.at[0, "news"].startswith("2024-05-23 08:38 | ")
    assert S.to_do(t) == [] and len(S.waiting(t)) == 1        # a reminder only
    done = t.assign(status="late", date="2026-06-01", note="read")
    same, again = ask(done, spells("A", "B", "C"), n, ASOF)
    assert same.equals(done) and again == []                  # an answered row is not touched
    assert ask(done.assign(date="2025-06-01"), spells("A", "B", "C"), n, ASOF)[1] == ["A"]        # an old look


def test_news_that_change_nothing_ask_nothing():
    n = news(("1.0", "2026-12-17 09:00", "CTCP A", "A", "Chậm thanh toán gốc", "payment_late", "payment_c_late"),     # already late
             ("2.0", "2026-12-17 09:00", "CTCP A", "", FORM, "payment_late_update", "payment_cd_template"),
             ("3.0", "2026-12-17 09:00", "CTCP B", "", DONE, "payment_completion", "x"),                               # not late
             ("4.0", "2026-12-07 09:00", "CTCP C", "C", "Chậm thanh toán lãi", "payment_late", "payment_c_late"),      # old news
             *FILED)
    assert ask(None, spells("A"), n)[0].empty


def test_one_row_per_bond_with_every_news_to_read():
    n = news(("1.0", "2026-12-15 09:00", "Công ty cổ phần A", "", FORM, "payment_late", "payment_cd_template"),
             ("2.0", "2026-12-17 09:00", "CTCP A", "A", "Cập nhật chậm thanh toán A", "payment_late_update", "payment_d_update"),
             ("3.0", "2026-12-18 09:00", "CTCP B", "", DONE, "payment_completion", "x"), *FILED)
    t, _ = ask(None, spells("B"), n)
    assert dict(zip(t["bond_code"], t["question"])) == {"A": S.LATE, "B": S.PAID}
    a = t.set_index("bond_code").loc["A"]
    assert S.news_items(a["news"]) == ["2026-12-15 09:00", "2026-12-17 09:00"]
    assert ask(t, spells("B"), n)[0].equals(t)                # a second run changes nothing
    for answer in ("late", "same"):
        done = t.assign(status=answer)
        assert ask(done, spells("B"), n)[0].equals(done)      # read: not asked again
    owes_nothing = master(*"ABC").assign(outstanding_value="0")
    assert S.ask(None, spells("B").assign(source=""), news(("1.0", "2026-12-15 09:00", "CTCP A", "", FORM, "payment_late", "x"),
                                                       ("3.0", "2026-12-18 09:00", "CTCP B", "", DONE, "payment_completion", "x")), owes_nothing, buybacks(), "2026-12-27")[0]["bond_code"].tolist() == ["B"]


def test_later_news_ask_again_and_the_answer_counts_meanwhile():
    first = ("1.0", "2026-12-15 09:00", "CTCP A", "", DONE, "payment_completion", "x")
    second = ("2.0", "2027-01-20 09:00", "CTCP A", "", DONE, "payment_completion", "x")
    t, _ = ask(None, spells("A"), news(first, *FILED))
    done = t.assign(status="late", date="28-12-23", remaining_bn="9.00E+11")
    again, _ = ask(done, spells("A"), news(first, second, *FILED), "2027-01-31")
    r = again.iloc[0]
    assert len(again) == 1 and r["status"] == "late?" and r["date"] == "28-12-23" and r["news"].startswith("2027-01-20")
    assert len(S.waiting(again)) == 1 and ask(again, spells("A"), news(first, second, *FILED), "2027-01-31")[0].equals(again)
    assert S.read(again, "2027-01-31")[0]["A"]["bn"] == 900   # the old answer holds until the new question is answered
    assert not len(S.waiting(again.assign(status="late")))    # the mark is taken away: answered
    assert S.read(again.assign(status="same"), "2027-01-31")[1]         # what stays the same? late or paid is wanted
    assert S.read(again.assign(status="paid", date="2027-01-15"), "2027-01-31")[0]["A"]["status"] == "paid"
    back, _ = ask(again, spells("A"), news(first, *FILED), "2027-01-31")      # the news is gone: the answer comes back
    assert back.loc[0, ["status", "date", "remaining_bn"]].tolist() == ["late", "28-12-23", "9.00E+11"]


def test_an_answer_same_is_asked_again_and_keeps_its_notices():
    first = ("1.0", "2026-12-15 09:00", "CTCP A", "A", "Chậm thanh toán lãi A", "payment_late", "payment_c_late")
    second = ("2.0", "2027-01-20 09:00", "CTCP A", "A", "Chậm thanh toán lãi A", "payment_late", "payment_c_late")
    none = spells("B")
    done = ask(None, none, news(first, *FILED))[0].assign(status="same")
    again, _ = ask(done, none, news(first, second, *FILED), "2027-01-31")
    assert again["status"].tolist() == ["same?"] and S.news_items(again.at[0, "news"]) == ["2026-12-15 09:00", "2027-01-20 09:00"]
    assert ask(again, none, news(first, second, *FILED), "2027-01-31")[0].equals(again)
    assert S.read(again.assign(status="same"), "2027-01-31")[0]["A"]["not_late"] == ["2026-12-15", "2027-01-20"]


def test_a_late_answer_without_a_date_keeps_its_day_when_asked_again():
    first = ("1.0", "2026-12-15 09:00", "CTCP A", "", FORM, "payment_late", "payment_cd_template")
    second = ("2.0", "2027-01-20 09:00", "CTCP A", "", DONE, "payment_completion", "x")
    done = ask(None, spells("B"), news(first, *FILED))[0].assign(status="late")
    r = ask(done, spells("A"), news(first, second, *FILED), "2027-01-31")[0].iloc[0]
    assert (r["status"], r["date"], r["question"]) == ("late?", "2026-12-15", S.PAID)


def test_a_form_without_a_code_is_about_the_bond_named_minutes_apart():
    """Big Gain 2026-12-17: the form at 14:19, the irregular notice on BGICH2124002 at 14:26."""
    m = master(*"AB").assign(issuer="CTCP X")
    form = ("1.0", "2026-12-17 14:19", "CTCP X", "", FORM, "payment_late_update", "payment_cd_template")
    named = lambda at: ("2.0", at, "CTCP X", "A", "Thanh toán gốc lãi trái phiếu", "payment_nonstandard", "x")
    asked = lambda *rows: S.ask(None, spells("C").assign(source="", kind="coupon"), news(*rows), m, buybacks(), "2026-12-27")[0]["bond_code"].tolist()
    assert asked(form) == ["A", "B"]                               # nothing tells which bond: both are asked about
    assert asked(form, named("2026-12-17 14:26")) == ["A"]
    assert asked(form, named("2026-12-17 16:00")) == ["A", "B"]
    done = ("3.0", "2026-12-17 14:20", "CTCP X", "", DONE, "payment_completion", "x")      # the ledger cannot see it: asked
    t = S.ask(None, spells("A", "B").assign(source=""), news(named("2026-12-17 14:26"), done), m, buybacks(), "2026-12-27")[0]
    assert t.loc[t["question"].eq(S.PAID), "bond_code"].tolist() == ["A"]


def coupons(*days, maturity="2028-06-24"):
    return pd.DataFrame([{"bond_code": "A", "event_type": e, "in_force": "True", "scheduled_date": d, "n_late_notice": "0"}
                         for e, d in [("coupon", x) for x in days] + [("principal", maturity)]])


def run_periods(t, led, notes=None, asof="2026-12-27"):
    from src.transform.payment_ledger import late_spells
    notes = pd.DataFrame(columns=["code", "posted", "kind", "title_clean"]) if notes is None else notes
    hand, errors = S.read(t, asof, IDS)
    assert not errors
    base = late_spells(led, notes)
    for c in ("start", "end"):
        base[c] = pd.to_datetime(base[c])
    return S.periods(base, hand, {"A": led["scheduled_date"].iloc[-1]}, lambda n: late_spells(led, n), notes)


EVENTS = pd.DataFrame({"code": ["Z"], "kind": ["late"], "date": ["2024-01-01"], "source": ["late_notice"], "notice_id": ["9"],
                       "notice_date": ["2024-01-01"], "replaced_maturity": [""], "date_basis": ["notice"]})
READ = {"question": S.LATE, "news": f"2026-12-25 14:58 | {FORM}"}
IDS = {("A", "2026-12-25 14:58"): "35845"}


def test_a_late_payment_read_in_a_notice_without_a_code_reaches_the_page():
    led = coupons("2026-12-24", "2027-03-24")
    p = run_periods(one("late", **READ), led)
    assert p[["code", "kind", "start", "end", "source", "notice_id"]].values.tolist() == [
        ["A", "coupon", "2026-12-25", "2027-03-24", "found", "35845"]]
    ev = S.with_answers(EVENTS, p)
    assert ev[["code", "date", "notice_id"]].values.tolist() == [["A", "2026-12-25", "35845"], ["Z", "2024-01-01", "9"]]
    assert run_periods(one("late", date="2026-12-24", **READ), led)["start"].tolist() == ["2026-12-24"]
    assert run_periods(one("same", **READ), led)["kind"].tolist() == [S.NOT_LATE]          # nothing late on the page
    due = coupons("2026-06-20", maturity="2026-12-20")
    owed = run_periods(one("late", remaining_bn="450", **READ), due).iloc[0]
    assert (owed["kind"], owed["end"], owed["remaining_value"]) == ("principal", "", "450000000000")


def test_late_since_an_earlier_payment_date_is_still_late_on_the_day_of_the_news():
    """No Va Thảo Điền: a coupon late since March, a payment date in September with no late notice, a news in December."""
    led = coupons("2026-03-05", "2026-09-05", "2027-03-05")
    notes = pd.DataFrame({"code": ["A"], "posted": ["2026-03-09"], "kind": "late_notice", "title_clean": "chậm thanh toán lãi A"})
    for day in ("2026-03-05", "2026-09-05"):
        p = run_periods(one("late", date=day, **READ), led, notes)
        assert p.loc[p["source"].eq("found"), ["start", "end"]].values.tolist() == [[day, "2027-03-05"]], day


def test_same_takes_a_wrong_late_notice_off_the_page():
    notes = pd.DataFrame({"code": ["A"], "posted": ["2026-12-25"], "kind": "late_notice", "title_clean": "chậm thanh toán lãi A"})
    led = coupons("2026-12-24", "2027-03-24")
    assert run_periods(one(), led, notes)["kind"].tolist() == ["coupon"]
    p = run_periods(one("same", **READ), led, notes)
    assert p["kind"].tolist() == [S.NOT_LATE]
    ev = pd.concat([EVENTS, EVENTS.assign(code="A", date="2026-12-25")], ignore_index=True)
    assert S.with_answers(ev, p)["code"].tolist() == ["Z"]
    assert run_periods(one("paid", date="2026-12-24", **READ), led, notes).empty           # paid before the notice


def table(**kw):
    return pd.DataFrame([{**dict.fromkeys(S.COLUMNS, ""), "bond_code": "A", **kw}])


def test_hand_cells():
    assert S.read(table(status="paid", date="11-12-23"), ASOF)[0]["A"]["date"] == D("2023-12-11")     # as Excel saves it
    assert S.read(table(status="paid", date="11/12/2023"), ASOF)[0]["A"]["date"] == D("2023-12-11")
    assert {k: v for k, v in S.read(table(status=" Late ", remaining_bn="490,5"), ASOF)[0]["A"].items() if k in ("status", "date", "bn")} \
        == {"status": "late", "date": None, "bn": 490.5}
    assert S.read(table(note="đang tìm"), ASOF) == ({}, [])         # nothing concluded yet
    for bad in (dict(status="paid"), dict(status="trả rồi"), dict(status="paid", date="12/2023"),
                dict(status="paid", date="2027-01-01"), dict(status="late", remaining_bn="1.900"), dict(date="2023-12-11")):
        good, errors = S.read(table(**bad), ASOF)
        assert not good and len(errors) == 1, bad


def test_hand_conclusion_wins():
    hand = lambda **kw: S.read(table(**kw), ASOF)[0]
    final = {"A": "2023-11-19"}
    s = S.apply(spells("A", "B"), hand(status="paid", date="2023-12-11"), final)
    assert s["start"].tolist() == [D("2023-11-19"), D("2024-05-23")] and s["end"].iloc[0] == D("2023-12-11")
    assert pd.isna(s["end"].iloc[1])                               # another bond is unchanged
    s = S.apply(spells("A"), hand(status="paid", date="2025-01-10"), final)
    assert (s["start"].iloc[0], s["end"].iloc[0]) == (D("2024-05-23"), D("2025-01-10"))
    assert not len(S.apply(spells("A"), hand(status="paid", date="2023-11-19"), final))        # paid on time: never late
    ended = spells("A").assign(end=D("2025-02-01"))
    assert pd.isna(S.apply(ended, hand(status="late", date="2025-06-01"), final)["end"].iloc[0])
    assert S.apply(ended, hand(status="late", date="2024-12-01"), final)["end"].iloc[0] == D("2025-02-01")


def test_periods_table():
    hand = S.read(table(status="late", remaining_bn="490"), ASOF)[0]
    p = S.periods(spells("A", "B"), hand, {})
    assert p.values.tolist() == [["A", "principal", "2024-05-23", "", "490000000000", "hand", "", ""],
                                 ["B", "principal", "2024-05-23", "", "", "notice", "", ""]]


def test_last_owed_less_later_buybacks():
    bm = pd.DataFrame({"code": ["V", "V", "W"], "month": ["2023-07", "2023-08", "2023-07"],
                       "closing_value": [264, 0, 10], "bought_value": [0, 64, 5]})
    assert dashboard_data.last_owed(bm) == {"V": (["2023-07"], [200]), "W": (["2023-07"], [10])}
    assert dashboard_data.last_owed(bm.iloc[:0]) == {}


def test_amount_in_bn_or_vnd():
    for v, want in {"490": 490, "490,5": 490.5, "0": 0, "0.00E+00": 0, "9.97E+11": 997, "15500000000": 15.5,
                    "490.000.000.000": 490, "1.900": None, "https://x": None}.items():
        assert S.read_bn(v) == want, v
    paid = lambda bn: S.read(table(status="paid", date="2024-09-30", remaining_bn=bn), ASOF)[0]["A"]["bn"]
    assert paid("0") is None and paid("0.00E+00") is None         # the debt before the payment keeps its HNX value


@pytest.mark.parametrize("cells, stops", [({"status": "paidd"}, True), ({"date": ""}, True), ({}, False)])
def test_a_wrong_hand_row_stops_the_step(tmp_path, monkeypatch, cells, stops):
    """The bond was marked as paid: with its row left out it would show as late again. late_periods.csv stays as it was."""
    from src import paths as P
    from src.io import manifest, tables
    from src.steps import track_late_payments
    from src.transform import payment_ledger
    row = {"bond_code": "AAA", "issuer": "X", "maturity_date": "2024-01-01", "question": "", "news": "", "status": "paid",
           "date": "2024-06-01", "remaining_bn": "", "note": "", **cells}
    hand, periods = str(tmp_path / "late_status.csv"), str(tmp_path / "late_periods.csv")
    pd.DataFrame([row]).to_csv(hand, index=False, encoding="utf-8-sig")
    with open(periods, "w") as f:
        f.write("old")
    empty = str(tmp_path / "other.csv")
    pd.DataFrame({"bond_code": ["AAA"], "event_type": "principal", "in_force": "True", "scheduled_date": "2024-01-01",
                  "outstanding_value": "0"}) \
        .to_csv(empty, index=False, encoding="utf-8-sig")
    for name, path in (("LATE_STATUS", hand), ("LATE_PERIODS", periods), ("LEDGER", empty), ("NEWS_CLASSIFIED", empty), ("REPURCHASE_CLEAN", empty),
                       ("BOND_MASTER", empty)):
        monkeypatch.setattr(P, name, path)
    monkeypatch.setattr(manifest, "snapshot_date", lambda script: pd.Timestamp("2026-12-07").date())
    monkeypatch.setattr(payment_ledger, "load_notices", lambda news: None)
    monkeypatch.setattr(S, "notice_ids", lambda news: {})
    monkeypatch.setattr(S, "ask", lambda t, *rest: (t, []))
    monkeypatch.setattr(payment_ledger, "late_spells", lambda led, notes: pd.DataFrame(
        {"code": ["AAA"], "kind": "principal", "start": pd.Timestamp("2024-01-01"), "end": pd.NaT}))
    if stops:
        with pytest.raises(SystemExit, match="ROW NOT USED AAA"):
            track_late_payments.main()
        assert open(periods).read() == "old"
    else:
        track_late_payments.main()
        assert tables.read_csv(periods)["end"].tolist() == ["2024-06-01"]


STATUS = ("1.0", "2026-09-04 09:59", "CTCP A", "A", "Tình hình thanh toán gốc, lãi A", "payment_late", "payment_status_other")


def ask_amount(*rows, t=None, late=None, bought=(), asof="2026-12-27", **change):
    """The questions about bonds that are not due before 2028."""
    m = master(*"AB").assign(maturity_date="2028-01-01", **change)
    late = spells("Z").assign(kind="coupon") if late is None else late
    return S.ask(t, late.assign(source=""), news(*rows), m, buybacks(*bought), asof)[0]


def test_a_payment_hnx_does_not_show_is_a_reminder():
    t = ask_amount(STATUS)
    assert t[["bond_code", "question", "status"]].values.tolist() == [["A", S.AMOUNT, ""]]
    assert S.news_items(t.at[0, "news"]) == ["2026-09-04 09:59"] and S.to_do(t) == [] and len(S.waiting(t)) == 1
    assert ask_amount(STATUS, t=t).equals(t)                   # a second run changes nothing


@pytest.mark.parametrize("bought, asked", [
    ([("A", "03-09-2026", "Hiệu lực")], ["A"]),               # the buyback before the news is another one
    ([("A", "04-09-2026", "Hiệu lực")], []), ([("A", "20-10-2026", "Hiệu lực")], []),
    ([("A", "20-10-2026", "Hết hiệu lực")], ["A"]), ([("B", "20-10-2026", "Hiệu lực")], ["A"])])
def test_a_buyback_hnx_posted_since_answers_the_amount(bought, asked):
    assert ask_amount(STATUS, bought=bought)["bond_code"].tolist() == asked


@pytest.mark.parametrize("change", [{"outstanding_value": "0"}, {"maturity_date": "2026-12-27"},
                                    {"maturity_date": "2025-01-01", "new_maturity_date": "2026-10-01"}])
def test_the_amount_is_asked_only_of_a_bond_that_owes_and_is_not_due(change):
    m = master("A").assign(**{"maturity_date": "2028-01-01", **change})
    assert S.principal_questions(news(STATUS), m, buybacks(), lambda c: "", "2026-12-27") == {}


def test_only_recent_news_that_leave_the_payment_open_ask_the_amount():
    notice = lambda at, detail: ("1.0", at, "CTCP A", "A", "x", "payment_late", detail)
    assert ask_amount(notice("2025-12-26 09:00", "payment_status_other")).empty                  # more than 12 months old
    assert ask_amount(notice("2026-09-04 09:00", "payment_c_late")).empty                        # nothing was paid
    for detail in S.AMOUNT_DETAILS:
        assert ask_amount(notice("2026-09-04 09:00", detail))["question"].tolist() == [S.AMOUNT]


def test_a_form_without_a_code_asks_the_amount_of_every_bond_issued_by_then():
    form = ("1.0", "2026-09-04 09:59", "CTCP X", "", FORM, "payment_late", "payment_cd_template")
    assert ask_amount(form, issuer="CTCP X")["bond_code"].tolist() == ["A", "B"]
    assert ask_amount(form, issuer="CTCP X", issue_date=["2021-01-01", "2026-10-01"])["bond_code"].tolist() == ["A"]


def test_the_amount_is_asked_again_only_after_later_news():
    later = ("2.0", "2026-11-04 09:00", *STATUS[2:])
    done = ask_amount(STATUS).assign(status="same")
    assert ask_amount(STATUS, t=done).equals(done)
    again = ask_amount(STATUS, later, t=done)
    assert again["status"].tolist() == ["same?"] and S.news_items(again.at[0, "news"]) == ["2026-11-04 09:00"]
    assert S.read(done, "2026-12-27")[0]["A"]["not_late"] == []       # the answer is about the amount: no late notice goes


def test_a_question_about_the_state_comes_before_the_amount():
    new = ("2.0", "2026-12-20 09:00", *STATUS[2:])
    t = ask_amount(STATUS, new)
    assert t["question"].tolist() == [S.LATE] and S.news_items(t.at[0, "news"]) == ["2026-12-20 09:00"]
    assert ask_amount(STATUS, new, t=t.assign(status="same"))["status"].tolist() == ["same"]      # one look reads them all


def test_the_amount_keeps_the_notices_an_earlier_answer_took_off():
    first = ("1.0", "2026-12-15 09:00", "CTCP A", "A", "Chậm thanh toán lãi A", "payment_late", "payment_c_late")
    update = ("2.0", "2026-12-24 09:00", "CTCP A", "A", "Cập nhật thanh toán A", "payment_late_update", "payment_d_update")
    done = ask_amount(first).assign(status="same")
    late = spells("A").assign(start=D("2026-12-18"), kind="coupon")   # late since: only the amount is open
    again = ask_amount(first, update, t=done, late=late)
    assert again["question"].tolist() == [S.LATE] and again["status"].tolist() == ["same?"]
    assert S.read(again.assign(status="same"), "2026-12-27")[0]["A"]["not_late"] == ["2026-12-15", "2026-12-24"]


def test_an_amount_on_a_bond_not_yet_due_is_pointed_out():
    m = master("A", "B").assign(outstanding_value=["100", "0"])
    t = pd.concat([one("late", codes=c, remaining_bn="997") for c in "AB"], ignore_index=True)
    assert S.not_due_with_amount(t, m) == ["A"]
