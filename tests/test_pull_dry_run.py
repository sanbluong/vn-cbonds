"""`pull-hnx --dry` and the argument checks of `pull-hnx`: no network connection, no file changed.

Every test runs with the network blocked (socket connect and requests both raise), and the dry runs also
compare the state (path, size, mtime) of every file under raw/ and data/ before and after.
"""
import os
import socket
import sys

import pytest
import requests

from conftest import ROOT
from src.steps import pull_hnx


class NetworkUsed(Exception):
    pass


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*a, **k):
        raise NetworkUsed("a network connection was attempted")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(requests.Session, "request", blocked)


def files_state():
    out = {}
    for top in ("raw", "data"):
        for dirpath, dirs, names in os.walk(os.path.join(ROOT, top)):
            out[dirpath] = "dir"
            for nm in names:
                st = os.stat(os.path.join(dirpath, nm))
                out[os.path.join(dirpath, nm)] = (st.st_size, st.st_mtime_ns)
    return out


def run_fetch(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["pull-hnx", *args])
    pull_hnx.main()


def test_the_guard_blocks_requests():
    with pytest.raises(NetworkUsed):
        requests.get("https://cbonds.hnx.vn")


@pytest.mark.parametrize("args", [
    ("bond_list", "--dry"), ("company_list", "--dry"), ("news_list", "--dry"), ("cbonds", "--dry"),
    ("cbonds", "--full", "--dry"), ("cbonds", "--dry", "--days=30"),
])
def test_dry_run_sends_nothing_and_writes_nothing(monkeypatch, capsys, args):
    before = files_state()
    run_fetch(monkeypatch, *args)
    assert files_state() == before
    out = capsys.readouterr().out
    assert out.startswith("DRY RUN: pull-hnx " + args[0])
    assert "no request is sent" in out and "data/staging/" in out


def test_dry_run_lists_the_files_and_modes(monkeypatch, capsys):
    run_fetch(monkeypatch, "news_list", "--dry")
    out = capsys.readouterr().out
    for t in ("news_periodic", "news_irregular", "news_other"):
        assert f"data/staging/{t}.csv" in out
    run_fetch(monkeypatch, "cbonds", "--days=30", "--dry")
    out = capsys.readouterr().out
    assert "last 30 days" in out and "data/staging/release.csv" in out and "pre_repurchase" not in out
    run_fetch(monkeypatch, "cbonds", "--dry")
    assert "last 180 days" in capsys.readouterr().out


@pytest.mark.parametrize("args, why", [
    ((), "which list"),
    (("bondlist",), "unknown list"),
    (("bond_list", "--ful"), "unknown argument '--ful'"),
    (("bond_list", "--full"), "for cbonds only"),
    (("news_list", "--days=30"), "for cbonds only"),
    (("news_list", "extra"), "unknown argument 'extra'"),
    (("cbonds", "--ful"), "unknown argument '--ful'"),
    (("cbonds", "--full=1"), "unknown argument '--full=1'"),
    (("cbonds", "--dry=1"), "unknown argument '--dry=1'"),
    (("cbonds", "--days=0"), "--days needs"),
    (("cbonds", "--days=-3"), "--days needs"),
    (("cbonds", "--days=abc"), "--days needs"),
    (("cbonds", "--days=1.5"), "--days needs"),
    (("cbonds", "--days="), "--days needs"),
    (("cbonds", "--days", "30"), "--days needs"),
    (("cbonds", "--full", "--days=30"), "no meaning"),
    (("cbonds", "--full", "--full"), "given twice"),
    (("cbonds", "--days=30", "--days=60"), "given twice"),
    (("cbonds", "--dry", "--dry"), "given twice"),
    (("bond_list", "--dry", "--ful"), "unknown argument"),
])
def test_bad_arguments_stop_before_anything(monkeypatch, args, why):
    before = files_state()
    with pytest.raises(SystemExit) as e:
        run_fetch(monkeypatch, *args)
    assert why in str(e.value) and "usage:" in str(e.value)
    assert files_state() == before


@pytest.mark.parametrize("args, want", [
    (("bond_list",), ("bond_list", [], False)),
    (("cbonds",), ("cbonds", [], False)),
    (("cbonds", "--full"), ("cbonds", ["--full"], False)),
    (("cbonds", "--days=7", "--dry"), ("cbonds", ["--days=7"], True)),
])
def test_good_arguments(args, want):
    assert pull_hnx.parse_args(list(args)) == want
