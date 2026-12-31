"""`python run.py` keeps the same commands, help text and step contracts."""
import json
import os
import re
import subprocess
import sys

from conftest import FIXTURES, ROOT

COMMANDS = ("rebuild, status, selftest, clean-hnx, classify-news, map-issuers, build-bond-master, build-payment-ledger, "
            "build-bond-month, check-tables, track-late-payments, parse-public, match-public, build-public-master, "
            "build-public-month, combine-market, build-dashboard, pull-hnx, pull-public, import-vbma, update, verify-raw")


def run_py(*args):
    return subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), *args], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8")


def test_unknown_step_lists_the_same_commands():
    r = run_py("nosuchstep")
    assert r.returncode == 1
    assert r.stderr.strip() == f"unknown step 'nosuchstep'. Steps: {COMMANDS}"


def test_help_text_is_unchanged():
    want = open(os.path.join(FIXTURES, "run_help.txt"), encoding="utf-8").read()
    r = run_py()
    assert r.returncode == 0
    assert r.stdout.startswith(want)
    assert re.search(r"^step +state +detail$", r.stdout, re.M)


def test_status_lists_every_step_in_order():
    want = json.load(open(os.path.join(FIXTURES, "pipeline_expected.json"), encoding="utf-8"))
    r = run_py("status")
    steps = [line.split()[0] for line in r.stdout.splitlines()[1:] if line.strip()]
    assert steps == list(want["pipeline"])


def test_step_contracts_are_unchanged():
    """Same fixed arguments, same data inputs (code files aside) and outputs for every step."""
    sys.path.insert(0, ROOT)
    import run
    from src import paths
    want = json.load(open(os.path.join(FIXTURES, "pipeline_expected.json"), encoding="utf-8"))
    got = {s: {"args": f, "inputs": [paths.rel(i) for i in ins if not i.endswith(".py")],
               "outputs": [paths.rel(o) for o in outs]}
           for s, (m, f, ins, outs) in run.PIPELINE.items()}
    assert got == want["pipeline"]
    assert {s: f for s, (m, f) in run.ON_REQUEST.items()} == want["on_request"]
