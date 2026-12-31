"""The architecture rules as tests: which layer may import which, where private placements (HNX) and
public offerings (VSDC, VBMA) meet, which code may reach the network, and the shape of a step.

The source is read, not run: imports inside functions count too, since most steps import inside main(). When a test
fails, move the code to the layer it belongs to. Change a rule here only when the architecture itself changes.
"""
import ast
import pathlib

import pytest

from conftest import ROOT
from src import pipeline


# ---------------------------------------------------------------- reading the source
def _modules():
    found = {}
    for f in pathlib.Path(ROOT, "src").rglob("*.py"):
        name = ".".join(f.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__")
        found[name] = ast.parse(f.read_text(encoding="utf-8-sig"))
    return found


TREES = _modules()


def _imports(nodes):
    """{(imported module, line)}: `from src.io import tables` counts as src.io.tables."""
    found = set()
    for n in nodes:
        if isinstance(n, ast.Import):
            found |= {(a.name, n.lineno) for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            base = "." * n.level + (n.module or "")
            full = {f"{base}.{a.name}" for a in n.names}
            found |= {(m if m in TREES else base, n.lineno) for m in full}
    return found


IMPORTS = {name: _imports(ast.walk(tree)) for name, tree in TREES.items()}


def within(module, *packages):
    """module is one of the packages or inside it; a name that ends with _ is a prefix (src.io.web_ = every web_*.py)."""
    return any(module.startswith(p) if p.endswith("_") else module == p or module.startswith(p + ".") for p in packages)


def breaks(modules, bad):
    """'module:line imports x' for every import of those modules that bad(x) refuses."""
    return sorted(f"{m}:{line} imports {x}" for m in modules for x, line in IMPORTS[m] if bad(x))


def reached(module):
    """Every hnx module that `module` imports, directly or through others."""
    seen, todo = set(), [module]
    while todo:
        new = {x for x, _ in IMPORTS[todo.pop()] if x in TREES} - seen
        seen |= new
        todo += new
    return seen


def layer(name):
    return [m for m in TREES if within(m, f"src.{name}")]


def no(found, rule):
    assert not found, rule + ":\n  " + "\n  ".join(found)


# ---------------------------------------------------------------- layers
BASE = ("src.paths", "src.step", "src.text", "src.dates", "src.cli")             # src/*.py that everything may use
MAY_IMPORT = {
    "transform": BASE + ("src.transform",),
    "report": BASE + ("src.transform", "src.report"),
    "io": BASE + ("src.transform", "src.io"),
    "steps": BASE + ("src.transform", "src.report", "src.io", "src.steps"),
}
RUNNERS = ("src.pipeline", "src.selftest")                                      # above the steps
ON_REQUEST = tuple(pipeline.ON_REQUEST_MODULES)                                 # steps/ also holds these: run on request only


def test_every_name_used_by_the_rules_exists():
    """The rules find modules by name or prefix: after a rename they would pass without checking anything."""
    names = {*BASE, *RUNNERS, *ON_REQUEST, *PUBLIC, *MEETING_POINTS, "src.io.web_",
             "src.transform.public_", *(f"src.{where}{s}" for where in ("transform.", "io.web_") for s in ("vsdc", "vbma"))}
    found = {n for n in names if any(within(m, n if n in TREES else n.rstrip("_") + "_") for m in TREES)}
    no(sorted(names - found), "no module has this name any more")


def test_no_folder_inside_a_layer():
    """src/<layer>/<file>.py and nothing deeper: a topic is a prefix of the file name."""
    no(sorted(m for m in TREES if m.count(".") > 2), "src/ has one level of folders")


@pytest.mark.parametrize("name", MAY_IMPORT)
def test_a_layer_imports_only_the_layers_below(name):
    allowed = MAY_IMPORT[name]
    modules = [m for m in layer(name) if m not in ON_REQUEST]
    no(breaks(modules, lambda x: within(x, "src") and x != "src" and not within(x, *allowed)), f"{name}/ may import only {allowed}")


def test_only_on_request_steps_use_the_runners():
    allowed = MAY_IMPORT["steps"] + RUNNERS
    no(breaks(ON_REQUEST, lambda x: within(x, "src") and x != "src" and not within(x, *allowed)),
       "a step on request may import the layers below, pipeline and selftest")
    no(breaks([s for s in layer("steps") if s not in ON_REQUEST], lambda x: x in ON_REQUEST),
       "a pipeline step may not depend on a step on request")


def test_every_module_belongs_to_a_layer():
    known = tuple(f"src.{n}" for n in MAY_IMPORT) + RUNNERS + BASE
    no(sorted(m for m in TREES if m != "src" and not within(m, *known)), "module outside the layers of README")


def test_the_base_modules_import_only_each_other():
    no(breaks(BASE, lambda x: within(x, "src") and x != "src" and x not in BASE), "src/paths, step, text, dates, cli stand below the layers")


# ---------------------------------------------------------------- pure code
SYSTEM = ("sys", "subprocess", "shutil", "pathlib", "glob", "tempfile", "socket", "http", "requests", "urllib.request", "webbrowser",
          "importlib")
PURE_PATH = ("basename", "splitext", "join")
TABLE_FILES = ("read_csv", "read_parquet", "read_excel", "to_csv", "to_parquet", "to_excel")


def _file_access(tree):
    """Lines that open files. A table may go through an io.StringIO in memory, or to_csv() may return text."""
    buffers = {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and ast.unparse(n.value).startswith("io.StringIO(")
               for t in n.targets if isinstance(t, ast.Name)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "os" and n.attr not in ("path", "sep"):
            yield n.lineno, f"os.{n.attr}"
        if isinstance(n, ast.Attribute) and ast.unparse(n.value) == "os.path" and n.attr not in PURE_PATH:
            yield n.lineno, f"os.path.{n.attr}"
        if isinstance(n, ast.Call):
            name = ast.unparse(n.func).split(".")[-1]
            in_memory = bool(n.args) and isinstance(n.args[0], ast.Name) and n.args[0].id in buffers
            if name == "open" or name in TABLE_FILES and not in_memory and (n.args or n.keywords):
                yield n.lineno, f"{name}()"


@pytest.mark.parametrize("name", ["transform", "report"])
def test_calculations_touch_no_file_network_or_command_line(name):
    no(breaks(layer(name), lambda x: within(x, *SYSTEM)), f"{name}/ is pure")
    no(sorted(f"{m}:{line} uses {what}" for m in layer(name) for line, what in _file_access(TREES[m])), f"{name}/ is pure")


def test_the_base_modules_have_no_pandas():
    """dates.py is the one exception: `run.py status` never loads it (test_pipeline_import_is_light)."""
    no(breaks([m for m in BASE if m != "src.dates"], lambda x: within(x, "pandas", "numpy")), "the base modules stay light")


# ---------------------------------------------------------------- network
def test_only_io_talks_to_the_network():
    no(breaks([m for m in TREES if not within(m, "src.io")], lambda x: within(x, "requests", "urllib.request", "http", "socket")),
       "network access belongs in io/")


def test_a_rebuild_never_reaches_the_network():
    """The pipeline steps, selftest and the runner: no request to HNX, VSDC or VBMA, not even through a helper."""
    offline = [*pipeline.STEP_MODULES, "src.selftest"]
    no(sorted(f"{m} reaches {x}" for m in offline for x in reached(m) if within(x, "src.io.web_")),
       "a rebuild sends nothing")


def test_modules_are_loaded_by_name_in_two_places_only():
    """A module loaded by its name is invisible to the tests above."""
    users = {m for m in TREES for x, _ in IMPORTS[m] if within(x, "importlib")}
    assert users == {"src.pipeline", "src.steps.pull_hnx"}


# ---------------------------------------------------------------- private placements and public offerings
PUBLIC = ("src.transform.public_", "src.transform.vsdc_", "src.transform.vbma_", "src.io.public_rawstore", "src.io.web_vsdc", "src.io.web_vbma",
          "src.steps.parse_public", "src.steps.match_public", "src.steps.build_public_master", "src.steps.build_public_month",
          "src.steps.pull_public", "src.steps.import_vbma")
MEETING_POINTS = ("src.steps.combine_market", "src.steps.build_dashboard", "src.selftest")     # show or check both markets


def test_hnx_code_does_not_depend_on_public_offerings():
    no(breaks([m for m in TREES if not within(m, *PUBLIC, *MEETING_POINTS)], lambda x: within(x, *PUBLIC)),
       "HNX code may not depend on VSDC / VBMA code")


@pytest.mark.parametrize("one, other", [("vsdc", "vbma"), ("vbma", "vsdc")])
def test_each_public_source_stands_alone(one, other):
    sources = [m for m in TREES if within(m, f"src.transform.{one}_", f"src.io.web_{one}")]
    no(breaks(sources, lambda x: within(x, f"src.transform.{other}_", f"src.io.web_{other}", "src.transform.public_")),
       "the two sources are put together in transform/public_*.py only")


# ---------------------------------------------------------------- the shape of a step
STEP_FILES = [m for m in layer("steps") if m != "src.steps"]


def test_every_step_file_is_listed_in_the_pipeline():
    assert sorted(STEP_FILES) == sorted(pipeline.STEP_MODULES + pipeline.ON_REQUEST_MODULES)


@pytest.mark.parametrize("module", STEP_FILES)
def test_a_step_has_the_agreed_shape(module):
    """Heavy imports at module level: see test_pipeline.py, test_pipeline_import_is_light."""
    tree = TREES[module]
    assert ast.get_docstring(tree), "a step starts with its docstring"
    names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    names |= {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
    assert {"STEP", "main"} <= names


def test_a_changed_module_makes_every_step_that_uses_it_stale():
    """`rebuild` must see a change in any code a step reaches, shared helpers too; only the modules that name files are left
    out (NOT_CODE). The imports are read here a second time, apart from src/pipeline.py."""
    missing = []
    for name, (module, _, inputs, _) in pipeline.PIPELINE.items():
        seen = {pathlib.Path(i).resolve() for i in inputs if i.endswith(".py")}
        for m in {module} | (reached(module) - pipeline.NOT_CODE):
            source = pathlib.Path(ROOT, *m.split(".")).with_suffix(".py")
            if source.exists() and source.resolve() not in seen:
                missing.append(f"{name} uses {m}")
    no(sorted(missing), "code_files() in src/pipeline.py misses a module")
