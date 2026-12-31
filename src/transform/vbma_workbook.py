"""Hand-corrected copies of the VBMA history file (2026-12-20). For a bond known to have been bought back in full
before its maturity, the buyback date is typed over NGÀY ĐÁO HẠN. Two such files:
  * thi_truong_tpdn.csv (Excel): the history file itself, corrected: every row (full sheet);
  * 'Corporate Bonds Data_SNI Ratings.xlsx', sheet 'Sheet2': only the corrected rows (partial sheet).

Pure: takes the sheet as read by the caller (a DataFrame, every cell as it is) and the history file's rows
(history.standard) and returns one row per public row of the history file, saying what the corrected copy changes:
  change = earlier    the corrected date is before the history file's maturity: bought back in full on that date
           later      the corrected date is after it (not used; listed so that it is seen)
           blank      the date was left empty: the end is not known
           same       no change
The two sheets are paired by issuer + issue date + value (not by row number, so an inserted row does no harm).
Full sheet: every public row of the history file must be found exactly once in the corrected copy, else ValueError.
Partial sheet (import-vbma --partial): only the corrected rows are returned. Where two original rows
share issuer, date and value (two tranches), the code tells them apart. A row of the corrected sheet that is not in
the history file comes back with row -1 and change 'unmatched' (never used; the step lists it). `combine`
merges the files.
The working workbook's sheet has extra columns of its own (quarters, totals, 'Active', ...): only the history file's columns
are read, plus Active (kept as written, for information).
"""
import pandas as pd

from src.transform.vbma_history import HEADER, public_rows, standard

ALIASES = {"MÃ TP": "MÃ TRÁI PHIẾU"}          # the header says MÃ TP in one sheet
ACTIVE = "Active"
KEY = ["issuer", "issue_date", "value_bn"]
COLUMNS = ["row", "code", "issuer", "issue_date", "value_bn", "vbma_maturity_date", "corrected_maturity_date",
           "corrected_active", "change"]


def sheet_rows(sheet):
    """the corrected sheet -> standard columns (+ 'active'). ValueError when a history-file column is missing."""
    names = {str(c).strip(): c for c in sheet.columns}
    for a, h in ALIASES.items():
        if a in names and h not in names:
            names[h] = names.pop(a)
    missing = [h for h in HEADER if h not in names]
    if missing:
        raise ValueError(f"Corrected VBMA sheet: missing columns {missing}")
    sub = sheet[[names[h] for h in HEADER]].copy()
    sub.columns = list(HEADER)
    out = standard(sub)
    out["active"] = (sheet[names[ACTIVE]].astype("string").str.strip() if ACTIVE in names
                     else pd.Series(pd.NA, index=sheet.index, dtype="string")).to_numpy()
    return out


def _key(df):
    return pd.DataFrame({"issuer": df["issuer"].astype("string").str.strip().str.upper(),
                         "issue_date": df["issue_date"], "value_bn": df["value_bn"].round(3)})


def changes(original, corr, partial=False):
    """original: history.standard(history sheet); corr: sheet_rows(the corrected sheet); partial: the corrected sheet holds only the
    corrected rows. -> DataFrame COLUMNS, one row per public row of the history file (full sheet) or per row of
    the corrected sheet (partial), in original row order."""
    m, s = public_rows(original), public_rows(corr)
    kc = [f"k_{c}" for c in KEY]
    m = m.assign(**{f"k_{c}": v for c, v in _key(m).items()})
    s = s.assign(**{f"k_{c}": v for c, v in _key(s).items()})
    keep = kc + ["maturity_date", "active"]
    if partial:
        if s.duplicated(kc).any():
            raise ValueError("Corrected partial sheet: the same issuer, issue date and value twice")
        if m.duplicated(kc).any():
            # two tranches with the same issuer, date and value (e.g. CTG1926T20/01, CTG1929T20/01): the code
            # tells them apart
            m["k_code"], s["k_code"] = m["code"].fillna(""), s["code"].fillna("")
            kc, keep = kc + ["k_code"], keep + ["k_code"]
            if m.duplicated(kc).any() and len(m[m.duplicated(kc, keep=False)].merge(s[kc], on=kc)):
                raise ValueError("Corrected partial sheet: a row matches two rows of the history file")
        s["corr_code"], s["corr_issuer"] = s["code"], s["issuer"]
        j = m.merge(s[keep + ["corr_code", "corr_issuer"]].rename(columns={"maturity_date": "corrected_maturity_date"}),
                    on=kc, how="right", indicator=True)
        lost = j["_merge"].ne("both")
        j.loc[lost, "row"] = -1
        for c, k in (("code", "corr_code"), ("issuer", "corr_issuer"), ("issue_date", "k_issue_date"),
                     ("value_bn", "k_value_bn")):
            j.loc[lost, c] = j.loc[lost, k]
    else:
        if s.duplicated(kc).any() or m.duplicated(kc).any():
            # the same issuer, date and value twice (two tranches): pair them in row order
            s["n"] = s.groupby(kc, dropna=False).cumcount()
            m["n"] = m.groupby(kc, dropna=False).cumcount()
            kc, keep = kc + ["n"], keep + ["n"]
        j = m.merge(s[keep].rename(columns={"maturity_date": "corrected_maturity_date"}), on=kc, how="left",
                    indicator=True)
        lost = j[j["_merge"].ne("both")]
        if len(lost):
            raise ValueError(f"Corrected VBMA sheet: {len(lost)} public row(s) of the history file not found "
                             f"(issuer + issue date + value), e.g. rows {list(lost['row'][:5])}")
        if len(j) != len(m):
            raise ValueError("Corrected VBMA sheet: a public row of the history file is found more than once")
    vb, sd = j["maturity_date"], j["corrected_maturity_date"]
    j["change"] = "same"
    j.loc[sd.isna() & vb.notna(), "change"] = "blank"
    j.loc[sd.notna() & vb.notna() & (sd < vb), "change"] = "earlier"
    j.loc[sd.notna() & vb.notna() & (sd > vb), "change"] = "later"
    j.loc[sd.notna() & vb.isna(), "change"] = "earlier"      # a date where the history file has none
    j.loc[j["row"].eq(-1), "change"] = "unmatched"           # partial sheet: row not in the history file
    out = j.rename(columns={"maturity_date": "vbma_maturity_date", "active": "corrected_active"})
    for c in ("issue_date", "vbma_maturity_date", "corrected_maturity_date"):
        out[c] = out[c].dt.strftime("%Y-%m-%d")
    out["row"] = out["row"].astype("int64")
    return out[COLUMNS].sort_values("row", kind="stable").reset_index(drop=True)


def combine(original, parts):
    """parts: [(file name, changes(...))]. -> one row per public row of the history file (COLUMNS + 'source', the
    file(s) the change comes from). A row a file leaves 'same' takes another file's change; two files giving the
    same row different changes or dates -> ValueError."""
    base = public_rows(original)
    out = pd.DataFrame({"row": base["row"].astype("int64"), "code": base["code"], "issuer": base["issuer"],
                        "issue_date": base["issue_date"].dt.strftime("%Y-%m-%d"), "value_bn": base["value_bn"],
                        "vbma_maturity_date": base["maturity_date"].dt.strftime("%Y-%m-%d"),
                        "corrected_maturity_date": base["maturity_date"].dt.strftime("%Y-%m-%d"),
                        "corrected_active": pd.NA, "change": "same", "source": ""}).set_index("row", drop=False)
    for name, ch in parts:
        for r in ch.to_dict("records"):
            if r["change"] in ("same", "unmatched"):
                continue
            cur = out.loc[r["row"]]
            if cur["change"] != "same" and (cur["change"], cur["corrected_maturity_date"]) != (r["change"], r["corrected_maturity_date"]):
                raise ValueError(f"The corrected files disagree on original row {r['row']} ({r['code']}): {cur['source']} says "
                                 f"{cur['change']} {cur['corrected_maturity_date']}, {name} says {r['change']} "
                                 f"{r['corrected_maturity_date']}")
            src = name if cur["change"] == "same" else f"{cur['source']}; {name}"
            out.loc[r["row"], ["corrected_maturity_date", "corrected_active", "change", "source"]] = [
                r["corrected_maturity_date"], r["corrected_active"], r["change"], src]
    return out.reset_index(drop=True)[[*COLUMNS, "source"]]
