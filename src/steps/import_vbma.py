"""On-request step 'import-vbma': the VBMA history file (Excel) -> raw/public/files/.

    python run.py import-vbma <file> --note="<who gave it, when, terms of use>" [--corrected [--sheet=NAME] [--partial]] [--dry]

--corrected: the file is a hand-corrected copy of the VBMA file (early buyback dates typed over the maturity
dates; rules: src/transform/vbma_workbook.py). It is logged under its own script name (vbma_corrected_import), so
the history file stays the one parse-public reads the issues from. --sheet: the sheet to read (default the
first); --partial: the sheet holds only the corrected rows, not every row of the history file. Both are
kept in the row's resp_headers. parse-public takes, for each file name, its latest such import.

The file is copied byte for byte into raw/public/files/<ab>/<sha256>.<ext> (read-only, never overwritten) and
logged in raw/public/manifest.csv as one run: a kind = import row (url blank, link_name = the original file
name, resp_headers = {"note": ...}) and a run_end row. --note is required: the row says where the
file comes from and its terms of use. The file never goes to git. --dry prints the file's size and SHA-256 and
whether it is already stored; it writes nothing. No request is sent.
"""
import os
import sys

from src import paths
from src.step import Step

STEP = Step("import-vbma", on_request=True)
SCRIPT = "vbma_import"
CORRECTED_SCRIPT = "vbma_corrected_import"
USAGE = ('usage: python run.py import-vbma <file> --note="who gave it, when, terms of use" [--corrected [--sheet=NAME] [--partial]] '
         '[--dry]')


def parse_args(argv):
    """argv -> (file path, note, dry, corr, sheet, partial). Stops on a missing file or note, or anything unknown."""
    def stop(why):
        raise SystemExit(f"import-vbma: {why}\n{USAGE}")
    files = [a for a in argv if not a.startswith("--")]
    flags = [a for a in argv if a.startswith("--")]
    if len(files) != 1:
        stop("give exactly one file")
    note, dry, corr, sheet, partial, seen = "", False, False, "", False, set()
    for a in flags:
        flag = a.split("=", 1)[0]
        if flag in seen:
            stop(f"{flag} given twice")
        seen.add(flag)
        if a == "--dry":
            dry = True
        elif a == "--corrected":
            corr = True
        elif a == "--partial":
            partial = True
        elif a.startswith("--sheet="):
            sheet = a[len("--sheet="):].strip()
        elif a.startswith("--note="):
            note = a[len("--note="):].strip()
        else:
            stop(f"unknown argument '{a}'")
    if (sheet or partial) and not corr:
        stop("--sheet and --partial go with --corrected")
    if not note:
        stop("--note is required (who gave the file, when, terms of use)")
    if not os.path.isfile(files[0]):
        stop(f"no such file: {files[0]}")
    return files[0], note, dry, corr, sheet, partial


def ext_of(data, name):
    """.xlsx for an Excel 2007+ file whatever its name says (the VBMA file came named .csv), else the name's."""
    if data[:4] == b"PK\x03\x04" and b"xl/" in data[:4096]:
        return ".xlsx"
    return os.path.splitext(name)[1].lower() or ".bin"


def stored(sha, manifest=None):
    """Manifest rows of raw/public/ that already hold this content."""
    path = manifest or paths.RAW_PUBLIC_MANIFEST
    if not os.path.exists(path):
        return []
    import csv
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [r for r in csv.DictReader(f) if r["sha256"] == sha]


def main():
    path, note, dry, corr, sheet, partial = parse_args(sys.argv[1:])
    script = CORRECTED_SCRIPT if corr else SCRIPT
    from src.io.rawstore import sha256_bytes
    data = open(path, "rb").read()
    sha, ext = sha256_bytes(data), ext_of(data, path)
    same = stored(sha)
    print(f"{'DRY RUN: ' if dry else ''}import-vbma{' --corrected' if corr else ''}{f' sheet {sheet}' if sheet else ''}{' (partial)' if partial else ''} "
          f"{os.path.basename(path)}: {len(data):,} bytes, "
          f"stored as {ext}, sha256 {sha}")
    if same:
        print(f"  already in raw/public/ ({len(same)} row(s), first {same[0]['fetched_at_local']}): "
              "a new import row would point to the same file")
    if dry:
        print("  nothing written")
        return

    import json
    import uuid

    from src.io.public_rawstore import IMPORT, PublicRawStore
    from src.io.rawstore import RUN_END
    store = PublicRawStore()
    run_id = uuid.uuid4().hex
    sha, rel, new = store.put(data, "files", ext)
    store.log(script=script, kind=IMPORT, method="", url="", status="200", bytes=len(data), sha256=sha,
              path=rel, new_blob=str(new), link_name=os.path.basename(path), set_name=run_id, origin="import",
              resp_headers=json.dumps({"note": note, **({"sheet": sheet} if sheet else {}),
                                                       **({"partial": True} if partial else {})}, ensure_ascii=False))
    store.log(script=script, kind=RUN_END, status="ok", set_name=run_id,
              resp_headers=json.dumps({"outputs": {}}, ensure_ascii=False))
    print(f"  -> {rel} ({'new file' if new else 'same content already stored'}), run {run_id}")


if __name__ == "__main__":
    main()
