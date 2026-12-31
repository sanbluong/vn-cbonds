"""The update command with a made-up data/staging/ and fake pulls: the old tables come back whole after any failure."""
import os

import pandas as pd
import pytest

from src import paths as P
from src import pipeline
from src import cli
from src.io import manifest, staging_backup
from src.steps import update as U

FILES = ("bond_list.csv", "news_other.csv", "release.csv")
OLD_TIME = 1_780_000_000


@pytest.fixture
def staging(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "STAGING", str(tmp_path / "staging"))
    monkeypatch.setattr(P, "STAGING_BACKUP", str(tmp_path / "copy" / "_staging_backup"))
    os.makedirs(P.STAGING)
    os.makedirs(tmp_path / "copy")
    for name in FILES:
        path = tmp_path / "staging" / name
        path.write_text(f"old {name}", encoding="utf-8")
        os.utime(path, (OLD_TIME, OLD_TIME))
    monkeypatch.setattr(U, "cbonds_window", lambda: [])
    monkeypatch.setattr(U, "public_pulls", lambda: [["vsdc"], ["vbma", "--since=2026-11"]])
    return tmp_path / "staging"


def fake_pull(monkeypatch, staging, fail_at=None, how=lambda: 1):
    """run_module stands for `python -m ... pull_hnx <list>`: it rewrites tables, then fails at one list."""
    calls = []

    def run(module, args):
        calls.append(args[0])
        for name in FILES:
            (staging / name).write_text(f"new, {args[0]}", encoding="utf-8")
        (staging / "table_9.csv").write_text("a table HNX added", encoding="utf-8")
        return how() if args[0] == fail_at else 0
    monkeypatch.setattr(pipeline, "run_module", run)
    return calls


def no_copy_left():
    return os.listdir(os.path.dirname(P.STAGING_BACKUP)) == []


def is_old(staging):
    return sorted(os.listdir(staging)) == sorted(FILES) and all(
        (staging / n).read_text(encoding="utf-8") == f"old {n}" and os.path.getmtime(staging / n) == OLD_TIME for n in FILES)


def test_four_lists_in_order_then_the_copy_is_dropped(staging, monkeypatch):
    calls = fake_pull(monkeypatch, staging)
    U.pull_hnx()
    assert calls == ["company_list", "news_list", "cbonds", "bond_list"]
    assert (staging / "release.csv").read_text(encoding="utf-8") == "new, bond_list" and no_copy_left()


def test_a_failed_list_puts_every_table_back(staging, monkeypatch):
    calls = fake_pull(monkeypatch, staging, fail_at="news_list")
    with pytest.raises(SystemExit, match="news_list was not pulled"):
        U.pull_hnx()
    assert calls == ["company_list", "news_list"] and is_old(staging) and no_copy_left()


def test_ctrl_c_puts_every_table_back(staging, monkeypatch):
    def interrupt():
        raise KeyboardInterrupt
    fake_pull(monkeypatch, staging, fail_at="cbonds", how=interrupt)
    with pytest.raises(KeyboardInterrupt):
        U.pull_hnx()
    assert is_old(staging)


# ---------------------------------------------------------------- the PC went off
def bond_list_ended(monkeypatch, when):
    m = pd.DataFrame({"script": ["bond_list"], "kind": ["run_end"], "status": ["ok"], "fetched_at_utc": [when]})
    monkeypatch.setattr(manifest, "read_manifest", lambda path=None: m)


@pytest.mark.parametrize("bond_list, kept", [("2020-01-01T00:00:00.000Z", False), ("2099-01-01T00:00:00.000Z", True)])
def test_the_next_run_puts_a_cut_off_fetch_right(staging, monkeypatch, bond_list, kept):
    staging_backup.backup_staging()
    (staging / "release.csv").write_text("half", encoding="utf-8")
    bond_list_ended(monkeypatch, bond_list)
    assert ("are kept" in staging_backup.recover_staging()) == kept
    assert is_old(staging) != kept and no_copy_left()
    assert staging_backup.recover_staging() == ""


def test_a_half_made_copy_is_never_used(staging):
    part = P.STAGING_BACKUP + ".part"
    os.makedirs(os.path.join(part, "staging"))              # the PC went off while copying: nothing fetched yet
    assert staging_backup.recover_staging() == "" and is_old(staging) and not os.path.exists(part)


def test_an_interrupted_restore_can_be_run_again(staging, monkeypatch):
    staging_backup.backup_staging()
    for name in FILES:
        (staging / name).write_text("new", encoding="utf-8")
    real, done = os.replace, []

    def once(a, b):
        if done:
            raise OSError("power cut")
        done.append(b)
        real(a, b)
    monkeypatch.setattr(os, "replace", once)
    with pytest.raises(OSError):
        staging_backup.restore_staging()
    monkeypatch.setattr(os, "replace", real)
    staging_backup.restore_staging()
    assert is_old(staging)


# ---------------------------------------------------------------- the other sources and the command
def test_a_failed_vsdc_goes_on_with_the_last_good_copy(staging, monkeypatch, capsys):
    calls = fake_pull(monkeypatch, staging, fail_at="vsdc")
    U.pull_public()
    assert calls == ["vsdc", "vbma"] and "WARNING: VSDC was not pulled" in capsys.readouterr().out


@pytest.fixture
def command(monkeypatch):
    """update.main() with every part replaced; returns the parts it ran."""
    ran = []
    for name in ("check_code", "show_plan", "pull_hnx", "pull_public", "check_data", "report"):
        monkeypatch.setattr(U, name, lambda name=name: ran.append(name))
    monkeypatch.setattr(staging_backup, "recover_staging", lambda: ran.append("recover"))
    monkeypatch.setattr(pipeline, "rebuild", lambda force: ran.append("rebuild"))
    return ran


def test_the_order_of_an_update(command, monkeypatch):
    monkeypatch.setattr("sys.argv", ["update"])
    monkeypatch.setattr(cli, "ask_yes", lambda q: command.append("ask") or True)
    U.main()
    assert command == ["recover", "check_code", "show_plan", "ask", "pull_hnx", "pull_public", "rebuild", "check_data", "report"]


def test_dry_run_and_refusal_pull_nothing(command, monkeypatch):
    monkeypatch.setattr("sys.argv", ["update", "--dry"])
    U.main()
    monkeypatch.setattr("sys.argv", ["update"])
    monkeypatch.setattr(cli, "ask_yes", lambda q: False)
    with pytest.raises(SystemExit, match="no request was sent"):
        U.main()
    assert not {"pull_hnx", "pull_public", "rebuild"} & set(command)


def test_failed_tests_stop_before_any_request(monkeypatch):
    monkeypatch.setattr(U.subprocess, "call", lambda *a, **k: 1)
    with pytest.raises(SystemExit, match="before any request"):
        U.check_code()


@pytest.mark.parametrize("days, want", [(20, []), (149, []), (200, ["--days=230"])])
def test_cbonds_window_reaches_the_last_fetch(monkeypatch, days, want):
    import datetime as dt
    monkeypatch.setattr(manifest, "snapshot_date", lambda script: dt.date.today() - dt.timedelta(days=days))
    assert U.cbonds_window() == want


def test_wrong_argument_exits_2():
    with pytest.raises(SystemExit) as e:
        U.parse_args(["--dyr"])
    assert e.value.code == 2
