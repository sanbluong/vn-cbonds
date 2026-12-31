"""VBMA history file 'thi_truong_tpdn' (Excel, one sheet, one row per issue; received 2026-12-20).

Pure: takes the sheet as read by the caller (a DataFrame, header row as read, every cell as it is) and returns
the rows with English column names, the method kept as written. The file holds private, public and
international issues; the public-bond part keeps method == CÔNG CHÚNG (`public_rows`).
Seen 2026-12-20: 7,276 rows (RIÊNG LẺ 6,988, CÔNG CHÚNG 271, QUỐC TẾ 17), issues up to 2026-11-26.
"""
HEADER = {
    "TÊN DOANH NGHIỆP": "issuer", "NHÓM NGÀNH": "sector", "GTPH (TỶ ĐỒNG)": "value_bn", "MÃ TRÁI PHIẾU": "code",
    "LOẠI TRÁI PHIẾU": "bond_kind", "CÁCH THỨC PHÁT HÀNH": "method", "LÃI SUẤT (%/NĂM)": "rate",
    "KỲ TRẢ LÃI (…THÁNG/LẦN)": "coupon_months", "NGÀY PHÁT HÀNH": "issue_date", "KỲ HẠN (NĂM)": "term_years",
    "NGÀY ĐÁO HẠN": "maturity_date", "TÀI SẢN ĐẢM BẢO": "collateral", "ĐẠI LÝ LƯU KÝ": "custodian",
}
COLUMNS = list(HEADER.values())
PUBLIC = "CÔNG CHÚNG"


def standard(sheet):
    """Sheet -> DataFrame with COLUMNS (+ 'row' = 1-based row number in the sheet, header = 1). Raises
    ValueError when a column is missing or an unknown one appears, so a new layout never passes silently."""
    import pandas as pd
    names = {str(c).strip(): c for c in sheet.columns}
    missing = [h for h in HEADER if h not in names]
    extra = [n for n in names if n not in HEADER]
    if missing or extra:
        raise ValueError(f"VBMA file columns changed: missing {missing}, unknown {extra}")
    df = sheet.rename(columns={names[h]: c for h, c in HEADER.items()})[COLUMNS].copy()
    df.insert(0, "row", range(2, len(df) + 2))
    df["method"] = df["method"].astype("string").str.strip().str.upper()
    df["code"] = df["code"].astype("string").str.strip()
    for c in ("issue_date", "maturity_date"):
        df[c] = pd.to_datetime(df[c], errors="coerce")
    for c in ("value_bn", "term_years"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def public_rows(df):
    return df[df["method"].eq(PUBLIC)].reset_index(drop=True)
