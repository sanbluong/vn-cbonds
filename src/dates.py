"""Date parsing helpers (pure)."""
import functools

import pandas as pd

DMY = "%d-%m-%Y"          # dates in the staging tables (as the scrapers write them)


@functools.lru_cache(maxsize=None)
def _to_date(s, fmt):
    t = pd.to_datetime(s, format=fmt, errors="coerce")
    return None if pd.isna(t) else t.date()


def to_date(s, fmt=DMY):
    """Text -> datetime.date, or None when it does not parse. Remembered per text: the payment calendar
    parses the same few thousand dates ~27,000 times, and one pandas parse costs ~0.3 ms."""
    try:
        return _to_date(s, fmt)
    except TypeError:                  # unhashable input: parse it without the cache
        return _to_date.__wrapped__(s, fmt)


@functools.lru_cache(maxsize=None)
def iso_from_dmy(s):
    """'07-12-2026' -> '2026-12-07'; blank stays blank (an unparseable date raises)."""
    s = str(s).strip()
    return pd.to_datetime(s, format=DMY).strftime("%Y-%m-%d") if s else ""
