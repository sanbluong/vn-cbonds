"""Who issued each bond in bond_list and which corporate group it belongs to (pure; the step is
src/steps/map_issuers.py).

  1. Issuer name in bond_list -> issuer_id. The HNX company registry (company_list.csv, "TICKER - name")
     is the backbone: issuer_id = the HNX ticker (e.g. NVL, H79C), matched by
        same_name  same name after normalisation (case, spacing, CTCP = Công ty cổ phần, ...)
        renamed    matches a former name: "(tên cũ: ...)" in the registry
        abbrev     same name without legal-form words (Công ty, cổ phần, TNHH...), unique match
        fuzzy      similar name (uncertain: not applied, issuer_id = "N:" + short hash of the name)
        unmatched  no registry entry: issuer_id = "N:" + short hash of the name
  2. Companies and groups: data/manual/issuers.csv, one row per issuer in bond_list, kept by hand:
     standard company name and group name (see src/transform/issuer_table.py). A bond_list issuer
     missing from it gets a new row (machine-made standard name, no group); other rows are never changed.
"""
from collections import Counter

import pandas as pd

from src.transform.issuer_table import add_new_companies, groups, sort_companies
from src.transform.issuer_names import acronyms_of, nfc, std_company_name
from src.transform.issuer_registry import Registry

COLUMNS = ["bond_code", "company_name", "group_id", "group_name"]


def build(comp, bonds, companies, new_note):
    """-> (issuer_map, companies table). comp = company_list, bonds = bond_list, as read from CSV (text,
    blanks ''); companies = data/manual/issuers.csv or None; new_note = note of the rows added."""
    reg = Registry(comp)
    names = sorted({nfc(x) for x in bonds["issuer"]} - {""})
    resolved = {nm: reg.resolve(nm) for nm in names}
    issuer_of = {nm: r[0] for nm, r in resolved.items()}

    codes = bonds["bond_code"].str.strip()
    issuer = bonds["issuer"].map(lambda x: issuer_of.get(nfc(x), ""))
    n_bonds = issuer.value_counts().to_dict()
    first_name = {}
    for nm in bonds["issuer"]:
        if nfc(nm):
            first_name.setdefault(issuer_of[nfc(nm)], nfc(nm))

    acronyms = acronyms_of(set(names) | set(reg.name.values()))
    companies, n_new = add_new_companies(
        companies, first_name, lambda i: std_company_name(reg.name.get(i, first_name[i]), acronyms), new_note)
    companies = sort_companies(companies)
    group_of, group_name, company_name = groups(companies, n_bonds)

    em = pd.DataFrame({"bond_code": codes, "company_name": issuer.map(company_name).fillna(""),
                       "group_id": issuer.map(group_of).fillna(""), "group_name": issuer.map(group_name).fillna("")})
    em = em[em["bond_code"].ne("")].drop_duplicates("bond_code").sort_values("bond_code")[COLUMNS]

    print(f"issuers in bond_list: {len(first_name)} {dict(Counter(r[1] for r in resolved.values()))}; "
          f"new rows added to issuers.csv: {n_new}")
    size = Counter(group_of[i] for i in first_name)
    multi = {g: n for g, n in size.items() if n > 1}
    print(f"groups with > 1 company: {len(multi)} ({sum(multi.values())} companies)")
    for g, n in sorted(multi.items(), key=lambda x: (-x[1], x[0]))[:12]:
        print(f"   {g:<14} {n:>3}  {group_name[next(i for i in first_name if group_of[i] == g)]}")
    return em, companies
