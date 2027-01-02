"""Rules on the built tables (pure): what makes a table wrong, when private placements and public offerings may be added
together, and what still waits for a person. Used by the steps check-tables, combine-market, build-dashboard and update."""
from dataclasses import dataclass
from datetime import date
from enum import Enum

from src.transform import late_status as L
from src.transform import news_rules as N


class Severity(str, Enum):
    CHECK = "check"      # the dashboard may be wrong about a bond until a person answers
    REMIND = "remind"    # good to know


@dataclass(frozen=True)
class ReviewItem:
    severity: Severity
    kind: str                    # bond_state | new_company | hnx_typo | rate_notice | loose_match
    file: str                    # the hand-made file to edit
    key: str                     # what to look for in that file
    detail: str


# ---------------------------------------------------------------- whole-market total
def market_total_allowed(hnx: date, vsdc: date) -> tuple[bool, str]:
    """May the page add private placements and public bonds together? -> (allowed, why not). Read in different months,
    the latest month holds the bonds of one source only."""
    if (hnx.year, hnx.month) != (vsdc.year, vsdc.month):
        return False, "different_months"
    return True, ""


# ---------------------------------------------------------------- built tables
CURRENCIES = ("VND", "USD", "SGD", "KRW")
MATURITY_CHANGES = ("", "extend", "shorten", "buyback", "conversion", "extend+buyback", "unknown")
MONTH_STATUS = ("outstanding", "extended", "overdue_unpaid", "settled", "ended_unverified", "not_yet_issued")
LEDGER_EVENTS = ("coupon", "principal", "late_notice", "extend_notice", "pay_change")
SEGMENTS = ("private", "public")
TABLE_RULES = {
    "bond_master": {"key": ("bond_code",), "enums": {"currency": CURRENCIES, "maturity_change": MATURITY_CHANGES}},
    "bond_month": {"key": ("bond_code", "month"), "enums": {"status": MONTH_STATUS}, "parent": "bond_master"},
    "terms_history": {"key": ("bond_code", "terms_version"), "parent": "bond_master"},
    "payment_ledger": {"enums": {"event_type": LEDGER_EVENTS}, "parent": "bond_master"},
    "issuer_map": {"key": ("bond_code",)},
    "news_classified": {"key": ("file_ref_id",)},
    "market_bond_month": {"key": ("bond_code", "month"), "enums": {"segment": SEGMENTS}},
}


def _some(values, n=5):
    values = sorted(map(str, values))
    return ", ".join(values[:n]) + (f" and {len(values) - n} more" if len(values) > n else "")


def table_errors(tables: dict) -> list[str]:
    """Repeated keys, values no rule knows and bonds missing from the parent table, for {table name: DataFrame}: the
    tables given are checked, each with its parent among them."""
    errors = []
    for name, df in tables.items():
        rule = TABLE_RULES[name]
        if "key" in rule:
            repeated = df.loc[df.duplicated(list(rule["key"])), list(rule["key"])]
            if len(repeated):
                errors.append(f"{name}: {len(repeated)} repeated key(s): {_some(' '.join(map(str, r)) for r in repeated.values)}")
        for column, allowed in rule.get("enums", {}).items():
            unknown = set(df[column].fillna("")) - set(allowed)
            if unknown:
                errors.append(f"{name}.{column}: value(s) not in the list of src/transform/quality_rules.py: {_some(unknown)}")
        if "parent" in rule:
            orphans = set(df["bond_code"]) - set(tables[rule["parent"]]["bond_code"])
            if orphans:
                errors.append(f"{name}: {len(orphans)} bond(s) not in {rule['parent']}: {_some(orphans)}")
    return errors


# ---------------------------------------------------------------- what waits for a person
NEW_COMPANY_NOTE = "new on "                       # note the step map-issuers writes on a new row of issuers.csv
LATE_STATUS, ISSUERS, HNX_CORRECTIONS, PUBLIC_MATCHES = (
    f"data/manual/{name}.csv" for name in
    ("late_status", "issuers", "hnx_corrections", "public_matches"))


def review_items(late_status, issuers, corrections, public_match=None) -> list[ReviewItem]:
    """Everything that waits for a person: first the bonds whose state newer notices may change, then the reminders.
    public_match = None when the public offerings are not built."""
    def remind(kind, file, rows, key, detail):
        return [ReviewItem(Severity.REMIND, kind, file, key(r), detail(r)) for r in rows.to_dict("records")]

    def unchecked(df):
        return df[~df["checked"].map(N.is_checked)]

    items = [ReviewItem(Severity.CHECK if r["question"] in L.MUST else Severity.REMIND, "bond_state", LATE_STATUS,
                        r["bond_code"], f"{r['issuer']}: {r['question']}")
             for r in L.waiting(late_status).to_dict("records")]
    items += remind("new_company", ISSUERS, issuers[issuers["note"].str.startswith(NEW_COMPANY_NOTE)],
                    lambda r: r["issuer_id"], lambda r: f"{r['company_name']}: {r['note']}")
    items += remind("hnx_typo", HNX_CORRECTIONS, unchecked(corrections),
                    lambda r: r["row_key"], lambda r: f"{r['table']}, {r['column']} = {r['hnx_value']}: {r['rule']}")
    if public_match is None:
        return items
    loose = public_match[public_match["match_tier"].ne("") & public_match["used"].ne("True")]
    items += remind("loose_match", PUBLIC_MATCHES, loose, lambda r: r["vsdc_code"],
                    lambda r: f"same bond as VBMA row {r['vbma_row']}? (confirm_match or reject_match)")
    return items

