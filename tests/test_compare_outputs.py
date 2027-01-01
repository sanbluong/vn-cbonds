"""tools/compare_outputs.py: public-bond files are left out of the HNX baseline, nothing else is."""
import importlib.util
import os

from src import paths

SPEC = importlib.util.spec_from_file_location(
    "compare_outputs", os.path.join(paths.ROOT, "tools", "compare_outputs.py"))
snap = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(snap)


def write(root, rel, text):
    full = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(text)


def test_declared_public_file_is_no_difference(tmp_path):
    root = str(tmp_path)
    write(root, "data/final/private_bond_master.csv", "a\n1\n")
    skip = {"data/final/public_bond_master.csv"}
    base = snap.snapshot(root, skip)
    write(root, "data/final/public_bond_master.csv", "b\n2\n")
    assert snap.compare(base, snap.snapshot(root, skip)) == ([], [], [])


def test_undeclared_new_file_and_changed_hnx_file_are_differences(tmp_path):
    root = str(tmp_path)
    write(root, "data/final/private_bond_master.csv", "a\n1\n")
    skip = {"data/final/public_bond_master.csv"}
    base = snap.snapshot(root, skip)
    write(root, "data/final/other.csv", "x\n")
    write(root, "data/final/private_bond_master.csv", "a\n2\n")
    missing, new, changed = snap.compare(base, snap.snapshot(root, skip))
    assert (missing, new, changed) == ([], ["data/final/other.csv"], ["data/final/private_bond_master.csv"])


def test_public_files_are_declared_under_data():
    for p in paths.PUBLIC_FILES:
        assert paths.rel(p).startswith("data/"), p
