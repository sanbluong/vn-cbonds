"""Small table helpers shared by several transforms."""
import io

import pandas as pd

from src.text import name_key


def as_text(df, na=False):
    """The table as it reads back from CSV (all text), so that it compares cell by cell. Blanks = '' (na=True: NaN)."""
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    buf.seek(0)
    return pd.read_csv(buf, dtype=str, keep_default_na=na)


def sectors(comp):
    """company_list -> {issuer name (name_key, without the ticker): sector}."""
    nm = comp["company_name"].str.split(" - ", n=1).str[-1].map(name_key)
    return dict(zip(nm, comp["sector"]))
