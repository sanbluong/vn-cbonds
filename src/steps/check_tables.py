"""Step 'check-tables': every check of the built tables, against sources they were not built from. Reads only,
writes its report to data/qa/; no other step reads it.

  A. bond_master: stock-flow reconciliation per bond and row invariants
                                                           -> data/qa/check_stock_flow.csv
     (rules: src/transform/bond_checks.py)
  B. bond_month: the as-of month equals bond_master per currency (the step fails if not)
  C. extension notices: every bond with one shows an extension in the ledger (the step fails if not, after
     writing the report A; uncovered_extension_bonds is also counted by the self-test)
  D. repeated keys, unknown values and bonds missing from bond_master (rules: src/transform/quality_rules.py;
     the step fails before it writes anything). market_bond_month is checked by combine-market, which builds it

Usage:  python run.py check-tables
"""
from src import paths as P
from src.step import Step

STEP = Step("check-tables",
            inputs=(P.LEDGER, P.BOND_MASTER, P.TERMS_HISTORY, P.BOND_MONTH, P.NEWS_CLASSIFIED, P.ISSUER_MAP,
                    P.REPURCHASE_CLEAN, P.REPURCHASE_INTL_CLEAN, P.RAW_MANIFEST),
            outputs=(P.CHECK_STOCK_FLOW,))


def asof_month_errors(bm, master, asof):
    """B. closing value of the as-of month in bond_month = outstanding of bond_master, per currency."""
    got = bm[bm["month"].eq(f"{asof:%Y-%m}")].groupby("currency")["closing_value"].sum()
    want = master.assign(v=master["outstanding_value"].astype("int64")).groupby("currency")["v"].sum()
    want = want[want > 0]
    return [] if got.reindex(want.index).fillna(0).astype("int64").equals(want) else \
        [f"as-of month of bond_month differs from bond_master:\n{got}\nvs\n{want}"]


def uncovered_extension_bonds(asof, master, terms, ledger, news):
    """C. Bonds with an extension notice (a code of bond_master) that the ledger does not show as extended
    (src/transform/payment_ledger.py uncovered_extensions); expected none. The tables as text, blanks as ''; also used by
    src/selftest.py."""
    from src.text import norm_code
    from src.transform.payment_ledger import load_notices, uncovered_extensions
    code = master["bond_code"].map(norm_code)
    full = master["maturity_change"].str.contains("buyback|conversion")
    notes = load_notices(news, asof)
    notes = notes[notes["code"].isin(set(code))]
    return uncovered_extensions(ledger, notes, dict(zip(code[full], master.loc[full, "new_maturity_date"])),
                                set(terms.loc[terms["change"].eq("extension"), "bond_code"].map(norm_code)))


def main():
    import os
    import sys

    import pandas as pd

    from src.io.manifest import snapshot_date
    from src.io.tables import read_csv, write_csv
    from src.transform.bond_checks import reconcile
    from src.transform.quality_rules import table_errors

    os.makedirs(P.QA, exist_ok=True)
    asof = snapshot_date("bond_list")
    from src.transform.bond_master import contract_maturity
    master, terms = read_csv(P.BOND_MASTER), read_csv(P.TERMS_HISTORY)
    ledger, news, months = read_csv(P.LEDGER), read_csv(P.NEWS_CLASSIFIED), pd.read_parquet(P.BOND_MONTH)
    tables = {"bond_master": master, "bond_month": months, "terms_history": terms, "payment_ledger": ledger,
              "issuer_map": read_csv(P.ISSUER_MAP), "news_classified": news}
    broken = table_errors(tables)
    if broken:
        sys.exit("D. the built tables break a rule:\n  " + "\n  ".join(broken))
    print(f"D. keys, known values and parent bonds: {len(tables)} tables, no error")
    end = contract_maturity(master, terms)

    miss = uncovered_extension_bonds(asof, master, terms, ledger, news)
    print(f"C. extension notices the ledger does not show as an extension: {len(miss)} bonds (expected 0)")

    master["contract_maturity"] = end
    r, flags = reconcile(master, [read_csv(P.REPURCHASE_CLEAN), read_csv(P.REPURCHASE_INTL_CLEAN)], asof)
    issues = r[r["recon_reason"].ne("") | r["invariant_flags"].ne("")]
    write_csv(issues, P.CHECK_STOCK_FLOW)
    n, ok = len(r), int(r["recon_reason"].eq("").sum())
    print(f"A. stock-flow: {ok}/{n} bonds reconcile ({ok / n:.1%}); not reconciled by reason:")
    print("  " + r.loc[r["recon_reason"].ne(""), "recon_reason"].value_counts().to_string().replace("\n", "\n  "))
    print("   invariants: " + ", ".join(f"{k} {v}" for k, v in flags.items()))

    from src.transform.bond_month import with_master
    errors = asof_month_errors(with_master(months, master), master, pd.Timestamp(asof))
    if errors:
        sys.exit("B. as-of month check FAILED:\n  " + "\n  ".join(errors))
    print(f"B. as-of month {asof:%Y-%m} of bond_month = bond_master per currency")
    if miss:
        sys.exit(f"C. extension check FAILED: {len(miss)} bonds have an extension notice the ledger does not show as "
                 "an extension (rules: src/transform/payment_ledger.py, unattached_extensions / uncovered_extensions):\n  "
                 + ", ".join(miss))


if __name__ == "__main__":
    main()
