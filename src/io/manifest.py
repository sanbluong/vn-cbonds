"""Facts read from raw/manifest.csv (the log of every fetch).

Which rows make up the last complete fetch run of a list (complete_run):
  * new protocol (a script with a row carrying a run id in set_name, or a run_end row; fetch writes them from
    2026-12-20, see src/io/rawstore.py): the run of the last run_end row with status ok, i.e. every row with
    its run id. A run that failed or was killed (no run_end) is never taken, nor an older one: when no run of
    the new protocol ended ok, there is no complete run (None).
  * older rows (no run id anywhere for that script): the rows from the last GET (the page load) on, in time
    order, as before. Kept for the fetches of 2026-12-07 and earlier.
Fetch runs of one list are assumed not to overlap in time (one `python run.py pull-hnx` at a time); with run ids
an overlap would still be told apart.
"""
import datetime as dt
import os

from src import paths
from src.io.rawstore import RUN_END


def complete_run(m, script):
    """Rows (manifest as text, in file order) of the last complete fetch run of `script`, run_end row excluded;
    None when there is none."""
    s = m[m["script"].eq(script)]
    new = s[s["set_name"].ne("") | s["kind"].eq(RUN_END)]
    if len(new):
        ok = new[new["kind"].eq(RUN_END) & new["status"].eq("ok") & new["set_name"].ne("")]
        if ok.empty:
            return None
        return s[s["set_name"].eq(ok["set_name"].iloc[-1]) & s["kind"].ne(RUN_END)]
    s = s.sort_values("fetched_at_utc", kind="stable")
    gets = s.index[s["method"].eq("GET")]
    if len(gets) == 0:
        return None
    return s.iloc[list(s.index).index(gets[-1]):]


def run_pages(run):
    """The list pages of a run: POST rows with status 200, in fetch order."""
    return run[run["method"].eq("POST") & run["status"].eq("200")]


def read_manifest(path=None):
    from src.io.tables import read_csv
    return read_csv(path or paths.RAW_MANIFEST)


def last_run(script, manifest=None):
    """The last complete run of `script` in a manifest (default raw/manifest.csv): (its rows, local date of the first
    one). (None, None) when there is none."""
    path = manifest or paths.RAW_MANIFEST
    if not os.path.exists(path):
        return None, None
    run = complete_run(read_manifest(path), script)
    if run is None or run.empty:
        return None, None
    return run, run["fetched_at_local"].iloc[0][:10]


def last_fetch_run(script, manifest=None):
    """last_run for a list of `pull-hnx`: (paths of its POST pages with status 200, in fetch order; the date)."""
    run, when = last_run(script, manifest)
    return (None, None) if run is None else (list(run_pages(run)["path"]), when)


def snapshot_date(script="bond_list", manifest=None):
    """Date of the last complete list fetch by `script` (the 'as of' date of the staging tables). Falls back to
    the date of the bond list file when the manifest has no complete run of it."""
    _, when = last_fetch_run(script, manifest)
    if when:
        return dt.date.fromisoformat(when)
    return dt.date.fromtimestamp(os.path.getmtime(paths.BOND_LIST))


FETCH_SCRIPTS = ("company_list", "bond_list", "news_list", "cbonds")   # the lists of `python run.py pull-hnx`


def run_outputs(row):
    """{project-relative path: sha256} from the resp_headers JSON of a run_end row ({} when it cannot be read)."""
    import json
    try:
        out = json.loads(row["resp_headers"] or "{}").get("outputs") or {}
    except (ValueError, AttributeError):
        return {}
    return {p: (v or {}).get("sha256", "") for p, v in out.items()}


def staging_consistency(m, current, scripts=FETCH_SCRIPTS):
    """Do the data/staging/ files still hold what the fetch runs wrote? Pure: `m` is the manifest (as text, in
    file order), `current` maps each project-relative path to the SHA-256 of the file now (None: no file).

    Per script, its run_end rows are read in file order. A file is expected to hold what the last run_end with
    status ok that lists it wrote (a run lists only the files it rewrote, so an older ok run may be the one).
    Returns (findings, legacy):
      findings  one dict per (script, file listed by its runs): script, path, state, run_id, expected, actual.
                state: 'ok' | 'missing' (no file now) | 'failed_run' (the bytes are those a later failed run
                wrote) | 'no_ok_run' (only failed runs listed the file) | 'changed' (none of the runs wrote these
                bytes: a run killed while writing, which leaves no run_end, or a change outside the pipeline)
      legacy    scripts with no run_end row yet (fetched before 2026-12-20): nothing to compare."""
    findings, legacy = [], []
    for script in scripts:
        ends = m[m["script"].eq(script) & m["kind"].eq(RUN_END) & m["set_name"].ne("")]
        if ends.empty:
            legacy.append(script)
            continue
        last_ok, later_failed = {}, {}        # path -> (run id, sha256)
        for _, e in ends.iterrows():
            for p, sha in run_outputs(e).items():
                if e["status"] == "ok":
                    last_ok[p] = (e["set_name"], sha)
                    later_failed.pop(p, None)
                else:
                    later_failed[p] = (e["set_name"], sha)
        for p in sorted(set(last_ok) | set(later_failed)):
            actual = current.get(p)
            run_id, expected = last_ok.get(p, ("", ""))
            if actual is None:
                state = "missing"
            elif expected and actual == expected:
                state = "ok"
            elif p in later_failed and actual == later_failed[p][1]:
                state, run_id = "failed_run", later_failed[p][0]
            elif not expected:
                state = "no_ok_run"
            else:
                state = "changed"
            findings.append({"script": script, "path": p, "state": state, "run_id": run_id,
                             "expected": expected, "actual": actual or ""})
    return findings, legacy


def check_staging(manifest=None, root=None, scripts=FETCH_SCRIPTS):
    """staging_consistency on the files as they are now (paths read against `root`, default the project).
    Reads raw/manifest.csv and the listed files only."""
    from src.io.rawstore import sha256_file
    path = manifest or paths.RAW_MANIFEST
    if not os.path.exists(path):
        return [], list(scripts)
    m = read_manifest(path)
    root = root or paths.ROOT
    listed = set()
    for _, e in m[m["kind"].eq(RUN_END)].iterrows():
        listed |= set(run_outputs(e))
    current = {}
    for p in listed:
        full = os.path.join(root, *p.split("/"))
        current[p] = sha256_file(full) if os.path.isfile(full) else None
    return staging_consistency(m, current, scripts)
