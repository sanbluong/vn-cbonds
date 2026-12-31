"""Notional over time: what is left of a bond after each reported repurchase."""
import pandas as pd


def notional_steps(issued_value, reps):
    """[(date, notional_after)] starting with (None, issued_value)."""
    steps = [(None, issued_value)]
    if reps is None:
        return steps
    for day, bought, rem in zip(reps["date"], reps["bought"], reps["remaining"]):
        if pd.isna(rem):
            prev = steps[-1][1]
            rem = None if prev is None or pd.isna(bought) else prev - bought
        steps.append((day, rem))
    return steps


def notional_at(steps, t):
    """Notional in force on day t (repurchase on day x reduces notional from x onward)."""
    v = steps[0][1]
    for dt, val in steps[1:]:
        if dt <= t:
            v = val
    return v
