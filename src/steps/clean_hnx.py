"""Step 'clean-hnx': find HNX typos in the staging tables by rules, keep them in a hand-checked table and
write a fixed copy of each staging table (rules in src/transform/hnx_corrections.py).

Input : data/staging/{bond_list,release,release_intl,repurchase,repurchase_intl,conversion,conversion_intl,
        warrant}.csv                         exactly as HNX served them (never changed here)
        data/manual/hnx_corrections.csv        one row per suspicious cell; a person fills fixed_value and
                                             checked = y. The step adds rows for new suspects, refreshes rule and
                                             suggested_value, drops untouched rows no rule catches any more; it never
                                             changes fixed_value, checked, note.
Output: data/interim/<table>_clean.csv       the staging table with the checked fixes put in (identical to the
                                             staging table while no fix is checked). Every later step reads these.

Usage:  python run.py clean-hnx
"""
import sys

from src import paths as P
from src.step import Step

STEP = Step("clean-hnx",
            inputs=tuple(src for src, _ in P.HNX_CLEAN.values()) + (P.HNX_CORRECTIONS,),
            outputs=tuple(out for _, out in P.HNX_CLEAN.values()))


def main():
    import os

    from src.io.tables import read_csv, write_csv
    from src.transform.hnx_columns import in_english
    from src.transform.hnx_corrections import apply, bad_fixes, missing_columns, states, sync, with_principal_left

    tables = {name: in_english(read_csv(src)) for name, (src, _) in P.HNX_CLEAN.items()}
    missing = missing_columns(tables)
    if missing:
        sys.exit("data/staging/: columns the pipeline reads are missing (HNX renamed or dropped them?); nothing "
                 "written:\n  " + "\n  ".join(missing) + "\nAdd the new names to src/transform/hnx_columns.py, or "
                 "update REQUIRED_COLUMNS and the code that reads them (src/transform/hnx_corrections.py).")
    old = read_csv(P.HNX_CORRECTIONS) if os.path.exists(P.HNX_CORRECTIONS) else None
    from src.io.manifest import snapshot_date
    asof = f"{snapshot_date('bond_list'):%Y-%m-%d}"
    fixes, n_new, n_dropped = sync(old, tables, asof)
    if old is None or not fixes.equals(old.reindex(columns=fixes.columns).fillna("").astype(str)) \
            or list(old.columns) != list(fixes.columns):
        write_csv(fixes, P.HNX_CORRECTIONS, quiet=True)
        print(f"-> {P.rel(P.HNX_CORRECTIONS)} ({n_new} new rows, {n_dropped} untouched rows no rule catches dropped)")
    bad = bad_fixes(fixes, tables, asof)
    if bad:
        sys.exit(f"{P.rel(P.HNX_CORRECTIONS)}: {len(bad)} fixed_value to correct (nothing applied):\n  "
                 + "\n  ".join(bad))
    fixed = {name: apply(name, df, fixes) for name, df in tables.items()}
    bonds, buybacks, n_left = with_principal_left(fixed["bond_list"][0], fixed["repurchase"][0], fixes)
    fixed["bond_list"], fixed["repurchase"] = (bonds, fixed["bond_list"][1]), (buybacks, fixed["repurchase"][1])
    if n_left:
        print(f"{n_left} payments of principal that HNX does not record, as reported by the companies")
    for name, (_, out) in P.HNX_CLEAN.items():
        df, n = fixed[name]
        write_csv(df, out, quiet=True)
        print(f"-> {P.rel(out)} ({len(df)} rows, {n} cells fixed)")
    st = states(fixes, tables)
    c = st.value_counts().to_dict()
    print("corrections: " + (", ".join(f"{k} {v}" for k, v in sorted(c.items())) or "none"))
    if c.get("open"):
        print(f"  to check by hand: {c['open']} rows ({P.rel(P.HNX_CORRECTIONS)}: fill fixed_value, set checked = y)")
    changed = fixes[st.eq("hnx_changed")]
    if len(changed):
        print(f"WARNING: HNX changed {len(changed)} values since they were fixed by hand (fix not applied, look again):")
        print(changed[["table", "row_key", "column", "hnx_value", "fixed_value"]].to_string(index=False))


if __name__ == "__main__":
    main()
