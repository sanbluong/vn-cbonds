"""One row per public bond (columns: PUBLIC_MASTER_COLUMNS in src/paths.py) from the VSDC staging
tables, the VBMA history file rows and the match.

Decided 2026-12-20: wherever VSDC and VBMA disagree, take VSDC. VBMA only fills what VSDC lacks: the sector, the
issuer's own code, the bonds VSDC does not list (mostly before 2021), and the rate when the VSDC text has no
'% number'. A pair that is not used (an unconfirmed loose match) gives two rows, one per side.
Values in VND. issued_value: VSDC first registration x face value; when the page has no registration history
(registration_status = absent) the registered total x face value, said in value_source; VBMA-only rows: the
VBMA value (bn VND x 1e9). registered_*: what VSDC registers now (after repurchases and conversions); blank for
VBMA-only rows, never zero. Paired rows keep both values: value_ratio = issued_value / vbma_value and
value_check = same (within VALUE_TOLERANCE) / differs; a confirmed pair is never adjusted to one value.
"""
import pandas as pd

RATE_NUMBER = r"\d\s*%"
VALUE_TOLERANCE = 0.02      # value_check: 'same' when VSDC and VBMA values are within 2 %


def _date(s, dayfirst):
    return pd.to_datetime(s, dayfirst=dayfirst, errors="coerce", format="%d/%m/%Y" if dayfirst else None)


def vsdc_side(lst, det):
    """VSDC list + detail -> one row per code with typed fields (prefix-free names)."""
    d = lst.merge(det.drop(columns=["issuer", "issue_date", "maturity_date", "isin"], errors="ignore"),
                  on="vsdc_code", how="left", validate="one_to_one", suffixes=("", "_detail"))
    num = lambda c: pd.to_numeric(d[c].replace("", None), errors="coerce")
    face, first, registered = num("face_value"), num("first_quantity"), num("registered_quantity")
    issued_q = first.where(d["registration_status"].ne("absent"), registered)
    return pd.DataFrame({
        "vsdc_code": d["vsdc_code"], "isin": d["isin"], "issuer": d["issuer"],
        "issue_date": _date(d["issue_date"], True), "maturity_date": _date(d["maturity_date"], True),
        "term": d["term"], "face_value": face, "issued_quantity": issued_q, "issued_value": issued_q * face,
        "registered_quantity": registered, "registered_value": registered * face,
        "registration_status": d["registration_status"], "vsdc_status": d["status"],
        "value_source": d["registration_status"].map(lambda s: "vsdc_registered" if s == "absent"
                                                     else "vsdc_first_registration"),
        "rate_text": d["rate_text"], "coupon_text": d["coupon_text"], "bond_name": d["bond_name"]})


def vbma_side(vb):
    """VBMA history-file rows (standard columns) -> typed fields."""
    return pd.DataFrame({
        "vbma_row": pd.to_numeric(vb["row"]).astype("Int64"), "vbma_code": vb["code"], "vbma_issuer": vb["issuer"],
        "sector": vb["sector"], "vbma_issue_date": pd.to_datetime(vb["issue_date"], errors="coerce"),
        "vbma_maturity_date": pd.to_datetime(vb["maturity_date"], errors="coerce"),
        "vbma_value": pd.to_numeric(vb["value_bn"], errors="coerce") * 1e9, "vbma_rate": vb["rate"],
        "bond_kind": vb["bond_kind"], "collateral": vb["collateral"], "vbma_term_years": vb["term_years"]})


def master(vsdc, vbma, links, columns):
    """vsdc = vsdc_side(), vbma = vbma_side(), links = match.match() -> DataFrame with `columns`."""
    lk = links.copy()
    alone = lk[~lk["used"] & lk["vsdc_code"].notna() & lk["vbma_row"].notna()]    # unconfirmed loose pairs
    lk = pd.concat([lk[lk["used"] | lk["vsdc_code"].isna() | lk["vbma_row"].isna()],
                    alone.assign(vbma_row=pd.NA, vbma_code=None),
                    alone.assign(vsdc_code=None)], ignore_index=True)
    lk.loc[~lk["used"], ["match_tier"]] = lk.loc[~lk["used"], "match_tier"].map(
        lambda t: f"{t}_unconfirmed" if t else "")
    lk["vbma_row"] = lk["vbma_row"].astype("Int64")
    m = lk[["vsdc_code", "vbma_row", "match_tier"]].merge(vsdc, on="vsdc_code", how="left") \
        .merge(vbma, on="vbma_row", how="left")
    has_v, has_b = m["vsdc_code"].notna(), m["vbma_row"].notna()
    m["source"] = (has_v.map({True: "vsdc", False: ""}) + "+" + has_b.map({True: "vbma", False: ""})).str.strip("+")
    # bond key: the VSDC code, else the VBMA code; a VBMA row without a code, or whose code is used by another
    # row, gets 'VBMA_ROW_<row>' / '<code>#<row>' so that every row has its own key
    row = [str(int(x)) if pd.notna(x) else "" for x in m["vbma_row"]]
    vb = [str(x).strip() if pd.notna(x) else "" for x in m["vbma_code"]]
    key = [v if pd.notna(v) else (b or f"VBMA_ROW_{r}") for v, b, r in zip(m["vsdc_code"], vb, row)]
    seen = pd.Series(key).duplicated(keep=False).tolist()
    m["code"] = [f"{k}#{r}" if d and pd.isna(v) else k for k, d, v, r in zip(key, seen, m["vsdc_code"], row)]
    m["issuer"] = m["issuer"].fillna(m["vbma_issuer"])
    m["issue_date"] = m["issue_date"].fillna(m["vbma_issue_date"])
    m["maturity_date"] = m["maturity_date"].fillna(m["vbma_maturity_date"])
    m["issued_value"] = m["issued_value"].where(has_v, m["vbma_value"])
    m["value_source"] = m["value_source"].where(has_v, "vbma")
    vsdc_rate = m["rate_text"].fillna("").str.contains(RATE_NUMBER)
    m["rate_source"] = [("vsdc" if v else "vbma" if pd.notna(b) and str(b) != "" else "")
                        for v, b in zip(vsdc_rate, m["vbma_rate"])]
    m["rate_text"] = m["rate_text"].where(vsdc_rate, m["vbma_rate"].astype("string"))
    m["issue_date_diff_days"] = (m["issue_date"] - m["vbma_issue_date"]).dt.days.where(has_v & has_b)
    # paired rows: VSDC issued value / VBMA value; each source's value is kept as it is (decided 2026-12-20)
    ratio = (m["issued_value"] / m["vbma_value"]).where(has_v & has_b & m["vbma_value"].gt(0))
    m["value_ratio"] = ratio.round(4)
    m["value_check"] = ["" if pd.isna(r) else "same" if abs(r - 1) <= VALUE_TOLERANCE else "differs" for r in ratio]
    for c in ("issue_date", "maturity_date", "vbma_issue_date"):
        m[c] = m[c].dt.strftime("%Y-%m-%d")
    for c in ("face_value", "issued_quantity", "issued_value", "registered_quantity", "registered_value",
              "vbma_value", "issue_date_diff_days"):
        m[c] = m[c].round().astype("Int64")
    out = m.reindex(columns=columns)
    return out.sort_values(["issue_date", "code", "vbma_row"], kind="stable", na_position="last") \
        .reset_index(drop=True)
