"""Rules on the built tables (src/transform/quality_rules.py), on the made-up rows of tests/sample_data.py."""
from datetime import date

import pandas as pd
import pytest

import sample_data as S
from src.transform import quality_rules as R


@pytest.mark.parametrize("hnx, vsdc, want", [
    (date(2027, 1, 5), date(2027, 1, 5), (True, "")),
    (date(2027, 1, 1), date(2027, 1, 31), (True, "")),
    (date(2027, 1, 31), date(2027, 1, 1), (True, "")),
    (date(2027, 1, 31), date(2027, 2, 2), (False, "different_months")),
    (date(2026, 1, 5), date(2027, 1, 5), (False, "different_months")),
])
def test_market_total(hnx, vsdc, want):
    assert R.market_total_allowed(hnx, vsdc) == want


# ---------------------------------------------------------------- tables
def test_good_tables_have_no_error():
    assert R.table_errors(S.tables()) == []


@pytest.mark.parametrize("table, change, why", [
    ("bond_master", lambda d: pd.concat([d, d.head(1)]), "bond_master: 1 repeated key(s): LIVE1"),
    ("bond_month", lambda d: pd.concat([d, d.head(1)]), "bond_month: 1 repeated key(s): LIVE1 2026-11"),
    ("bond_master", lambda d: d.assign(currency="EUR"), "bond_master.currency: value(s) not in the list"),
    ("market_bond_month", lambda d: d.assign(segment="other"), "market_bond_month.segment"),
    ("payment_ledger", lambda d: d.assign(bond_code="NOBODY"), "payment_ledger: 1 bond(s) not in bond_master: NOBODY"),
    ("issuer_map", lambda d: pd.concat([d, d.head(1)]), "issuer_map: 1 repeated key(s): LIVE1"),
    ("news_classified", lambda d: pd.concat([d, d.head(1)]), "news_classified: 1 repeated key(s): 1"),
])
def test_table_errors(table, change, why):
    t = S.tables()
    t[table] = change(t[table])
    assert any(why in e for e in R.table_errors(t))


def test_every_rule_has_a_sample_and_a_table_can_be_checked_alone():
    t = S.tables()
    assert set(t) == set(R.TABLE_RULES)
    assert R.table_errors({"market_bond_month": t["market_bond_month"].assign(segment="other")})


# ---------------------------------------------------------------- the list for a person
def test_a_bond_whose_state_may_change_comes_first():
    items = R.review_items(**S.reminders())
    assert [(i.kind, i.key) for i in items if i.severity is R.Severity.CHECK] == [("bond_state", "LATE1"), ("bond_state", "LIVE1")]
    assert [(i.kind, i.key) for i in items if i.severity is R.Severity.REMIND] == [
        ("bond_state", "EXT1"), ("new_company", "MAUB"), ("hnx_typo", "LIVE1"), ("loose_match", "PUBV1")]


def test_no_loose_match_without_the_public_part():
    items = R.review_items(**{**S.reminders(), "public_match": None})
    assert items and "loose_match" not in {i.kind for i in items}
