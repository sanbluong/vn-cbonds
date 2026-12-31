"""Step 'match-public': VSDC public bonds <-> rows of the VBMA history file (data/interim/public_match.csv).

    python run.py match-public

Tiers and rules: src/transform/public_match.py. Hand decisions (optional): data/manual/public_matches.csv with
columns kind, vsdc_code, vbma_row, note (kind = confirm_match / reject_match / exclude). A loose pair is used
only after a confirm_match row; the step lists the pairs still waiting for one.
"""
from src import paths as P
from src.step import Step

STEP = Step("match-public", optional=True,
            inputs=(P.VSDC_BOND_LIST, P.VSDC_BOND_DETAIL, P.VBMA_HISTORY, P.PUBLIC_MATCHES),
            outputs=(P.PUBLIC_MATCH,))


def sides():
    """(vsdc, vbma) typed as the matcher wants them (value_bn = VSDC issued value / 1e9)."""
    import pandas as pd

    from src.io.tables import read_csv
    from src.transform.public_bond_master import vbma_side, vsdc_side
    v = vsdc_side(read_csv(P.VSDC_BOND_LIST), read_csv(P.VSDC_BOND_DETAIL))
    b = vbma_side(read_csv(P.VBMA_HISTORY))
    vs = v[["vsdc_code", "issuer", "issue_date", "maturity_date"]].assign(value_bn=v["issued_value"] / 1e9)
    vb = pd.DataFrame({"row": b["vbma_row"].astype(int), "code": b["vbma_code"], "issuer": b["vbma_issuer"],
                       "issue_date": b["vbma_issue_date"], "maturity_date": b["vbma_maturity_date"],
                       "value_bn": b["vbma_value"] / 1e9})
    return v, b, vs, vb


def main():
    import os

    from src.io.tables import read_csv, write_csv
    from src.transform.public_match import match
    _, _, vs, vb = sides()
    fixes = read_csv(P.PUBLIC_MATCHES) if os.path.exists(P.PUBLIC_MATCHES) else None
    links = match(vs, vb, fixes)
    write_csv(links, P.PUBLIC_MATCH)
    paired = links[links["match_tier"].ne("")]
    print(f"pairs by tier: {paired['match_tier'].value_counts().to_dict()}; VSDC only "
          f"{links['note'].eq('vsdc only').sum()}, VBMA only {links['note'].eq('vbma only').sum()}")
    from src.transform.public_bond_master import VALUE_TOLERANCE
    off = paired[paired["used"] & ((paired["value_ratio"] - 1).abs() > VALUE_TOLERANCE)]
    print(f"used pairs whose values differ by more than {VALUE_TOLERANCE:.0%} (kept as each source gives them, "
          f"value_check = differs in the master): {len(off)}, of them confirmed loose pairs "
          f"{int(off['match_tier'].eq('loose').sum())}")
    wait = paired[~paired["used"]]
    if len(wait):
        print(f"{len(wait)} loose pair(s) kept apart until a confirm_match row in {P.rel(P.PUBLIC_MATCHES)}:")
        for r in wait.itertuples(index=False):
            print(f"  vsdc_code={r.vsdc_code} vbma_row={r.vbma_row} (VBMA code {r.vbma_code}): issue dates "
                  f"{r.issue_days} days apart, value ratio {r.value_ratio}, name {r.name_sim}")


if __name__ == "__main__":
    main()
