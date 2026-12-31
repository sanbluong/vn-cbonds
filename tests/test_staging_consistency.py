"""data/staging/ against the run_end rows of raw/manifest.csv (src/io/manifest.py check_staging, run by verify).

Every manifest and staging file here is a temporary one under tmp_path; the real raw/ and data/ are not read.
"""
import json

import pytest

from src.io import manifest as M
from src.io.rawstore import RUN_END, RawStore, sha256_bytes

BOND = "data/staging/bond_list.csv"
CO = "data/staging/company_list.csv"


@pytest.fixture
def env(tmp_path):
    store = RawStore(root=str(tmp_path))
    (tmp_path / "data" / "staging").mkdir(parents=True)

    def write(rel, text):
        data = text.encode("utf-8")
        (tmp_path / rel).write_bytes(data)
        return sha256_bytes(data)

    def run(script, rid, status, outputs):
        """One fetch run: a page row and its run_end row listing `outputs` ({path: sha256})."""
        store.log(script=script, kind="page", method="POST", url="https://x/api", status="200", set_name=rid)
        store.log(script=script, kind=RUN_END, status=status, set_name=rid, resp_headers=json.dumps(
            {"outputs": {p: {"sha256": s, "rows": 1} for p, s in outputs.items()}}))

    def check(scripts=("bond_list", "company_list")):
        findings, legacy = M.check_staging(store.manifest.path, str(tmp_path), scripts)
        return {f["path"]: (f["state"], f["run_id"]) for f in findings}, legacy
    return write, run, check


def test_files_match_the_last_ok_run(env):
    write, run, check = env
    run("bond_list", "A", "ok", {BOND: write(BOND, "v1")})
    run("bond_list", "B", "ok", {BOND: write(BOND, "v2")})
    assert check(("bond_list",)) == ({BOND: ("ok", "B")}, [])


def test_file_written_by_a_failed_run_after_the_last_ok(env):
    write, run, check = env
    run("bond_list", "A", "ok", {BOND: write(BOND, "v1")})
    run("bond_list", "B", "failed", {BOND: write(BOND, "half")})
    assert check(("bond_list",))[0] == {BOND: ("failed_run", "B")}


def test_file_changed_after_the_run_or_missing(env, tmp_path):
    write, run, check = env
    run("bond_list", "A", "ok", {BOND: write(BOND, "v1")})
    run("company_list", "C", "ok", {CO: write(CO, "c1")})
    write(BOND, "edited by hand")                   # or a run killed while writing: no run_end at all
    (tmp_path / CO).unlink()
    assert check()[0] == {BOND: ("changed", "A"), CO: ("missing", "C")}


def test_only_failed_runs_wrote_the_file(env):
    write, run, check = env
    run("bond_list", "B", "failed", {BOND: "0" * 64})
    write(BOND, "something")
    assert check(("bond_list",))[0] == {BOND: ("no_ok_run", "")}


def test_legacy_lists_are_skipped(env):
    write, run, check = env
    write(BOND, "old")                               # fetched before 2026-12-20: no run_end row anywhere
    assert check() == ({}, ["bond_list", "company_list"])
    run("company_list", "C", "ok", {CO: write(CO, "c1")})
    assert check() == ({CO: ("ok", "C")}, ["bond_list"])


def test_missing_manifest_skips_every_list(tmp_path):
    assert M.check_staging(str(tmp_path / "none.csv"), str(tmp_path)) == ([], list(M.FETCH_SCRIPTS))


def test_interleaved_ok_and_failed_runs_pick_the_right_source(env):
    """ok A (bond, company), failed B (bond), ok C (company only): bond is expected from A, company from C."""
    write, run, check = env
    a_bond = write(BOND, "a")
    run("bond_list", "A", "ok", {BOND: a_bond, CO: write(CO, "a")})
    run("bond_list", "B", "failed", {BOND: write(BOND, "b")})
    run("bond_list", "C", "ok", {CO: write(CO, "c")})
    assert check(("bond_list",))[0] == {BOND: ("failed_run", "B"), CO: ("ok", "C")}
    write(BOND, "a")                                 # bond back to what ok run A wrote
    assert check(("bond_list",))[0] == {BOND: ("ok", "A"), CO: ("ok", "C")}
    run("bond_list", "D", "ok", {BOND: write(BOND, "d")})    # a later ok run rewrites bond: a failed B no longer counts
    assert check(("bond_list",))[0] == {BOND: ("ok", "D"), CO: ("ok", "C")}
