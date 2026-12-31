"""The hand-kept company table data/manual/issuers.csv: one row per issuer in bond_list.

Columns: issuer_id (HNX ticker, or "N:<hash>" for a name HNX's registry does not have), hnx_name (name on
HNX), company_name (standard name), group_name (standard group name; blank = the company stands alone, and stays blank in issuer_map),
note. Issuers with the same group_name (case and accents ignored) form one group.

group_id = "G:<brand>" when group_name is a known brand (GROUP_BRANDS: Novaland -> G:novaland), else
"G:<ticker of the issuer with most bonds in the group>"; a company alone keeps "G:<its ticker>".
"""
import pandas as pd

from src.transform.issuer_names import fold_ascii
from src.transform.issuer_registry import GROUP_BRANDS

COLUMNS = ["issuer_id", "hnx_name", "company_name", "group_name", "note"]
BRAND_OF_NAME = {fold_ascii(name): b for b, name in GROUP_BRANDS.items()}


def sort_companies(t):
    """Grouped companies first (by group, then name), then the companies alone (by name)."""
    key = pd.DataFrame({"alone": t["group_name"].eq(""), "g": t["group_name"].map(fold_ascii),
                        "c": t["company_name"].map(fold_ascii)})
    return t.loc[key.sort_values(["alone", "g", "c"], kind="stable").index].reset_index(drop=True)


def add_new_companies(table, issuers, std_name, note):
    """table (issuers.csv as read, or None) + issuers {issuer_id: hnx_name} of bond_list ->
    (table with a row for every issuer not yet in it, number of rows added). Rows already there are
    never changed; a new row gets std_name(issuer_id), a machine-made standard name, and no group."""
    table = pd.DataFrame(columns=COLUMNS) if table is None else table.copy()
    for c in COLUMNS:
        if c not in table.columns:
            table[c] = ""
    have = set(table["issuer_id"])
    new = [{"issuer_id": i, "hnx_name": n, "company_name": std_name(i), "group_name": "", "note": note}
           for i, n in sorted(issuers.items()) if i not in have]
    if new:
        table = pd.concat([table, pd.DataFrame(new)], ignore_index=True)
    return table, len(new)


def groups(table, n_bonds):
    """-> ({issuer_id: group_id}, {issuer_id: group_name}, {issuer_id: company_name}).
    group_name of a company alone (blank group_name, or the only company of its group) is blank;
    its group_id is "G:<its ticker>"."""
    group_of, group_name, company = {}, {}, {}
    members = {}
    label = {}
    for iid, cname, gname in zip(table["issuer_id"], table["company_name"], table["group_name"]):
        iid, cname, gname = iid.strip(), cname.strip(), gname.strip()
        if not iid:
            continue
        company[iid] = cname
        if gname:
            k = fold_ascii(gname)
            members.setdefault(k, []).append(iid)
            label.setdefault(k, gname)
        else:
            group_of[iid], group_name[iid] = f"G:{iid}", ""
    for k, mem in members.items():
        if len(mem) == 1:                       # a group of one company is a company alone
            group_of[mem[0]], group_name[mem[0]] = f"G:{mem[0]}", ""
            continue
        brand = BRAND_OF_NAME.get(k)
        gid = f"G:{brand}" if brand else "G:" + max(mem, key=lambda t: (n_bonds.get(t, 0), t))
        for t in mem:
            group_of[t], group_name[t] = gid, label[k]
    return group_of, group_name, company
