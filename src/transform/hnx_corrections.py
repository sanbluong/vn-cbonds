"""Hand fixes of HNX typos in the staging tables (data/manual/hnx_corrections.csv), found by rules.

The staging tables stay exactly as HNX served them; the step 'clean-hnx' writes a fixed copy of each
(data/interim/<table>_clean.csv) and every later step reads the copy.

One row per (table, row_key, column); column = the column as HNX names it; row_key = the bond code (bond_list)
or "code|posted date|event date" (other tables), with "#2", "#3" ... for repeated keys.
  machine columns:
    hnx_value        the HNX value when the row was added (never changed afterwards)
    rule             why the value looks wrong (RULES; refreshed on every run)
    suggested_value  what the value most likely is, when a rule can tell ('' otherwise)
  person columns (never changed by the machine):
    fixed_value      the right value, written as HNX would write it
    checked          y when a person looked at the row (y with no fixed_value: keep the HNX value)
    note             evidence
A row no rule catches any more is dropped while its person columns are all blank (a row a person touched or
added stays). A fix is applied only while HNX still shows hnx_value; when HNX changed the value the step says
so (state 'hnx_changed') and applies nothing. Values Excel reformats on saving (2.4E+11, 30-12-20) are put back
as HNX writes them (excel_repair); a fixed_value that does not look like the column's values stops the step.
Principal left (decided 2026-12-28): a bond not yet due whose company reports paying principal that HNX records nowhere. One
row per report: table bond_list, row_key the bond code, column 'principal_left dd-mm-yyyy', hnx_value = the quantity HNX
shows as outstanding (outstanding_quantity), fixed_value = the principal left in VND bn. Each report becomes a row of the
fixed repurchase table, where HNX puts the late payments it does record, and the last one the outstanding of the fixed
bond_list, so that every later step sees the same numbers and past months keep theirs. Once HNX has a buyback row of its
own from the first report on, or another outstanding, the rows are not used (hnx_changed). HNX at 0 is the maturity: the
payments before it stay.
(pure: the step reads and writes the files)
"""
import functools
import re
from decimal import Decimal

import pandas as pd

from src.transform.hnx_columns import hnx_names

COLUMNS = ["table", "row_key", "column", "hnx_value", "rule", "suggested_value", "fixed_value", "checked", "note"]
PERSON = ["fixed_value", "checked", "note"]

# English names of src/transform/hnx_columns.py
RATE, ISSUE, MATURITY, TENOR, POSTED = "issue_rate", "issue_date", "maturity_date", "tenor", "posted_date"
EVENTS = ("buyback_date", "conversion_date", "exercise_date")
ISSUED = ("issued_quantity", "issued_value", "face_value")   # cannot be 0 (release "quantity" 0 is an offering that sold nothing)
BOUGHT, OUTSTANDING = "value_bought_back", "value_before_buyback"
REMAINING, REMAINING_QTY = "value_after_buyback", "quantity_after_buyback"
# a column HNX does not have: the date a bond was bought back in full when no repurchase row says so; the
# person writes it (dd-mm-yyyy) and the clean bond_list gets the column (bond_master reads it)
FULL_BUYBACK = "full_buyback_date"
VIRTUAL = {("bond_list", FULL_BUYBACK)}
LEFT = re.compile(r"principal_left (\d{1,2})[-/](\d{1,2})[-/](\d{4})")
QTY_NOW, BOUGHT_QTY, BUYBACK_DAY = "outstanding_quantity", "quantity_bought_back", "buyback_date"
# units of a tenor as HNX writes them: year, month, week. "Ngày" (days) is never flagged
YEARS = {"Năm": 1.0, "Tháng": 1 / 12, "Tuần": 7 / 365.25}

# Columns of each staging table that the rules here or a later step read. Several readers skip a rule, or build
# another row key, when a column is absent (`if col in df`), so a column HNX renames or drops would go unnoticed:
# the step clean-hnx stops instead (missing_columns). Columns no code reads are not listed.
_REP = (POSTED, "bond_code", "face_value", TENOR, ISSUE, MATURITY, "issued_value", OUTSTANDING, BOUGHT, BOUGHT_QTY,
        REMAINING, REMAINING_QTY, BUYBACK_DAY, "status")
_CONV = (POSTED, "bond_code", "face_value", TENOR, ISSUE, "issued_value", "conversion_date", "value_after_conversion", "status")
REQUIRED_COLUMNS = {
    "bond_list": ("bond_code", "issuer", "currency", "face_value", TENOR, ISSUE, MATURITY, "coupon_method", "coupon_period",
                  "issued_quantity", QTY_NOW, RATE, "investor_type", "rating_agency", "rating", "status"),
    "release": (POSTED, "bond_code", TENOR, ISSUE, MATURITY, "quantity", "face_value", "interest_type", "rate_type", RATE,
                "status"),
    "release_intl": (POSTED, "bond_code", TENOR, ISSUE, MATURITY, "face_value"),
    "repurchase": _REP,
    "repurchase_intl": _REP,
    "conversion": _CONV,
    "conversion_intl": _CONV,
    "warrant": (POSTED, "bond_code", "face_value", TENOR, ISSUE, "issued_value", "exercise_date"),
}


def missing_columns(tables):
    """{table: DataFrame} -> ['table: col (its HNX name), ...', ...] for every table that lacks a column of REQUIRED_COLUMNS."""
    out = []
    for name, df in tables.items():
        miss = [c for c in REQUIRED_COLUMNS.get(name, ()) if c not in df.columns]
        if miss:
            out.append(f"{name}: " + ", ".join(f"{c} (HNX: {' / '.join(hnx_names(c))})" for c in miss))
    return out

RULES = {
    "rate_over_25": "issue rate above 25 %/year (likely 100 x the rate: 520 for 5.20)",
    "issued_zero": "issued quantity, value or face value 0",
    "issue_not_before_maturity": "issue date not before the maturity date",
    "tenor_number_too_big": "tenor above 40 years once read in its unit (likely a number of days: \"2577 Năm\")",
    "bad_date": "a date that does not read as dd-mm-yyyy",
    "event_before_issue": "buyback, conversion or exercise date before the issue date",
    "retired_early_no_buyback": "bond_list says nothing is outstanding before the maturity date, but no repurchase or conversion table (domestic or international) has an event that left 0: find the date the bond ended (news) and write it as fixed_value (dd-mm-yyyy); not found: checked = y, fixed_value blank",
    "rate_zero_not_zero_coupon": "issue rate 0 on a bond the release table does not call zero coupon (HNX writes 0 for 'not given'): find the rate (news) and write it as fixed_value (%/year, e.g. 7.5); not found: checked = y, fixed_value blank (the rate stays out of the rate charts)",
    "issue_date_differs_release": "issue date in bond_list differs from the release table (suggested: the release value)",
    "outstanding_is_after_buyback": "value bought back above the value outstanding before the buyback, so the value left is negative: HNX most likely wrote the value left after the buyback as the value outstanding before it",
}


def _num(s):
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None


def is_date(column):
    return column.endswith("_date")


def _fmt(x):
    return f"{x:.4f}".rstrip("0").rstrip(".")


@functools.lru_cache(maxsize=None)
def _date(s):
    """Remembered per text: the tables repeat a few thousand dates ~110,000 times."""
    return pd.to_datetime(str(s), format="%d-%m-%Y", errors="coerce")


def row_keys(table, df):
    """One key per row: the bond code for bond_list, else code|posted|event date; '#n' for repeats."""
    parts = ["bond_code"] if table == "bond_list" else [c for c in ("bond_code", POSTED, *EVENTS) if c in df]
    key = pd.Series(["|".join(map(str, values)) for values in zip(*(df[c] for c in parts))], index=df.index, dtype=str)
    n = key.groupby(key).cumcount() + 1
    return key.where(n.eq(1), key + "#" + n.astype(str))


def suspects(table, df):
    """staging table (as text, blanks '') -> one row per suspicious cell: table, row_key, column, hnx_value,
    rule, suggested_value."""
    out = []
    keys = row_keys(table, df)
    for key, r in zip(keys, df.to_dict("records")):
        def add(col, rule, sug=""):
            out.append((table, key, col, r[col], rule, sug))
        if RATE in df:
            rate = _num(r[RATE])
            if rate is not None and rate > 25:
                add(RATE, "rate_over_25", _fmt(rate / 100))
        for col in ISSUED:
            if col in df and _num(r[col]) == 0:
                add(col, "issued_zero")
        for col in df.columns:
            if is_date(col) and str(r[col]).strip() and pd.isna(_date(r[col])):
                add(col, "bad_date")
        i = _date(r[ISSUE]) if ISSUE in df else pd.NaT
        m = _date(r[MATURITY]) if MATURITY in df else pd.NaT
        if pd.notna(i) and pd.notna(m) and i >= m:
            add(MATURITY, "issue_not_before_maturity")
        if TENOR in df:
            t = str(r[TENOR]).split()
            if len(t) == 2 and (_num(t[0]) or 0) * YEARS.get(t[1], 0) > 40:
                days = (m - i).days if pd.notna(i) and pd.notna(m) else None
                sug = f"{t[0]} Ngày" if days is not None and abs(days - _num(t[0])) <= 3 else ""
                add(TENOR, "tenor_number_too_big", sug)
        for col in EVENTS:
            if col in df and pd.notna(i) and pd.notna(_date(r[col])) and _date(r[col]) < i:
                add(col, "event_before_issue")
        if BOUGHT in df and OUTSTANDING in df:
            b, o = _num(r[BOUGHT]), _num(r[OUTSTANDING])
            if b is not None and o is not None and b > o:
                face = _num(r["face_value"]) if "face_value" in df else None
                add(OUTSTANDING, "outstanding_is_after_buyback", _fmt(o + b))
                if REMAINING in df:
                    add(REMAINING, "outstanding_is_after_buyback", _fmt(o))
                if REMAINING_QTY in df:
                    add(REMAINING_QTY, "outstanding_is_after_buyback", _fmt(o / face) if face else "")
    return pd.DataFrame(out, columns=["table", "row_key", "column", "hnx_value", "rule", "suggested_value"])


def cross_suspects(tables, asof=""):
    """Rules that need two tables (bond_list with repurchase / release); asof = bond_list date 'YYYY-MM-DD'."""
    out = []
    b = tables.get("bond_list")
    if b is None or b.empty:
        return pd.DataFrame(out, columns=["table", "row_key", "column", "hnx_value", "rule", "suggested_value"])
    keys = row_keys("bond_list", b)
    full = set()
    for name in ("repurchase", "repurchase_intl"):
        r = tables.get(name)
        if r is not None and REMAINING in r:
            full |= set(r.loc[r[REMAINING].map(_num).eq(0), "bond_code"].str.strip().str.upper())
    for name in ("conversion", "conversion_intl"):
        r = tables.get(name)
        if r is not None and "value_after_conversion" in r:
            full |= set(r.loc[r["value_after_conversion"].map(_num).eq(0), "bond_code"].str.strip().str.upper())
    rel = tables.get("release")
    issue_rel, zero_coupon = {}, set()
    if rel is not None and "interest_type" in rel:
        zero_coupon = set(rel.loc[rel["interest_type"].eq("Zero coupon"), "bond_code"].str.strip().str.upper())
    if rel is not None and ISSUE in rel:
        ok = rel[rel["status"].ne("Hết hiệu lực")] if "status" in rel else rel
        issue_rel = dict(zip(ok["bond_code"].str.strip().str.upper(), ok[ISSUE]))
    when = pd.Timestamp(asof) if asof else None
    for key, r in zip(keys, b.to_dict("records")):
        code = str(r["bond_code"]).strip().upper()
        m = _date(r[MATURITY])
        if (when is not None and r.get("status") == "Hết lưu hành" and pd.notna(m) and m > when
                and code not in full):
            out.append(("bond_list", key, FULL_BUYBACK, "", "retired_early_no_buyback", ""))
        if RATE in b and _num(r[RATE]) == 0 and code not in zero_coupon:
            out.append(("bond_list", key, RATE, r[RATE], "rate_zero_not_zero_coupon", ""))
        ir = issue_rel.get(code)
        if ir and pd.notna(_date(ir)) and ir != r[ISSUE]:
            out.append(("bond_list", key, ISSUE, r[ISSUE], "issue_date_differs_release", ir))
    return pd.DataFrame(out, columns=["table", "row_key", "column", "hnx_value", "rule", "suggested_value"])


def _values(tables):
    """{(table, row_key, column): value} of every cell."""
    out = {}
    for name, df in tables.items():
        for key, r in zip(row_keys(name, df), df.to_dict("records")):
            for col in df.columns:
                out[(name, key, col)] = r[col]
            for t, col in VIRTUAL:
                if t == name and col not in df:
                    out[(name, key, col)] = ""
    return out


def excel_repair(column, value):
    """A value as Excel may have saved it -> as HNX writes it: 2.4E+11 -> 240000000000, -90 stays -90,
    a date column's 30-12-20 -> 30-12-2020 (two-digit years read as 20yy). Anything else unchanged."""
    v = str(value).strip()
    if re.fullmatch(r"-?\d+(\.\d+)?[eE][+-]?\d+", v):
        d = Decimal(v)
        return str(int(d)) if d == d.to_integral_value() else format(d.normalize(), "f")
    if is_date(column):
        m = re.fullmatch(r"(\d{1,2})[-/](\d{1,2})[-/](\d{2})", v)
        if m:
            return f"{int(m.group(1)):02d}-{int(m.group(2)):02d}-20{m.group(3)}"
    return v


def same_value(a, b):
    """Two cell values are the same: equal text, or equal numbers (Excel drops '.0': -90 = -90.0)."""
    a, b = str(a).strip(), str(b).strip()
    if a == b:
        return True
    x, y = _num(a), _num(b)
    return x is not None and y is not None and x == y


QTY_COLUMNS = ("issued_quantity", "quantity", BOUGHT_QTY, REMAINING_QTY, "quantity_converted", "quantity_after_conversion")
VALUE_COLUMNS = ("face_value", "issued_value", OUTSTANDING, BOUGHT, REMAINING, "value_converted", "value_after_conversion",
                 "value_exercised")


def _bn(value):
    """VND bn typed by hand (997, 1004,13, 9.97E+11 = VND) -> float; None when it cannot be read ('1.004' may be 1,004)."""
    v = excel_repair("", value)
    if not re.fullmatch(r"\d+([.,](\d{1,2}|\d{4,}))?", v):
        return None
    x = float(v.replace(",", "."))
    return x / 1e9 if x >= 1e6 else x


def _left_day(column):
    m = LEFT.fullmatch(column.strip())
    return pd.to_datetime("-".join(m.groups()), format="%d-%m-%Y", errors="coerce") if m else None


def _left_rows(fixes):
    """The checked reports of the principal left -> DataFrame code, day, bn, hnx_value, oldest first."""
    rows = [(r["row_key"], _left_day(r["column"]), _bn(r["fixed_value"]), r["hnx_value"])
            for _, r in fixes.iterrows() if r["table"] == "bond_list" and LEFT.fullmatch(r["column"].strip())
            and r["checked"].strip().lower() == "y" and r["fixed_value"].strip()]
    return pd.DataFrame(rows, columns=["code", "day", "bn", "hnx_value"]).sort_values(["code", "day"])


def _hnx_moved(bond, day, hnx_value, repurchase):
    """HNX now has its own number for the bond (a row of bond_list): see the module text."""
    now = str(bond[QTY_NOW]).strip()
    own = repurchase[repurchase["bond_code"].eq(bond["bond_code"]) & repurchase["status"].ne("Hết hiệu lực")]
    return bool((_num(now) or 0) and not same_value(now, excel_repair(QTY_NOW, hnx_value))) \
        or any(pd.notna(d) and d >= day for d in own[BUYBACK_DAY].map(_date))


def _bad_left(fixes, tables, asof=""):
    """Messages on the reports of the principal left that cannot be used."""
    out = []
    bonds = tables["bond_list"].drop_duplicates("bond_code").set_index("bond_code")
    for code, g in _left_rows(fixes).groupby("code", sort=False):
        where = f"bond_list {code} 'principal_left'"
        if code not in bonds.index:
            out.append(f"{where}: no bond with this code")
            continue
        face, issue = _num(bonds.at[code, "face_value"]), _date(bonds.at[code, ISSUE])
        if g["day"].isna().any() or g["day"].duplicated().any():
            out.append(f"{where}: write one row per date, the date as dd-mm-yyyy")
        elif g["day"].min() <= issue or asof and g["day"].max() > pd.Timestamp(asof):
            out.append(f"{where}: a date is before the issue or after the data ({asof})")
        elif g["bn"].isna().any():
            out.append(f"{where}: write the principal left in VND bn (997 or 1004,13)")
        elif len(set(g["hnx_value"].map(_num))) > 1 or _num(g["hnx_value"].iloc[0]) is None:
            out.append(f"{where}: hnx_value is the quantity HNX shows as outstanding, the same on every row")
        elif not [_num(g["hnx_value"].iloc[0]) * face / 1e9, *g["bn"]] == \
                sorted([_num(g["hnx_value"].iloc[0]) * face / 1e9, *g["bn"]], reverse=True):
            out.append(f"{where}: the principal left cannot grow, nor be more than HNX shows")
    return out


def with_principal_left(bond_list, repurchase, fixes):
    """(fixed bond_list, fixed repurchase) with the reports of the principal left put in -> the same two tables and the
    number of reports used."""
    left = _left_rows(fixes)
    if left.empty:
        return bond_list, repurchase, 0
    bond_list = bond_list.copy()
    at, new = dict(zip(bond_list["bond_code"], bond_list.index)), []
    for code, g in left.groupby("code", sort=False):
        b = bond_list.loc[at[code]]
        if _hnx_moved(b, g["day"].min(), g["hnx_value"].iloc[0], repurchase):
            continue
        face = _num(b["face_value"])
        level = _num(g["hnx_value"].iloc[0])
        for day, bn in zip(g["day"], g["bn"]):
            qty = round(bn * 1e9 / face)
            r = {c: b[c] if c in b.index else "" for c in repurchase.columns}
            r.update({"row_no": "", "status": "Hiệu lực", POSTED: f"{day:%d-%m-%Y}", BUYBACK_DAY: f"{day:%d-%m-%Y}",
                      "issued_value": _fmt(_num(b["issued_quantity"]) * face), OUTSTANDING: _fmt(level * face),
                      BOUGHT: _fmt((level - qty) * face), BOUGHT_QTY: _fmt(level - qty), REMAINING: _fmt(qty * face),
                      REMAINING_QTY: _fmt(qty), "issuer": b["issuer"], "note": "hnx_corrections.csv"})
            new.append({c: r[c] for c in repurchase.columns})
            level = qty
        if _num(b[QTY_NOW]):
            bond_list.loc[at[code], [QTY_NOW, "status"]] = [_fmt(level), "Lưu hành một phần"]
    return bond_list, pd.concat([repurchase, pd.DataFrame(new, columns=repurchase.columns)], ignore_index=True), len(new)


def below_hnx(bond_list, fixed):
    """Bonds whose fixed outstanding is less than HNX shows -> (number, VND bn less); VND bonds."""
    vnd = bond_list["currency"].isin(["VNĐ", "VND"])
    q = [pd.to_numeric(t[QTY_NOW], errors="coerce").fillna(0) * pd.to_numeric(t["face_value"], errors="coerce").fillna(0)
         for t in (bond_list, fixed)]
    d = (q[0] - q[1])[vnd]
    return int(d.gt(0).sum()), float(d[d.gt(0)].sum() / 1e9)


def bad_fixes(fixes, tables, asof=""):
    """fixed_value that does not look like the column's HNX values -> one message per row ([] when all fine)."""
    out = _bad_left(fixes, tables, asof) if "bond_list" in tables else []
    face = {}
    for name, df in tables.items():
        if "face_value" in df:
            face.update({(name, k): _num(f) for k, f in zip(row_keys(name, df), df["face_value"])})
    for _, r in fixes.iterrows():
        v, col = r["fixed_value"].strip(), r["column"]
        if not v:
            continue
        where = f"{r['table']} {r['row_key']} '{col}' = '{v}'"
        if is_date(col) and pd.isna(_date(v)):
            out.append(f"{where}: write the date as dd-mm-yyyy")
        elif col == TENOR and not (len(v.split()) == 2 and _num(v.split()[0]) is not None
                                   and v.split()[1] in ("Ngày", "Tuần", "Tháng", "Năm")):
            out.append(f"{where}: write the tenor as a number and Ngày, Tuần, Tháng or Năm (2577 Ngày)")
        elif (col == RATE or col in QTY_COLUMNS or col in VALUE_COLUMNS) and _num(v) is None:
            out.append(f"{where}: write a plain number (5.2, 300000000000)")
        elif col == RATE and not 0 <= _num(v) <= 25:
            out.append(f"{where}: an issue rate is a percent per year between 0 and 25")
        elif col in QTY_COLUMNS:
            f = face.get((r["table"], r["row_key"]))
            if f and _num(v) * f > 50e12:
                out.append(f"{where}: {_num(v):,.0f} bonds x face value {f:,.0f} = {_num(v) * f / 1e9:,.0f} bn VND;"
                           " this column is a number of bonds, not a value in VND")
    return out


def sync(old, tables, asof=""):
    """old fixes table (or None), {table name: staging table as text} -> (fixes table, rows added, rows dropped).
    New suspects are added; rule and suggested_value are refreshed; rows no rule catches any more are dropped
    while nobody filled their person columns; person columns and hnx_value never change."""
    s = pd.concat([suspects(n, df) for n, df in tables.items()] + [cross_suspects(tables, asof)], ignore_index=True)
    table = pd.DataFrame(columns=COLUMNS) if old is None else old.reindex(columns=COLUMNS).fillna("").astype(str)
    for c in ("hnx_value", "suggested_value", "fixed_value"):
        table[c] = [excel_repair(col, v) for col, v in zip(table["column"], table[c])]
    found = {(t, k, c): (rule, sug) for t, k, c, rule, sug in
             zip(s["table"], s["row_key"], s["column"], s["rule"], s["suggested_value"])}
    keys = list(zip(table["table"], table["row_key"], table["column"]))
    touched = [any(str(v).strip() for v in vals) for vals in zip(*(table[c] for c in PERSON))]
    keep = pd.Series([k in found or t for k, t in zip(keys, touched)], index=table.index, dtype=bool)
    dropped = int((~keep).sum())
    table = table.loc[keep]
    have = set(zip(table["table"], table["row_key"], table["column"]))
    new = s[[k not in have for k in zip(s["table"], s["row_key"], s["column"])]].copy()
    for c in COLUMNS:
        if c not in new:
            new[c] = ""
    table = pd.concat([table, new[COLUMNS]], ignore_index=True).astype(str)
    for i, k in enumerate(zip(table["table"], table["row_key"], table["column"])):
        if k in found:
            table.iloc[i, table.columns.get_loc("rule")], table.iloc[i, table.columns.get_loc("suggested_value")] = found[k]
    return table.reset_index(drop=True), len(new), dropped


def states(fixes, tables):
    """One state per fixes row: open (not checked: HNX value used), applied, kept_as_hnx (checked, no
    fixed_value), hnx_changed (HNX now shows another value than hnx_value, or the row is gone: nothing applied)."""
    value = _values(tables)
    out = []
    first = _left_rows(fixes).groupby("code")["day"].min().to_dict()
    bonds = {r["bond_code"]: r for r in tables["bond_list"].to_dict("records")} \
        if any(LEFT.fullmatch(c.strip()) for c in fixes["column"]) else {}
    for _, r in fixes.iterrows():
        day = _left_day(r["column"]) if r["table"] == "bond_list" else None
        if day is not None:
            b = bonds.get(r["row_key"])
            moved = b is None or _hnx_moved(b, first.get(r["row_key"], day), r["hnx_value"], tables["repurchase"])
            now = None if moved else r["hnx_value"]
        else:
            now = value.get((r["table"], r["row_key"], r["column"]))
        if now is None or not same_value(now, excel_repair(r["column"], r["hnx_value"])):
            out.append("hnx_changed")
        elif r["checked"].strip().lower() == "y":
            out.append("applied" if r["fixed_value"].strip() else "kept_as_hnx")
        else:
            out.append("open")
    return pd.Series(out, index=fixes.index, dtype=str)


def apply(name, df, fixes):
    """staging table (as text) with its 'applied' fixes put in -> (table, cells changed). A fix is used only
    when the HNX value is still the one the person saw (hnx_value). The table always gets its VIRTUAL
    columns (blank unless fixed)."""
    df = df.copy()
    for t, col in VIRTUAL:
        if t == name and col not in df:
            df[col] = ""
    if fixes is None or fixes.empty:
        return df, 0
    row = dict(zip(row_keys(name, df), df.index))
    n = 0
    mine = fixes[fixes["table"].eq(name) & fixes["checked"].str.strip().str.lower().eq("y")
                 & fixes["fixed_value"].str.strip().ne("")]
    for _, r in mine.iterrows():
        i = row.get(r["row_key"])
        if i is not None and r["column"] in df and same_value(df.at[i, r["column"]], r["hnx_value"]):
            df.at[i, r["column"]] = r["fixed_value"].strip()
            n += 1
    return df, n
