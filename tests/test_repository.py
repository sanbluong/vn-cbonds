"""What git may hold: no VBMA data, no key, no download."""
import os
import re
import subprocess

from conftest import ROOT
from src import paths as P


def tracked(*where):
    return subprocess.run(["git", "ls-files", *where], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout.splitlines()


def test_git_holds_only_the_allowed_data_files():
    assert set(tracked("data")) <= {P.rel(p) for p in P.GIT_ALLOWED_DATA}
    assert not set(P.GIT_ALLOWED_DATA) & set(P.VBMA_DATA_FILES)
    assert tracked("raw") == []


SECRET = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bgh[pousr]_\w{30,}|\bgithub_pat_\w{30,}|\bAKIA[0-9A-Z]{16}\b"
                    rb"|\bsk-[\w-]{20,}|(?i:api_?token|api_?key|secret|password)\"?\s*[=:]\s*[\"']?[A-Za-z0-9_-]{32,}")


def test_no_key_in_the_files_git_tracks():
    assert SECRET.search(b"API_TOKEN=" + b"a1" * 20)
    found = []
    for name in tracked():
        path = os.path.join(ROOT, name)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                found += [name] if SECRET.search(f.read()) else []
    assert found == []
