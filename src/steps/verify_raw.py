"""On-request step 'verify-raw': check the immutable layers (no request).

raw/  every file's SHA-256 against its name and the manifests (raw/manifest.csv).
data/staging/  every file a fetch run listed still holds what the last run with status ok wrote
      (src/io/manifest.py staging_consistency); a list with no run_end row yet is skipped, not a problem.

Usage (Anaconda prompt, folder hnx):
    python run.py verify-raw                       # check everything under raw/
    python run.py verify-raw raw\\pages\\3f\\3f2a....html [more files]
                                               # hash these files and show where they came from

Independent check without Python (Windows):
    certutil -hashfile raw\\pages\\3f\\3f2a....html SHA256
    -> the printed hash must equal the file name (without extension) and the sha256
       column of its rows in raw/manifest.csv.

Exit code 0 = all fine, 1 = problems found.
"""
import csv, os, sys

from src import paths
from src.step import Step
from src.io.rawstore import sha256_file

STEP = Step("verify-raw", on_request=True)

ROOT = paths.ROOT
BLOB_DIRS = ["pages", "files"]


def load_rows():
    if not os.path.exists(paths.RAW_MANIFEST):
        return []
    with open(paths.RAW_MANIFEST, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def rel_of(path):
    return os.path.relpath(os.path.abspath(path), ROOT).replace(os.sep, "/")


def describe(path, rows):
    rel = rel_of(path)
    if not os.path.exists(path):
        print(f"{path}: not found")
        return False
    sha = sha256_file(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    print(f"\n{rel}\n  SHA-256 computed : {sha}")
    print(f"  file name        : {'MATCH' if stem == sha else 'DIFFERENT: ' + stem}")
    hits = [r for r in rows if r.get("path") == rel]
    if not hits:
        hits = [r for r in rows if r.get("sha256") == sha]
    ok = stem == sha
    for r in hits:
        same = r.get("sha256") == sha
        ok &= same
        print(f"  manifest.csv : {'MATCH' if same else 'DIFFERENT ' + r.get('sha256', '')} | {r.get('fetched_at_utc', '')} | "
              f"status {r.get('status', '-')} | ref {r.get('file_ref_id', '')} | {r.get('url', '')}")
    if not hits:
        print("  no manifest row points to this file")
        ok = False
    return ok


def check_all(rows):
    problems = []
    listed = {}
    for r in rows:
        if r.get("path"):
            listed.setdefault(r["path"], set()).add(r.get("sha256", ""))
    print(f"{len(rows)} manifest rows, {len(listed)} distinct files referenced")
    for n, (rel, shas) in enumerate(sorted(listed.items()), 1):
        full = os.path.join(ROOT, *rel.split("/"))
        if not os.path.exists(full):
            problems.append(f"missing: {rel}")
            continue
        sha = sha256_file(full)
        stem = os.path.splitext(os.path.basename(rel))[0]
        if stem != sha:
            problems.append(f"content does not match file name: {rel} (is {sha})")
        if shas != {sha}:
            problems.append(f"manifest sha256 differs: {rel} manifest {sorted(shas)} file {sha}")
        if n % 500 == 0:
            print(f"  {n} checked")
    for d in BLOB_DIRS:
        top = os.path.join(paths.RAW, d)
        for dirpath, _, names in os.walk(top):
            for nm in names:
                rel = rel_of(os.path.join(dirpath, nm))
                if ".part-" in nm:
                    problems.append(f"unfinished write (safe to delete): {rel}")
                elif rel not in listed:
                    problems.append(f"not in any manifest: {rel}")
    if problems:
        print(f"\n{len(problems)} problem(s):")
        for p in problems[:200]:
            print("  " + p)
        if len(problems) > 200:
            print(f"  ... and {len(problems) - 200} more")
        return False
    print("all files present, every hash matches its file name and the manifest")
    return True


STAGING_PROBLEM = {
    "missing": "missing (the last ok fetch run wrote it)",
    "failed_run": "written by fetch run {run_id}, which failed",
    "no_ok_run": "written only by fetch runs that failed",
    "changed": "differs from what the last ok fetch run {run_id} wrote (a run killed while writing, or "
               "changed outside the pipeline)",
}


def check_staging():
    """data/staging/ against the outputs of the last ok fetch run of each list. Reads only."""
    from src.io.manifest import check_staging as consistency
    findings, legacy = consistency()
    bad = [f for f in findings if f["state"] != "ok"]
    for s in legacy:
        print(f"staging: {s}: SKIP, no fetch run with a run_end row yet (fetched before 2026-12-20): nothing to compare")
    for f in bad:
        print(f"  {f['path']} ({f['script']}): " + STAGING_PROBLEM[f["state"]].format(run_id=f["run_id"]))
    if bad:
        print(f"staging: {len(bad)} problem(s): run that fetch again (python run.py pull-hnx <list>), then rebuild")
    else:
        print(f"staging: {len(findings)} file(s) match the last ok fetch run of their list")
    return not bad


def main():
    rows = load_rows()
    if len(sys.argv) > 1:
        ok = all([describe(p, rows) for p in sys.argv[1:]])
    else:
        ok = check_all(rows) & check_staging()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
