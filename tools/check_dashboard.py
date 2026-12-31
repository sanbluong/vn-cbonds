"""Compare the headline indicators of the dashboard page computed in JavaScript (the page itself, run in Node by
tools/dashboard_kpis.js) with the same ones computed in Python (src.report.dashboard_data.kpis), for every quarter.

    python tools/check_dashboard.py [dashboard_template.html]     # default: output/dashboard.html

Exit code 0 = every value matches and the page self-check passed; 1 = a difference (listed); 2 = NOT RUN because
Node.js was not found (install it, or put node.exe on PATH): nothing was compared.
"""
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
RUNNER = os.path.join(ROOT, "tools", "dashboard_kpis.js")
NOT_RUN = 2
TOLERANCE = 1e-9       # relative: the two sides add the same numbers, in a different order at most


def find_node():
    """Path of node(.exe), or None: PATH first, then the usual Windows install folders."""
    found = shutil.which("node")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        for sub in (("nodejs",), ("Programs", "nodejs")):
            p = os.path.join(base, *sub, "node.exe") if base else ""
            if p and os.path.isfile(p):
                return p
    return None


def page_data(html, name="pulse-data"):
    """A data object embedded in a page (dashboard_data.render): the private view, or pulse-data-<view>."""
    m = re.search(rf'<script type="application/json" id="{name}">(.*?)</script>', html, re.S)
    return json.loads(m.group(1).replace("<\\/", "</"))


def run_page(node, page_path):
    """{"kpis": [...one per quarter], "self_check": {...}, "render_errors": [...]} from the page's own script."""
    r = subprocess.run([node, RUNNER, os.path.abspath(page_path)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=600)
    if r.returncode:
        raise RuntimeError(f"node failed ({r.returncode}): {r.stderr.strip()[-2000:]}")
    return json.loads(r.stdout)


def _flat(d, prefix=""):
    for k, v in d.items():
        if isinstance(v, dict):
            yield from _flat(v, f"{prefix}{k}.")
        else:
            yield prefix + k, v


def differences(py, js):
    """Keys whose values differ between two kpis() results: [(key, python value, js value)]."""
    a, b = dict(_flat(py)), dict(_flat(js))
    out = []
    for k in sorted(a.keys() | b.keys()):
        x, y = a.get(k, "missing"), b.get(k, "missing")
        num = isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool)
        same = abs(x - y) <= TOLERANCE * max(abs(x), abs(y), 1) if num else x == y
        if not same:
            out.append((k, x, y))
    return out


def compare(page_path, node):
    """(number of values compared, number of market views compared, [problems]) for one page."""
    from src.report import dashboard_data
    with open(page_path, encoding="utf-8") as f:
        out = page_data(f.read())
    res = run_page(node, page_path)
    problems = [f"page error while drawing: {e.splitlines()[0]}" for e in res["render_errors"]
                if not e.startswith("page self-check FAILED")]          # reported once, below
    chk = res.get("self_check")
    if not chk or not chk.get("ok"):
        problems.append(f"page self-check: {'; '.join((chk or {}).get('diffs', ['did not run']))}")
    if len(res["kpis"]) != len(out["quarters"]):
        problems.append(f"page gave {len(res['kpis'])} quarters, the data has {len(out['quarters'])}")
    n, views = 0, res.get("views") or {"private": res["kpis"]}
    with open(page_path, encoding="utf-8") as f:
        html = f.read()
    for view, kp in views.items():
        d = out if view == "private" else page_data(html, f"pulse-data-{view}")
        for q, js in enumerate(kp):
            py = dashboard_data.kpis(d, q)
            n += len(dict(_flat(py)))
            problems += [f"{view} {py['quarter']} {k}: python {x}, page {y}" for k, x, y in differences(py, js)]
    return n, len(views), problems


def main():
    from src import paths as P
    page = sys.argv[1] if len(sys.argv) > 1 else P.DASHBOARD
    node = find_node()
    if not node:
        print("page KPI check NOT RUN: Node.js not found (nothing compared)")
        sys.exit(NOT_RUN)
    n, views, problems = compare(page, node)
    if problems:
        print("page KPI check FAILED:\n  " + "\n  ".join(problems[:50]))
        sys.exit(1)
    with open(page, encoding="utf-8") as f:
        nq = len(page_data(f.read())["quarters"])
    print(f"page KPI check: {n} values over {nq} quarters and {views} market view(s), Python = JavaScript; "
          f"page self-check ok")


if __name__ == "__main__":
    main()
