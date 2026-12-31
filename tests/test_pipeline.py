"""Step contracts: every step declares STEP, stays light to import, and lists real code files."""
import os
import subprocess
import sys

import pytest

from conftest import ROOT


def test_pipeline_import_is_light():
    """`run.py status` must not load pandas or the step code (it only reads STEP declarations)."""
    code = ("import sys; sys.path.insert(0, '.'); import src.pipeline; "
            "bad = [m for m in ('pandas', 'requests', 'plotly', 'bs4') if m in sys.modules]; "
            "print(','.join(bad))")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == ""


def test_every_step_has_code_files_and_outputs():
    from src import pipeline
    for name, (module, args, ins, outs) in pipeline.PIPELINE.items():
        assert module.startswith("src.steps."), name
        code = [i for i in ins if i.endswith(".py")]
        assert code and all(os.path.exists(c) for c in code), name
        assert outs, name
    for name, (module, args) in pipeline.ON_REQUEST.items():
        assert module.startswith("src.steps.") and module not in pipeline.STEP_MODULES, name


@pytest.fixture
def two_steps(tmp_path, monkeypatch):
    """A pipeline source.csv -> 'first' -> middle.csv -> 'second' -> last.csv, all up to date -> (folder, steps run)."""
    from src import pipeline
    source, middle, last = (str(tmp_path / f"{n}.csv") for n in ("source", "middle", "last"))
    for path in (source, middle, last):
        with open(path, "w") as f:
            f.write("x")
    monkeypatch.setattr(pipeline, "PIPELINE", {"first": ("m1", [], [source], [middle]), "second": ("m2", [], [middle], [last])})
    monkeypatch.setattr(pipeline.paths, "ensure_dirs", lambda: None)
    makes, ran = {"m1": middle, "m2": last}, []

    def run(module, args):
        ran.append(module)
        with open(makes[module], "w") as f:
            f.write("x")
        return 0
    monkeypatch.setattr(pipeline, "run_module", run)
    return tmp_path, ran


@pytest.mark.parametrize("force", [False, True])
def test_a_lost_source_file_stops_the_rebuild(two_steps, force):
    from src import pipeline
    folder, ran = two_steps
    os.remove(folder / "source.csv")
    with pytest.raises(SystemExit) as e:
        pipeline.rebuild(force)
    assert "source.csv (read by 'first')" in str(e.value) and ran == []
    assert pipeline.state("first")[0] == "missing" and "source.csv" in pipeline.state("first")[1]


def test_a_lost_table_that_a_step_makes_is_made_again(two_steps):
    from src import pipeline
    folder, ran = two_steps
    os.remove(folder / "middle.csv")
    pipeline.rebuild(False)
    assert ran == ["m1", "m2"] and (folder / "middle.csv").exists()


def test_no_rebuild_when_nothing_changed(two_steps):
    from src import pipeline
    pipeline.rebuild(False)
    assert two_steps[1] == []


@pytest.mark.parametrize("shared, users", [
    ("text.py", {"build-bond-master", "check-tables", "build-dashboard"}), ("dates.py", {"build-bond-master", "build-payment-ledger", "build-bond-month"}),
    ("io/tables.py", None), ("io/public_rawstore.py", {"parse-public"})])
def test_a_change_in_shared_code_makes_its_steps_stale(monkeypatch, shared, users):
    """The file is only said to be new (its real time is not touched). users None = every step."""
    from src import pipeline
    path = os.path.join(ROOT, "src", *shared.split("/"))
    monkeypatch.setattr(pipeline.os.path, "exists", lambda p: True)
    monkeypatch.setattr(pipeline.os.path, "getmtime", lambda p: 2.0 if os.path.normcase(p) == os.path.normcase(path) else 1.0)
    stale = {s for s in pipeline.PIPELINE if pipeline.state(s)[0] == "stale"}
    assert stale == set(pipeline.PIPELINE) if users is None else users <= stale


def test_a_new_file_name_does_not_make_every_step_stale():
    from src import pipeline
    code = {os.path.basename(i) for _, _, ins, _ in pipeline.PIPELINE.values() for i in ins if i.endswith(".py")}
    assert not code & {"paths.py", "step.py"}


@pytest.fixture
def optional_step(tmp_path, monkeypatch):
    """hnx.csv -> 'private' -> page.csv; public.csv -> 'public' (optional) -> extra.csv, which 'page' reads too."""
    from src import pipeline
    hnx, public, extra, table, page = (str(tmp_path / f"{n}.csv") for n in ("hnx", "public", "extra", "table", "page"))
    (tmp_path / "hnx.csv").write_text("x")
    makes, ran = {"m1": table, "m2": extra, "m3": page}, []
    monkeypatch.setattr(pipeline, "PIPELINE", {"private": ("m1", [], [hnx], [table]), "public": ("m2", [], [public], [extra]),
                                               "page": ("m3", [], [table, extra], [page])})
    monkeypatch.setattr(pipeline, "OPTIONAL", {"public"})
    monkeypatch.setattr(pipeline.paths, "ensure_dirs", lambda: None)

    def run(module, args):
        ran.append(module)
        with open(makes[module], "w") as f:
            f.write("x")
        return 0
    monkeypatch.setattr(pipeline, "run_module", run)
    return tmp_path, ran


def test_a_rebuild_does_without_the_public_offerings(optional_step):
    from src import pipeline
    folder, ran = optional_step
    pipeline.rebuild(False)
    assert ran == ["m1", "m3"] and pipeline.state("public")[0] == "left out" and pipeline.state("page")[0] == "ok"
    (folder / "public.csv").write_text("x")
    pipeline.rebuild(False)
    assert ran == ["m1", "m3", "m2", "m3"]


def test_a_public_source_that_was_built_before_may_not_disappear(optional_step):
    from src import pipeline
    folder, ran = optional_step
    (folder / "public.csv").write_text("x")
    pipeline.rebuild(False)
    os.remove(folder / "public.csv")
    with pytest.raises(SystemExit, match="public.csv"):
        pipeline.rebuild(False)
