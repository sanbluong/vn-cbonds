"""Run every check of the project and print one summary line per check.

    python tools/full_check.py            # rebuild --all, selftest, verify-raw, dashboard numbers (Python = JavaScript,
                                          # needs Node.js), output comparison, pytest, data/manual unchanged
    python tools/full_check.py --quick    # the same without the rebuild (outputs as they are now)
    python tools/full_check.py --stale    # rebuild only the stale steps and every step after them (a step is stale when
                                          # its code or inputs changed), no verify-raw unless --verify is given
    python tools/full_check.py --baseline # rebuild, then record the output hashes as the new baseline
Exit code 0 = every check passed or was NOT RUN (shown as NOT RUN, never as PASS: without Node.js the dashboard numbers
are not compared).
"""
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable


# No fixed hash seed: the outputs do not depend on it (rebuild --all with seeds 0 and 12345, map-issuers with
# 1, 2, 3, 7, 99: identical, 2026-12-19), and a random seed per run lets this check catch it if that changes.
ENV = dict(os.environ, PYTHONIOENCODING="utf-8")
NOT_RUN = 2          # exit code of a check that could not run (tools/check_dashboard.py without Node.js)


def run(cmd, timeout=1800):
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, env=ENV)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def last(text, word):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    hits = [l for l in lines if word in l]
    return hits[-1] if hits else (lines[-1] if lines else "")


def main():
    results = []
    argv = sys.argv[1:]
    stale = "--stale" in argv
    if "--quick" not in argv:
        rc, out = run([PY, "run.py", "rebuild"] + ([] if stale else ["--all"]))
        failed = [l for l in out.splitlines() if "FAILED" in l]
        ran = [l.split("python -m src.steps.")[1].split()[0] for l in out.splitlines()
               if l.startswith("=== python -m src.steps.")]
        detail = failed[0] if failed else (f"ran {len(ran)} steps: {', '.join(ran)}" if stale else "all steps ok")
        results.append(("rebuild" if stale else "rebuild --all", rc == 0, detail))
        if rc:
            print(out[-3000:])
    if "--baseline" in argv:
        print(run([PY, "tools/compare_outputs.py"])[1].strip())
    checks = {"selftest": ([PY, "run.py", "selftest"], "selftest"),
              "dashboard": ([PY, "tools/check_dashboard.py"], "page KPI check"),
              "outputs": ([PY, "tools/compare_outputs.py", "--compare"], "snapshot compare"),
              "pytest": ([PY, "-m", "pytest", "-q", "tests"], "passed")}
    if not stale or "--verify" in argv:
        checks["verify-raw"] = ([PY, "run.py", "verify-raw"], "staging:")
    with ThreadPoolExecutor() as pool:                       # they only read, so they can run side by side
        done = {name: pool.submit(run, command) for name, (command, _) in checks.items()}
    for name, (_, word) in checks.items():
        rc, out = done[name].result()
        results.append((name, None if rc == NOT_RUN and name in ("dashboard", "outputs") else rc == 0, last(out, word)))
        if results[-1][1] is False:
            print(out[-3000:])
    rc, out = run(["git", "diff", "--stat", "--", "data/manual"])
    results.append(("data/manual", rc == 0 and not out.strip(), out.strip() or "no change"))
    for name, ok, detail in results:
        print(f"{'NOT RUN' if ok is None else 'PASS' if ok else 'FAIL':<7}  {name:<14} {detail}")
    skipped = [name for name, ok, _ in results if ok is None]
    if skipped:
        print(f"NOT RUN: {', '.join(skipped)} - not checked, see above")
    sys.exit(0 if all(ok is not False for _, ok, _ in results) else 1)


if __name__ == "__main__":
    main()
