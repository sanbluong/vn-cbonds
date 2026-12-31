"""Imports without side effects, and files written whole or not at all."""
import os
import subprocess
import sys

import pandas as pd

from conftest import ROOT


def test_web_modules_have_no_import_side_effects():
    """Importing a scraper must not inject SSL settings nor build a session."""
    code = ("import sys; sys.path.insert(0, '.'); import ssl; before = ssl.SSLContext; "
            "import src.io.web_bond_list, src.io.web_company_list, src.io.web_cbonds as c, src.io.web_news_list as n; "
            "print(ssl.SSLContext is before, c.s is None and n.s is None)")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["True", "True"]


def test_write_is_all_or_nothing(tmp_path):
    from src.io.tables import read_csv, write_csv, write_text
    p = str(tmp_path / "t.csv")
    write_csv(pd.DataFrame({"a": ["1", "2"]}), p, quiet=True)

    class Broken(pd.DataFrame):
        def to_csv(self, *a, **k):
            open(a[0], "w").write("half")
            raise OSError("disk full")
    try:
        write_csv(Broken({"a": ["9"]}), p, quiet=True)
    except OSError:
        pass
    assert read_csv(p)["a"].tolist() == ["1", "2"]           # old file intact
    assert os.listdir(tmp_path) == ["t.csv"]                  # no temporary file left
    write_text(str(tmp_path / "x.txt"), "a\nb")
    assert open(tmp_path / "x.txt", encoding="utf-8").read() == "a\nb"
