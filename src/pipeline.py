"""The pipeline: which steps exist, in which order, whether they are up to date, and running them.

Every step is a module in src/steps/ with a STEP declaration (src/step.py). PIPELINE and
ON_REQUEST keep the shape run.py always had:
    PIPELINE[name]   = (module, fixed args, inputs, outputs)   inputs include the code files (see code_files)
    ON_REQUEST[name] = (module, fixed args)
A step is stale when an input (data file or code file) is newer than its oldest output; rebuild
runs every stale step and everything after it, each as `python -m <module>` in a subprocess. It stops before the first
step when a source file (an input no step makes: a fetched or hand-made table) is gone.
"""
import ast
import functools
import glob
import importlib
import os
import subprocess
import sys
import time

from src import paths

ROOT = paths.ROOT

STEP_MODULES = [
    # private placements (HNX)
    "src.steps.clean_hnx", "src.steps.classify_news", "src.steps.map_issuers", "src.steps.build_bond_master",
    "src.steps.build_payment_ledger", "src.steps.build_bond_month", "src.steps.check_tables", "src.steps.track_late_payments",
    # public offerings (VSDC, VBMA) and the whole market: optional, left out when their source is not there
    "src.steps.parse_public", "src.steps.match_public", "src.steps.build_public_master", "src.steps.build_public_month",
    "src.steps.combine_market",
    "src.steps.build_dashboard",
]
ON_REQUEST_MODULES = [
    "src.steps.pull_hnx", "src.steps.pull_public", "src.steps.import_vbma", "src.steps.update",
    "src.steps.verify_raw",
]


# Where files are and what a step looks like, not how anything is computed: a new file name must not rebuild every
# step. A step whose output got a new path has no output there yet, so it runs anyway.
NOT_CODE = {"src.paths", "src.step"}


def code_file(module):
    """Source file of a project module, found without importing it; None for a package or a name that is no module."""
    path = os.path.join(ROOT, *module.split(".")) + ".py"
    return path if os.path.exists(path) else None


@functools.lru_cache(maxsize=None)
def imported(module):
    """The project modules that `module` imports, those inside functions too (steps import inside main())."""
    with open(code_file(module), encoding="utf-8-sig") as f:
        tree = ast.parse(f.read())
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            names |= {n.module} | {f"{n.module}.{a.name}" for a in n.names}
    return {m for m in names if m.startswith("src.") and m not in NOT_CODE and code_file(m)}


def code_files(module):
    """Source files of a step module and of everything it imports, directly or through others."""
    seen, todo = {module}, [module]
    while todo:
        new = imported(todo.pop()) - seen
        seen |= new
        todo += new
    return [code_file(m) for m in sorted(seen)]


def load_steps(modules):
    return [(m, importlib.import_module(m).STEP) for m in modules]


def _pipeline():
    out = {}
    for module, s in load_steps(STEP_MODULES):
        out[s.name] = (module, list(s.args), list(s.inputs) + code_files(module), list(s.outputs))
    return out


PIPELINE = _pipeline()
ON_REQUEST = {s.name: (module, list(s.args)) for module, s in load_steps(ON_REQUEST_MODULES)}
OPTIONAL = {s.name for _, s in load_steps(STEP_MODULES) if s.optional}


# ---------------------------------------------------------------- staleness
def files(pattern):
    return glob.glob(pattern) if "*" in pattern else ([pattern] if os.path.exists(pattern) else [])


def newest(patterns):
    ts = [os.path.getmtime(f) for p in patterns for f in files(p)]
    return max(ts) if ts else None


def left_out():
    """(optional steps whose source is not there, their outputs): a rebuild leaves these steps out, and the steps after
    them do without the outputs. Not when the step was built before: its source is then lost (lost_sources)."""
    steps, outputs = [], set()
    for step, (_, _, ins, outs) in PIPELINE.items():
        made = {o for s, (_, _, _, os_) in PIPELINE.items() if s not in steps for o in os_}
        if step in OPTIONAL and not any(map(os.path.exists, outs)) and any(i in outputs or i not in made and not files(i) for i in ins):
            steps.append(step)
            outputs |= set(outs)
    return steps, outputs


def lost_sources():
    """{input that is gone and that no step can make again: the first step that reads it}."""
    made = {o for _, _, _, outs in PIPELINE.values() for o in outs}
    lost, skipped = {}, left_out()[0]
    for step, (_, _, ins, _) in PIPELINE.items():
        if step in skipped:
            continue
        for i in ins:
            if i not in made and not files(i):
                lost.setdefault(i, step)
    return lost


def state(step):
    _, _, ins, outs = PIPELINE[step]
    skipped, absent = left_out()
    if step in skipped:
        return "left out", "optional: no VSDC and VBMA data"
    ins = [i for i in ins if i not in absent]
    gone = [paths.rel(i) for i in ins if not files(i)]
    if gone:
        return "missing", f"no input {gone[0]}"
    missing = [paths.rel(o) for o in outs if not os.path.exists(o)]
    if missing:
        return "missing", f"no {missing[0]}"
    t_in, t_out = newest(ins), min(os.path.getmtime(o) for o in outs)
    if t_in and t_in > t_out:
        changed = [paths.rel(f) for p in ins for f in files(p) if os.path.getmtime(f) > t_out]
        return "stale", "newer: " + ", ".join(changed[:2]) + ("..." if len(changed) > 2 else "")
    return "ok", time.strftime("%Y-%m-%d %H:%M", time.localtime(t_out))


def status():
    width = max(map(len, PIPELINE))
    print(f"{'step':<{width}} {'state':<8} detail")
    for step in PIPELINE:
        st, detail = state(step)
        print(f"{step:<{width}} {st:<8} {detail}")


# ---------------------------------------------------------------- running
def run_module(module, args):
    print(f"\n=== python -m {module} {' '.join(args)}".rstrip(), flush=True)
    t0 = time.time()
    rc = subprocess.call([sys.executable, "-m", module] + args, cwd=ROOT)
    print(f"=== {module}: {'ok' if rc == 0 else f'FAILED (exit {rc})'} in {time.time() - t0:.0f}s", flush=True)
    return rc


def rebuild(force):
    paths.ensure_dirs()
    lost = lost_sources()
    if lost:
        sys.exit("source file(s) missing, nothing was rebuilt. Put them back from the backup:\n  "
                 + "\n  ".join(f"{paths.rel(f)} (read by '{step}')" for f, step in lost.items()))
    dirty = False
    for step, (module, fixed, _, _) in PIPELINE.items():
        st, detail = state(step)
        if st == "left out":
            print(f"--- {step}: left out ({detail})")
        elif force or dirty or st != "ok":
            if run_module(module, fixed) != 0:
                sys.exit(f"stopped at '{step}'")
            dirty = True                       # everything after a rebuilt step is rebuilt too
        else:
            print(f"--- {step}: up to date")
    print()
    status()


def run_step(cmd, rest):
    """Run one step of PIPELINE or ON_REQUEST with extra arguments; exits with its code."""
    paths.ensure_dirs()
    module, fixed = (PIPELINE[cmd][:2] if cmd in PIPELINE else ON_REQUEST[cmd])
    sys.exit(run_module(module, fixed + rest))
