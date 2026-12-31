"""Fetch runs in raw/manifest.csv: run id on every row, a run_end row, and which run is the last complete one.

Every manifest here is a temporary one (RawStore(root=tmp_path)); the real raw/ and data/ are checked unchanged.
"""
import json
import socket
import sys
import types

import pytest
import requests

from src.io import manifest as M
from src.io import rawstore
from src.io.rawstore import RUN_END, RawStore
from test_pull_dry_run import files_state


# ---------------------------------------------------------------- scenarios written straight into a manifest
def fake_run(store, script, rid, pages, end="ok", renew_at=None, day="2026-12-20"):
    """Log one fetch run: page load, `pages` POST pages (a token renewal GET before page `renew_at`), run_end."""
    t = {"fetched_at_utc": f"{day}T03:00:00.000Z", "fetched_at_local": f"{day}T10:00:00+07:00"}
    store.log(script=script, kind="page", method="GET", url="https://x/list", status="200", set_name=rid, **t)
    for i in range(pages):
        if renew_at == i:
            store.log(script=script, kind="page", method="GET", url="https://x/list", status="200", set_name=rid, **t)
        store.log(script=script, kind="page", method="POST", url="https://x/api", status="200",
                  path=f"raw/pages/{rid}/{i}.html", set_name=rid, **t)
    if end:
        store.log(script=script, kind=RUN_END, status=end, set_name=rid, resp_headers='{"outputs": {}}', **t)


def legacy_run(store, script, tag, pages, day):
    t = {"fetched_at_utc": f"{day}T03:00:00.000Z", "fetched_at_local": f"{day}T10:00:00+07:00"}
    store.log(script=script, kind="page", method="GET", url="https://x/list", status="200", **t)
    for i in range(pages):
        store.log(script=script, kind="page", method="POST", url="https://x/api", status="200",
                  path=f"raw/pages/{tag}/{i}.html", **t)


@pytest.fixture
def store(tmp_path):
    return RawStore(root=str(tmp_path))


def last(store, script="bond_list"):
    return M.last_fetch_run(script, store.manifest.path)


def test_ok_failed_ok_takes_the_last_ok(store):
    fake_run(store, "bond_list", "A", 3)
    fake_run(store, "bond_list", "B", 2, end="failed")
    fake_run(store, "bond_list", "C", 4)
    pages, _ = last(store)
    assert pages == [f"raw/pages/C/{i}.html" for i in range(4)]


def test_killed_run_without_run_end_is_never_taken_nor_mixed_in(store):
    fake_run(store, "bond_list", "A", 3)
    fake_run(store, "bond_list", "B", 2, end=None)          # killed: no run_end
    fake_run(store, "bond_list", "C", 4)
    assert last(store)[0] == [f"raw/pages/C/{i}.html" for i in range(4)]


def test_token_renewal_inside_a_run_keeps_the_whole_run(store):
    fake_run(store, "bond_list", "A", 3)
    fake_run(store, "bond_list", "C", 5, renew_at=2)
    assert last(store)[0] == [f"raw/pages/C/{i}.html" for i in range(5)]


def test_failed_last_run_leaves_the_previous_complete_one(store):
    fake_run(store, "bond_list", "A", 3, day="2026-12-20")
    fake_run(store, "bond_list", "B", 1, end="failed", day="2026-12-21")
    assert last(store) == ([f"raw/pages/A/{i}.html" for i in range(3)], "2026-12-20")


def test_no_complete_run_of_the_new_protocol_gives_none(store):
    legacy_run(store, "bond_list", "old", 3, "2026-12-07")
    fake_run(store, "bond_list", "B", 2, end=None)           # first new run killed: not the older run either
    assert last(store) == (None, None)
    fake_run(store, "bond_list", "C", 1, end="failed")
    assert last(store) == (None, None)


def test_legacy_rows_only_use_the_last_page_load(store):
    legacy_run(store, "bond_list", "old1", 2, "2026-12-01")
    legacy_run(store, "bond_list", "old2", 3, "2026-12-07")
    assert last(store) == ([f"raw/pages/old2/{i}.html" for i in range(3)], "2026-12-07")


def test_other_scripts_do_not_count(store):
    legacy_run(store, "bond_list", "old", 2, "2026-12-07")
    store.log(script="other", kind="attachment", method="GET", url="https://f/1.zip", status="200",
              set_name="rate")                               # not a run id of a fetch
    fake_run(store, "cbonds", "X", 4)
    assert last(store) == ([f"raw/pages/old/{i}.html" for i in range(2)], "2026-12-07")
    assert last(store, "cbonds")[0] == [f"raw/pages/X/{i}.html" for i in range(4)]
    assert last(store, "news_list") == (None, None)


def test_snapshot_date_is_the_date_of_the_last_complete_run(store):
    fake_run(store, "bond_list", "A", 2, day="2026-12-20")
    fake_run(store, "bond_list", "B", 2, end="failed", day="2026-12-22")
    assert str(M.snapshot_date("bond_list", store.manifest.path)) == "2026-12-20"


def test_missing_manifest(tmp_path):
    assert M.last_fetch_run("bond_list", str(tmp_path / "none.csv")) == (None, None)


# ---------------------------------------------------------------- pull_hnx.main end to end (fake scraper, no network)
class FakeResponse:
    def __init__(self, url, n):
        self.content = f"<html>{url} {n}</html>".encode()
        self.headers = {"Content-Type": "text/html"}
        self.url, self.status_code, self.history, self.request = url, 200, [], None


@pytest.fixture
def fake_fetch(monkeypatch, tmp_path):
    """pull_hnx.main with: a fake bond_list scraper, responses made up in memory, the raw store and the staging file
    in tmp_path, sockets blocked. Returns (run(behaviour), store path, staging file)."""
    from src.steps import pull_hnx
    pull_hnx.paths.ensure_dirs()          # a new clone has no data folders yet; the step makes them

    def blocked(*a, **k):
        raise AssertionError("a network connection was attempted")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    calls = []
    monkeypatch.setattr(requests.Session, "request",
                        lambda self, method, url, **kw: calls.append(url) or FakeResponse(url, len(calls)))
    original = rawstore.RawStore
    monkeypatch.setattr(rawstore, "RawStore", lambda: original(root=str(tmp_path)))
    (tmp_path / "staging").mkdir()
    staging = tmp_path / "staging" / "bond_list.csv"
    monkeypatch.setattr(pull_hnx, "staging_files", lambda name: [str(staging)])
    monkeypatch.setattr(pull_hnx.paths, "STAGING", str(tmp_path / "staging"))
    (tmp_path / "staging" / "untouched.csv").write_text("x\n1\n", encoding="utf-8-sig")

    def run(behaviour):
        def main(session, argv):
            session.get("https://x/list")                    # page load
            session.post("https://x/api", data={"page": 1})
            session.get("https://x/list")                    # token renewal
            session.post("https://x/api", data={"page": 2})
            if behaviour == "fail_before_write":
                raise SystemExit("Only 2 of the 3 rows the page reports were fetched")
            staging.write_text("Mã TP\nA\nB\n", encoding="utf-8-sig")
            if behaviour == "new_table":                      # a table HNX added: a name no list knows
                (staging.parent / "table_12.csv").write_text("a\n1\n2\n3\n", encoding="utf-8-sig")
            if behaviour == "ctrl_c":
                raise KeyboardInterrupt
        monkeypatch.setitem(sys.modules, "src.io.web_bond_list", types.SimpleNamespace(main=main))
        monkeypatch.setattr(sys, "argv", ["pull-hnx", "bond_list"])
        pull_hnx.main()
    return run, str(tmp_path / "raw" / "manifest.csv"), staging


def rows_of(path):
    return M.read_manifest(path).to_dict("records")


def test_fetch_writes_run_id_and_run_end(fake_fetch):
    before = files_state()
    run, manifest, staging = fake_fetch
    run("ok")
    rows = rows_of(manifest)
    end = rows[-1]
    assert [r["kind"] for r in rows] == ["page"] * 4 + [RUN_END]
    assert {r["set_name"] for r in rows} == {end["set_name"]} and len(end["set_name"]) == 32
    assert end["status"] == "ok" and end["error"] == "" and end["path"] == "" and end["sha256"] == ""
    out = json.loads(end["resp_headers"])["outputs"]
    (info,) = out.values()
    assert info["rows"] == 2 and info["sha256"] == rawstore.sha256_file(str(staging))
    pages, _ = M.last_fetch_run("bond_list", manifest)
    assert len(pages) == 2
    assert files_state() == before                           # the real raw/, data/ untouched


def test_failed_fetch_is_recorded_and_not_taken(fake_fetch):
    run, manifest, _ = fake_fetch
    run("ok")
    first, _ = M.last_fetch_run("bond_list", manifest)
    with pytest.raises(SystemExit, match="Only 2"):
        run("fail_before_write")
    end = rows_of(manifest)[-1]
    assert end["kind"] == RUN_END and end["status"] == "failed" and "Only 2" in end["error"]
    assert json.loads(end["resp_headers"]) == {"outputs": {}}
    assert M.last_fetch_run("bond_list", manifest)[0] == first          # still the first, complete run


def test_ctrl_c_is_recorded_as_failed(fake_fetch):
    run, manifest, _ = fake_fetch
    with pytest.raises(KeyboardInterrupt):
        run("ctrl_c")
    end = rows_of(manifest)[-1]
    assert end["status"] == "failed" and end["error"].startswith("KeyboardInterrupt")
    assert list(json.loads(end["resp_headers"])["outputs"].values())[0]["rows"] == 2   # what it did write is listed
    assert M.last_fetch_run("bond_list", manifest) == (None, None)


def test_run_status():
    from src.steps.pull_hnx import run_status
    assert run_status(None) == ("ok", "")
    assert run_status(SystemExit(0)) == ("ok", "")
    assert run_status(SystemExit("Only 3 of 5"))[0] == "failed"
    assert run_status(ValueError("x")) == ("failed", "ValueError: x")


def test_a_table_no_list_knows_is_listed_too(fake_fetch):
    run, manifest, staging = fake_fetch
    run("new_table")
    out = json.loads(rows_of(manifest)[-1]["resp_headers"])["outputs"]
    names = sorted(k.rsplit("/", 1)[-1] for k in out)
    assert names == ["bond_list.csv", "table_12.csv"]              # untouched.csv was not written: not listed
    assert [v["rows"] for k, v in sorted(out.items(), key=lambda kv: kv[0].rsplit("/", 1)[-1])] == [2, 3]
