"""Step 'build-public-month': public bonds by month (data/final/public_bond_month.parquet) and the checks against
the VBMA monthly reports (data/qa/public_vbma_compare.csv, public_date_check.csv). No request.

    python run.py build-public-month

Rules: src/transform/public_bond_month.py. Buyback dates from the corrected copy of the VBMA file (vbma_corrections.csv) end
the VBMA-only bonds early; for bonds on VSDC the VSDC dates are kept (VSDC wins). The as-of date is the date of the VSDC fetch used by parse-public.
The step stops when the as-of month differs from VSDC's registered values or the roll-forward does not add up.
The month table and the date check hold rows of the VBMA history file, so they are not in git.
"""
from src import paths as P
from src.step import Step

STEP = Step("build-public-month", optional=True,
            inputs=(P.PUBLIC_BOND_MASTER, P.VSDC_BOND_LIST, P.VSDC_REGISTRATIONS, P.VSDC_NEWS, P.VBMA_HISTORY,
                    P.VBMA_MONTHLY, P.VBMA_MONTHLY_HEADLINE, P.VBMA_CORRECTIONS),
            outputs=(P.PUBLIC_BOND_MONTH, P.PUBLIC_VBMA_COMPARE, P.PUBLIC_DATE_CHECK))


def main():
    import sys

    from src.io.tables import read_csv, write_csv, write_parquet
    from src.transform import public_bond_month as M
    ms = read_csv(P.PUBLIC_BOND_MASTER)
    asof = read_csv(P.VSDC_BOND_LIST)["fetched_on"].iloc[0]
    corr = read_csv(P.VBMA_CORRECTIONS)
    ends = M.corrected_ends(corr)
    on_vsdc = ms[ms["vsdc_code"].ne("") & ms["vbma_row"].isin(list(ends))]
    bm = M.build(ms, read_csv(P.VSDC_REGISTRATIONS), read_csv(P.VSDC_NEWS), asof, ends)
    errors = M.check(bm, ms)
    if errors:
        sys.exit("build-public-month check FAILED:\n  " + "\n  ".join(errors))
    write_parquet(bm, P.PUBLIC_BOND_MONTH)
    print(f"Corrected buyback dates: {len(ends)} row(s); {len(on_vsdc)} of them on VSDC (VSDC dates kept)")
    print(f"-> {P.rel(P.PUBLIC_BOND_MONTH)} ({len(bm)} rows, as of {asof}); how bonds end: "
          f"{bm.drop_duplicates('bond_code')['end_basis'].value_counts().to_dict()}")
    monthly = read_csv(P.VBMA_MONTHLY)
    cmp = M.vbma_compare(ms, monthly, read_csv(P.VBMA_MONTHLY_HEADLINE))
    write_csv(cmp, P.PUBLIC_VBMA_COMPARE)
    print(cmp.to_string(index=False))
    dc = M.date_check(ms, monthly, read_csv(P.VBMA_HISTORY))
    write_csv(dc, P.PUBLIC_DATE_CHECK)
    print(f"Appendix 2 public dates vs the VBMA file: {dc['check'].value_counts().to_dict()}")
    for r in dc[dc["check"].eq("differs")].itertuples(index=False):
        print(f"  {r.report_month} {r.code}: report '{r.issue_date_text}' read {r.date_read} -> {r.issue_date}, "
              f"VBMA file {r.vbma_file_date}, VSDC {r.vsdc_date or '-'}")


if __name__ == "__main__":
    main()
