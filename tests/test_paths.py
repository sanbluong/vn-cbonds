"""Every data path the code knows stays where it was (raw/, data/* must not move)."""
import json
import os

from conftest import FIXTURES
from src import paths


def current():
    out = {}
    for k in sorted(dir(paths)):
        if not k.isupper():
            continue
        v = getattr(paths, k)
        if isinstance(v, str):
            out[k] = paths.rel(v) if os.path.isabs(v) else v
        elif isinstance(v, dict):
            out[k] = {a: [paths.rel(x) for x in b] if isinstance(b, tuple) else paths.rel(b) for a, b in v.items()}
        elif isinstance(v, tuple):
            out[k] = [paths.rel(b) for b in v]
    return out


def test_every_recorded_path_is_unchanged():
    want = json.load(open(os.path.join(FIXTURES, "paths_expected.json"), encoding="utf-8"))
    got = current()
    changed = {k: (v, got.get(k)) for k, v in want.items() if got.get(k) != v}
    assert not changed, changed


def test_root_is_project_folder():
    assert os.path.exists(os.path.join(paths.ROOT, "run.py"))


def test_rel_and_from_rel_round_trip():
    p = paths.from_rel("raw/pages/ab/x.html")
    assert paths.rel(p) == "raw/pages/ab/x.html"
    assert paths.from_rel("raw\\pages\\ab\\x.html") == p
