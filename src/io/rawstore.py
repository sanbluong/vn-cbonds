"""Immutable raw store for everything fetched from cbonds.hnx.vn.

Every HTTP response body (HTML / JSON pages) is kept byte for byte:

    raw/pages/<ab>/<sha256>.<ext>     page / API responses (HTML, JSON)
    raw/files/<ab>/<sha256>.<ext>     downloaded files (kind "attachment")
    raw/manifest.csv                  one row per fetch: url, time, status, sha256, path, ...

Rules:
  * the file name IS the SHA-256 of the file, so any file can be checked on its own
    (Windows:  certutil -hashfile <file> SHA256);
  * nothing is ever overwritten: a blob that already exists is left untouched
    (identical content -> the new manifest row points to the existing file);
  * blobs are written to a temporary name, then renamed, then marked read-only;
  * the manifest is append-only (rows are added, never edited or removed).

The anti-forgery token is removed from the request body before it is logged, and the
request headers / cookies are not logged. The logging HTTP session (RawSession) is in
src/io/web_session.py; this module sends no request.

Fetch runs (`python run.py pull-hnx <list>`, from 2026-12-20; the columns are unchanged):
  * set_name of every row of the run (pages, token renewals, failed requests) = the run id;
  * the run ends with one row kind = "run_end": status ok | failed, error = why it failed,
    resp_headers = JSON {"outputs": {staging path: {"sha256": ..., "rows": ...}}} of the files the run
    wrote; url, path and sha256 are blank (verify skips the row).
A row is read by its kind first: on a run_end row the columns above mean what is written here.
Older fetch rows have no run id; src/io/manifest.py reads them as before.
"""
import csv, hashlib, json, os, re, stat, sys, time, uuid
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlsplit

from src import paths

ROOT = paths.ROOT

FIELDS = [
    "fetch_id", "fetched_at_utc", "fetched_at_local", "elapsed_ms", "script", "kind",
    "method", "url", "final_url", "request_body", "status", "error",
    "content_type", "resp_headers", "bytes", "sha256", "path", "new_blob",
    "file_ref_id", "k", "link_name", "n_links", "set_name", "origin",
]
SECRET_KEYS = {"__RequestVerificationToken"}
KEEP_HEADERS = ("Date", "Last-Modified", "ETag", "Content-Type", "Content-Length",
                "Content-Disposition", "Server")
FOLDER_BY_KIND = {"attachment": "files"}   # everything else -> pages
RUN_END = "run_end"                         # kind of the row that closes a fetch run (see above)


# ---------------------------------------------------------------- helpers
def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def now_stamps(ts=None):
    """(UTC ISO with Z, local ISO with offset) for a POSIX time (default: now)."""
    t = datetime.fromtimestamp(time.time() if ts is None else ts, timezone.utc)
    return (t.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            t.astimezone().isoformat(timespec="seconds"))


def sniff(head):
    """(kind, default extension) from the first bytes, or (None, None)."""
    if head[:4] == b"%PDF":
        return "pdf", ".pdf"
    if head[:4] == b"PK\x03\x04":
        return "zip", ".zip"
    if head[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "ole", ".ole"
    if head[:3] == b"\xff\xd8\xff":
        return "jpg", ".jpg"
    if head[:4] == b"\x89PNG":
        return "png", ".png"
    return None, None


CT_EXT = {"text/html": ".html", "application/json": ".json", "text/json": ".json",
          "text/plain": ".txt", "application/pdf": ".pdf", "text/xml": ".xml",
          "application/xml": ".xml", "text/javascript": ".js", "application/javascript": ".js"}


def pick_ext(data, content_type, url):
    """Extension for a blob: file signature first, then the URL, then the content type."""
    url_ext = os.path.splitext(urlsplit(url).path)[1].lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,5}", url_ext or ""):
        url_ext = ""
    kind, ext = sniff(data[:16])
    if kind == "zip" and url_ext in (".docx", ".xlsx", ".pptx", ".zip"):
        return url_ext
    if kind == "ole" and url_ext in (".doc", ".xls", ".ppt"):
        return url_ext
    if ext:
        return ext
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct in CT_EXT:
        return CT_EXT[ct]
    return url_ext or ".bin"


def scrub_body(data=None, json_=None):
    """Request body as compact JSON text, with the anti-forgery token removed."""
    obj = json_
    if obj is None:
        if data is None:
            return ""
        if isinstance(data, bytes):
            data = data.decode("utf-8", "replace")
        if isinstance(data, str):
            try:
                obj = json.loads(data)
            except ValueError:
                obj = [list(p) for p in parse_qsl(data, keep_blank_values=True)]
        elif isinstance(data, dict):
            obj = data
        else:
            obj = [list(p) for p in data]

    def clean(o):
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items() if k not in SECRET_KEYS}
        if isinstance(o, (list, tuple)):
            out = []
            for x in o:
                if isinstance(x, (list, tuple)) and len(x) == 2 and x[0] in SECRET_KEYS:
                    continue
                out.append(clean(x))
            return out
        return o
    return json.dumps(clean(obj), ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------- append-only CSV
class AppendOnlyCsv:
    """CSV that is only ever appended to. Refuses to run if the header has changed."""

    def __init__(self, path, fields):
        self.path, self.fields, self.rows = path, list(fields), []
        if os.path.exists(path):
            with open(path, newline="", encoding="utf-8-sig") as f:
                r = csv.DictReader(f)
                if r.fieldnames != self.fields:
                    sys.exit(f"{path}: the columns differ from what this script writes.\n"
                             f"Not touching it. Move it aside or ask for a migration.")
                self.rows = list(r)

    def append(self, row):
        row = {k: ("" if row.get(k) is None else row.get(k)) for k in self.fields}
        new = not os.path.exists(self.path)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        for attempt in range(6):
            try:
                # the BOM only goes at the start of a new file (Excel reads UTF-8 correctly then)
                with open(self.path, "a", newline="", encoding="utf-8-sig" if new else "utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=self.fields)
                    if new:
                        w.writeheader()
                    w.writerow(row)
                break
            except PermissionError:
                if attempt == 5:
                    raise SystemExit(f"Cannot write {self.path}: close it in Excel and run again.")
                print(f"   {os.path.basename(self.path)} is locked (open in Excel?), retrying...")
                time.sleep(3)
        self.rows.append(row)
        return row


# ---------------------------------------------------------------- the store
class RawStore:
    MANIFEST = paths.RAW_MANIFEST

    def __init__(self, root=ROOT):
        self.root = root
        self.manifest = AppendOnlyCsv(os.path.join(root, *paths.rel(self.MANIFEST).split("/")), FIELDS)
        self.stats = {"logged": 0, "new_blobs": 0, "new_bytes": 0}

    @property
    def rows(self):
        return self.manifest.rows

    def abspath(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def put(self, data, folder, ext):
        """Store bytes under raw/<folder>/<ab>/<sha256><ext>. Returns (sha256, relpath, is_new)."""
        sha = sha256_bytes(data)
        rel = f"{paths.rel(paths.RAW)}/{folder}/{sha[:2]}/{sha}{ext}"
        full = self.abspath(rel)
        if os.path.exists(full):
            if sha256_file(full) != sha:
                raise RuntimeError(f"{rel} exists but its content does not match its name. "
                                   f"Left untouched; run  python run.py verify-raw.")
            return sha, rel, False
        os.makedirs(os.path.dirname(full), exist_ok=True)
        tmp = f"{full}.part-{uuid.uuid4().hex[:8]}"
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.rename(tmp, full)                     # never replaces an existing file on Windows
        os.chmod(full, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)   # read-only
        self.stats["new_blobs"] += 1
        self.stats["new_bytes"] += len(data)
        return sha, rel, True

    def log(self, **row):
        if not row.get("fetch_id"):
            row["fetch_id"] = uuid.uuid4().hex
        if not row.get("fetched_at_utc"):
            row["fetched_at_utc"], row["fetched_at_local"] = now_stamps()
        r = self.manifest.append(row)
        self.stats["logged"] += 1
        return r

    def blob_ok(self, row):
        """True if the manifest row points to a blob that exists on disk."""
        return bool(row and row.get("path") and os.path.exists(self.abspath(row["path"])))
