"""Reading and writing the project's CSV tables.

Three read flavours exist in the pipeline and give different results for blank cells, so each
call site keeps the one it always used:
    read_csv(path)        text, blanks as ''   (na=True: blanks as NaN), UTF-8 with BOM
    read_csv_nan(path)    text, blanks as NaN, UTF-8 with BOM
    read_csv_plain(path)  text, blanks as NaN, pandas' default encoding handling
Every output file is written through write_csv / write_parquet / write_text: to a temporary file first,
then swapped in.
"""
import os
import sys

import pandas as pd

from src import paths


def read_csv(path, na=False, **kw):
    """Read a project CSV: every column as text, UTF-8 with BOM. na=False keeps '' for blanks."""
    return pd.read_csv(path, dtype=str, keep_default_na=na, encoding="utf-8-sig", **kw)


def read_csv_nan(path):
    """Every column as text, blanks as NaN, UTF-8 with BOM."""
    return pd.read_csv(path, dtype=str, encoding="utf-8-sig")


def read_csv_plain(path):
    """Every column as text, blanks as NaN, no explicit encoding."""
    return pd.read_csv(path, dtype=str)


def _replace(path, write):
    """write(tmp) to a temporary file beside `path`, then swap it in: a run that stops half-way never
    leaves a half-written file (which would look up to date, being newer than its inputs)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.part"
    try:
        write(tmp)
        os.replace(tmp, path)
    except BaseException as e:
        if os.path.exists(tmp):
            os.remove(tmp)
        if isinstance(e, PermissionError):
            sys.exit(f"Cannot write {paths.rel(path)}: close it in Excel and run again.")
        raise


def write_csv(df, path, quiet=False):
    """Write a project CSV (UTF-8 with BOM so Excel shows Vietnamese), creating the folder."""
    _replace(path, lambda tmp: df.to_csv(tmp, index=False, encoding="utf-8-sig"))
    if not quiet:
        print(f"-> {paths.rel(path)} ({len(df)} rows)")


def write_parquet(df, path):
    _replace(path, lambda tmp: df.to_parquet(tmp, index=False))


def write_text(path, text):
    """Write a text file (UTF-8, platform line ends, as open(path, 'w') does)."""
    def write(tmp):
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
    _replace(path, write)
