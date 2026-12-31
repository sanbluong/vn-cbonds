"""Pure helpers: src/text.py, cli.py, dates.py."""
import datetime as dt

from src import cli, dates, text


def test_fold_keeps_positions_and_strips_accents():
    s = "Đồng ý LÃI SUẤT thực tế"
    f = text.fold(s)
    assert f == "dong y lai suat thuc te"
    assert len(f) == len(s)


def test_norm_code():
    assert text.norm_code(" cii 124\t03 ") == "CII12403"


def test_name_key():
    assert text.name_key("  CTCP   Vinhomes ") == "ctcp vinhomes"


def test_arg_and_flag():
    argv = ["ledger", "--asof", "2026-12-07", "--limit", "5", "--dry"]
    assert cli.arg("--asof", argv=argv) == "2026-12-07"
    assert cli.arg("--limit", cast=int, argv=argv) == 5
    assert cli.arg("--missing", "x", argv=argv) == "x"
    assert cli.flag("--dry", argv=argv) and not cli.flag("--full", argv=argv)


def test_dates():
    assert dates.to_date("07-12-2026") == dt.date(2026, 12, 7)
    assert dates.to_date("2026-12-07", "%Y-%m-%d") == dt.date(2026, 12, 7)
    assert dates.to_date("bad") is None
    assert dates.iso_from_dmy("07-12-2026") == "2026-12-07"
    assert dates.iso_from_dmy("") == ""


def test_every_hnx_column_has_one_english_name_per_table():
    """A real table keeps its columns apart after the translation, and an unknown column keeps its name."""
    import pandas as pd
    import pytest

    from src.transform.hnx_columns import ENGLISH, hnx_names, in_english
    assert all(name.isascii() and name == name.lower() and " " not in name for name in ENGLISH.values())
    assert list(in_english(pd.DataFrame(columns=["Mã TP", "Ngày đăng tin", "Cột mới"]))) == ["bond_code", "posted_date", "Cột mới"]
    assert hnx_names("exercise_date") == ["Ngày thực hiện quyền"]
    with pytest.raises(ValueError, match="attachment"):
        in_english(pd.DataFrame(columns=["Tài liệu đính kèm", "Văn bản đính kèm"]))
