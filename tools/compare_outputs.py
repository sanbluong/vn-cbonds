"""Hash every output file of the pipeline, to prove a code change left the results unchanged.

    python tools/compare_outputs.py             # record the baseline -> tools/baseline.json
    python tools/compare_outputs.py --compare   # compare the current files with the baseline

Folders hashed: data/staging, data/manual, data/interim, data/final, data/qa, output. Compared byte for byte.
The baseline lives outside data/ (tools/baseline.json, not in git).
Files of the public-bond part (PUBLIC_FILES in src/paths.py) are left out, both when recording and
when comparing: the baseline holds HNX files only, so a new public file is no difference, a new file that is
not declared there still is.
Exit code 0 = identical, 1 = differences, 2 = no baseline recorded yet.
"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from src.paths import PUBLIC_FILES, rel  # noqa: E402  (no pandas)

FOLDERS = ["data/staging", "data/manual", "data/interim", "data/final", "data/qa", "output"]
BASELINE = os.path.join(ROOT, "tools", "baseline.json")


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def snapshot(root=ROOT, skip=frozenset(rel(p) for p in PUBLIC_FILES)):
    """Project-relative path -> hash of every file in FOLDERS, without the paths in `skip`."""
    out = {}
    for folder in FOLDERS:
        top = os.path.join(root, *folder.split("/"))
        for dirpath, _, names in os.walk(top):
            for nm in names:
                full = os.path.join(dirpath, nm)
                key = os.path.relpath(full, root).replace(os.sep, "/")
                if key not in skip:
                    out[key] = digest(full)
    return dict(sorted(out.items()))


def compare(base, cur):
    """(missing, new, changed) path lists between a recorded and a current snapshot."""
    missing = sorted(set(base) - set(cur))
    new = sorted(set(cur) - set(base))
    changed = sorted(k for k in set(base) & set(cur) if base[k] != cur[k])
    return missing, new, changed


def main():
    cur = snapshot()
    if "--compare" not in sys.argv[1:]:
        json.dump(cur, open(BASELINE, "w", encoding="utf-8"), indent=1)
        print(f"baseline recorded: {len(cur)} files -> {os.path.relpath(BASELINE, ROOT)}")
        return
    if not os.path.exists(BASELINE):
        print("snapshot compare: no baseline yet (python tools/compare_outputs.py records one)")
        sys.exit(2)
    base = json.load(open(BASELINE, encoding="utf-8"))
    missing, new, changed = compare(base, cur)
    for k in missing:
        print("MISSING ", k)
    for k in new:
        print("NEW     ", k)
    for k in changed:
        print("CHANGED ", k)
    bad = missing or new or changed
    print(f"snapshot compare: {len(cur)} files, {len(changed)} changed, {len(missing)} missing, "
          f"{len(new)} new -> {'DIFFERENT' if bad else 'IDENTICAL'}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
