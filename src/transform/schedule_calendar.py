"""Coupon calendar: periods, coupon dates, Vietnamese business days."""
import re

from dateutil.relativedelta import relativedelta

from src.dates import to_date as d  # noqa: F401  (the schedule's date parser)

try:
    import holidays
    VN_HOL = holidays.country_holidays("VN", years=range(2009, 2061))
except ImportError:                      # degrade gracefully: weekends only, flagged in output
    VN_HOL = None


def next_business_day(x):
    while x.weekday() >= 5 or (VN_HOL is not None and x in VN_HOL):
        x = x.fromordinal(x.toordinal() + 1)
    return x


def parse_period(txt):
    """'6 Tháng' -> ('M', 6); '1 Năm' -> ('M', 12); '365 Ngày' -> ('M', 12); '90 Ngày' -> ('M', 3).
    Other day counts -> ('D', n)."""
    if not isinstance(txt, str):
        return None
    m = re.match(r"\s*(\d+)\s*(Tháng|Năm|Ngày|Tuần)", txt, re.I)
    if not m:
        return None
    n, u = int(m.group(1)), m.group(2).lower()
    if u.startswith("th"):
        return ("M", n)
    if u.startswith("n") and "m" in u:          # Năm
        return ("M", 12 * n)
    if u.startswith("tu"):
        return ("D", 7 * n)
    for months, days in ((1, (30, 31)), (3, (90, 91, 92)), (6, (180, 181, 182, 183, 184)),
                         (12, (360, 365, 366)), (24, (730, 731)), (36, (1095, 1096)),
                         (60, (1825, 1826, 1827))):
        if n in days:
            return ("M", months)
    return ("D", n)


def month_no(t):
    return t.year * 12 + t.month - 1


def add(anchor, unit, k):
    if unit == "M":
        return anchor + relativedelta(months=k)   # always from the anchor: no month-end drift
    return anchor.fromordinal(anchor.toordinal() + k)


def period_dates(issue, maturity, per, anchor=None):
    """Coupon boundaries issue = t0 < t1 < ... < tn = maturity.
    The coupon cycle runs through `anchor` (default: maturity). For an extended bond it is the ORIGINAL
    maturity, so the calendar the bond started with is kept and the extension only adds dates on the same
    cycle (last period may be a stub)."""
    unit, n = per
    a = anchor or maturity
    span = abs((maturity - issue).days) + abs((a - issue).days) + 400
    kmax = span // (28 * n if unit == "M" else n) + 2
    # only the k whose date can fall between issue and maturity (a month step keeps the month exactly)
    if unit == "M":
        lo, hi = month_no(issue) - month_no(a), month_no(maturity) - month_no(a)
    else:
        lo, hi = (issue - a).days, (maturity - a).days
    pts = {add(a, unit, n * k) for k in range(max(-kmax, -(-lo // n)), min(kmax, hi // n) + 1)}
    return [issue] + sorted(t for t in pts if issue < t < maturity) + [maturity]
