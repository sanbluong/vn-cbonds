"""Pure pieces of the payment schedule."""
from datetime import date

import pandas as pd

from src.transform import schedule_calendar as K
from src.transform import schedule_notional as N
from src.transform import schedule_terms as T


def test_parse_period():
    assert K.parse_period("6 Tháng") == ("M", 6)
    assert K.parse_period("1 Năm") == ("M", 12)
    assert K.parse_period("90 Ngày") == ("M", 3)
    assert K.parse_period("45 Ngày") == ("D", 45)
    assert K.parse_period("2 Tuần") == ("D", 14)
    assert K.parse_period(None) is None


def test_period_dates():
    iss, mat = date(2021, 3, 15), date(2023, 1, 10)
    back = K.period_dates(iss, mat, ("M", 6))
    assert back == [iss, date(2021, 7, 10), date(2022, 1, 10), date(2022, 7, 10), mat]   # short first stub
    # extended bond keeps the original cycle (anchor = original maturity)
    ext = K.period_dates(date(2021, 1, 10), date(2022, 4, 20), ("M", 6), date(2022, 1, 10))
    assert ext == [date(2021, 1, 10), date(2021, 7, 10), date(2022, 1, 10), date(2022, 4, 20)]


def test_next_business_day():
    assert K.next_business_day(date(2026, 12, 12)) == date(2026, 12, 14)      # Saturday -> Monday
    assert K.next_business_day(date(2026, 12, 14)) == date(2026, 12, 14)
    if K.VN_HOL is not None:
        assert K.next_business_day(date(2026, 9, 2)) > date(2026, 9, 2)        # National Day
    assert K.add(date(2024, 1, 31), "M", 1) == date(2024, 2, 29)


def test_notional():
    reps = pd.DataFrame({"date": [date(2024, 4, 1)], "remaining": [600.0], "bought": [400.0]})
    steps = N.notional_steps(1000.0, reps)
    assert steps == [(None, 1000.0), (date(2024, 4, 1), 600.0)]
    assert N.notional_at(steps, date(2024, 3, 31)) == 1000.0 and N.notional_at(steps, date(2024, 4, 1)) == 600.0


def test_terms_inputs():
    assert T.code_maturity_year("H79CH2123002", date(2021, 5, 1)) == 2023
    assert T.code_maturity_year("H79CH2123002", date(2020, 5, 1)) is None
    b = pd.DataFrame({"bond_code": ["A1"], "maturity_date": ["01-06-2026"], "tenor": ["5 Năm"]})
    rel = pd.DataFrame({"bond_code": ["A1"], "maturity_date": ["01-06-2024"], "tenor": ["3 Năm"],
                        "posted_date": ["02-06-2021"]})
    h = T.terms_history(b, date(2026, 12, 7), [("release", rel)])["A1"]
    assert [(v["maturity"], v["change"]) for v in h] == [(date(2024, 6, 1), "original_observed"),
                                                        (date(2026, 6, 1), "extension")]
    # a date only one buyback table showed, while bond_list still shows the earlier one: a typo
    rep = pd.DataFrame({"bond_code": ["A1"], "maturity_date": ["01-06-2025"], "tenor": ["4 Năm"],
                        "posted_date": ["02-06-2022"]})
    h = T.terms_history(b.assign(**{"maturity_date": ["01-06-2024"]}), date(2026, 12, 7),
                        [("release", rel), ("repurchase", rep)])["A1"]
    assert [(v["maturity"], v["change"]) for v in h] == [(date(2024, 6, 1), "original_observed"),
                                                        (date(2025, 6, 1), "possible_typo")]


def test_calendar_shortcuts_match_the_full_search():
    """period_dates (narrowed k range) gives what the full search over k gives."""
    import itertools

    def full(issue, mat, unit, n, a):
        span = abs((mat - issue).days) + abs((a - issue).days) + 400
        kmax = span // (28 * n if unit == "M" else n) + 2
        pts = {t for t in (K.add(a, unit, n * k) for k in range(-kmax, kmax + 1)) if issue < t < mat}
        return [issue] + sorted(pts) + [mat]
    days = [date(2020, 1, 31), date(2020, 2, 29), date(2021, 3, 15), date(2022, 8, 31), date(2023, 12, 30)]
    for issue, mat, a in itertools.product(days, days, days):
        for unit, n in (("M", 1), ("M", 3), ("M", 6), ("M", 12), ("D", 7), ("D", 91)):
            if issue < mat:
                assert K.period_dates(issue, mat, (unit, n), a) == full(issue, mat, unit, n, a)
