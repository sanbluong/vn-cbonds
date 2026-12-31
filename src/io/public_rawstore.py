"""Raw store of the public-bond sources (VSDC, VBMA): raw/public/.

Same rules as raw/ (src/io/rawstore.py: file name = SHA-256, never overwritten, read-only blobs, append-only
manifest with the same columns), but its own manifest and its own blob folders:

    raw/public/manifest.csv
    raw/public/pages/<ab>/<sha256>.<ext>     list and detail pages (HTML)
    raw/public/files/<ab>/<sha256>.<ext>     PDF reports, imported files

Why apart from raw/manifest.csv: several HNX steps take raw/manifest.csv as an input, so a row added there would
make them stale. `verify-raw` scans
raw/pages and raw/files only, so it does not see raw/public/.

Row conventions on top of rawstore.py:
  * a request is told apart by method + url + request_body (a VSDC list page is POST /vi/ibl/search with the
    page number in the body); session tokens travel in request headers, which are never logged;
  * kind = "import": a file handed over by a person (the VBMA history file). url is blank, link_name = the
    file's original name, resp_headers = JSON {"note": who gave it, when, terms of use}.
"""
import os

from src import paths
from src.io.rawstore import RawStore

IMPORT = "import"     # kind of a row for a file handed over by a person


class PublicRawStore(RawStore):
    MANIFEST = paths.RAW_PUBLIC_MANIFEST

    def put(self, data, folder, ext):
        """Store bytes under raw/public/<folder>/<ab>/<sha256><ext>. Returns (sha256, relpath, is_new)."""
        sub = os.path.relpath(paths.RAW_PUBLIC, paths.RAW).replace(os.sep, "/")
        return super().put(data, f"{sub}/{folder}", ext)


def latest_by_key(m, script, kind, key):
    """For a source fetched in parts (VBMA monthly reports: one run per --since), the row of each `key` value
    (e.g. link_name = report month) from the latest run of `script` that ended ok and holds it. Rows of runs
    without a run_end ok row are never taken. `m` = the manifest as text (src.io.manifest.read_manifest).
    Returns the chosen rows in key order."""
    from src.io.rawstore import RUN_END
    s = m[m["script"].eq(script)]
    ok_runs = list(s.loc[s["kind"].eq(RUN_END) & s["status"].eq("ok") & s["set_name"].ne(""), "set_name"])
    rows = s[s["set_name"].isin(ok_runs) & s["kind"].eq(kind) & s["status"].eq("200") & s[key].ne("")]
    rank = {r: i for i, r in enumerate(ok_runs)}
    rows = rows.assign(_rank=rows["set_name"].map(rank)).sort_values(["_rank"], kind="stable")
    return rows.drop_duplicates(key, keep="last").sort_values(key, kind="stable").drop(columns="_rank")


def pdf_pages(path):
    """Text layer of each page of a PDF (PyMuPDF)."""
    import pymupdf
    doc = pymupdf.open(path)
    try:
        return [page.get_text("text") or "" for page in doc]
    finally:
        doc.close()
