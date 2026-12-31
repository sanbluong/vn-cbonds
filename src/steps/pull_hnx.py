"""On-request step 'pull-hnx': HNX lists -> raw/ + data/staging/ (REQUESTS TO HNX).

Runs one of the list scrapers (src/io/web_*.py) with raw capture switched on: the scraper gets a
RawSession, so every page / API response it receives is also kept byte for byte in raw/ and
logged in raw/manifest.csv. The scraper writes its CSV to data/staging/.

Usage (Anaconda prompt, folder hnx):
    python run.py pull-hnx company_list
    python run.py pull-hnx bond_list
    python run.py pull-hnx news_list
    python run.py pull-hnx cbonds            # cbonds only: --full, --days=N (N > 0; not with --full)
    python run.py pull-hnx <list> --dry      # show what would be fetched: no request, no file written

Every argument is checked before anything else happens: an unknown, repeated or misspelt flag stops the
run, so a typo never sends requests. --dry reads raw/manifest.csv and data/staging/ only, then stops; it
opens no session and creates no folder or file.

Each run gets a run id, written on every manifest row it logs, and ends with one row kind = run_end
(status ok or failed, and the staging files it wrote with their SHA-256 and rows): see src/io/rawstore.py.
The run_end row is written whatever happens (error, Ctrl+C); only a killed process leaves a run without one,
and src/io/manifest.py never takes such a run as complete.

List pages are snapshots: each run stores what the server returned that day. A response
that is byte-identical to one already stored is not written again; the new manifest row
points to the existing file.
"""
import importlib
import os
import sys

from src import paths
from src.step import Step

STEP = Step("pull-hnx", on_request=True)

SCRIPTS = ("company_list", "bond_list", "news_list", "cbonds")
OPTIONS = {"cbonds": ("--full", "--days")}     # flags passed on to the scraper; --dry is valid for every list
USAGE = ("usage: python run.py pull-hnx {" + "|".join(SCRIPTS) + "} [--dry]\n"
         "       python run.py pull-hnx cbonds [--full | --days=N] [--dry]")


def parse_args(argv):
    """argv after 'pull-hnx' -> (list name, arguments for the scraper, dry). Stops (SystemExit with a message)
    on a missing or unknown list, an unknown, repeated or misplaced flag, a bad --days value, or
    --full with --days."""
    def stop(why):
        raise SystemExit(f"pull-hnx: {why}\n{USAGE}")
    if not argv or argv[0] not in SCRIPTS:
        stop("which list?" if not argv else f"unknown list '{argv[0]}'")
    name, rest = argv[0], argv[1:]
    allowed = OPTIONS.get(name, ())
    seen, passed, dry = set(), [], False
    for a in rest:
        flag = a.split("=", 1)[0]
        if flag in seen:
            stop(f"{flag} given twice")
        seen.add(flag)
        if a == "--dry":
            dry = True
        elif a == "--full" and "--full" in allowed:
            passed.append(a)
        elif flag == "--days" and "--days" in allowed:
            value = a[len("--days="):] if a.startswith("--days=") else ""
            if not (value.isdigit() and int(value) > 0):
                stop(f"--days needs a whole number of days above 0, written --days=N (got '{a}')")
            passed.append(a)
        elif flag in ("--full", "--days") and flag not in allowed:
            stop(f"{flag} is for cbonds only")
        else:
            stop(f"unknown argument '{a}'")
    if "--full" in seen and "--days" in seen:
        stop("--full fetches everything: --days has no meaning with it")
    return name, passed, dry


def _rows(path):
    """Data rows of a staging CSV (a cell may hold a line break), or None when the file does not exist."""
    if not os.path.exists(path):
        return None
    import csv
    with open(path, encoding="utf-8-sig", newline="") as f:
        return max(sum(1 for _ in csv.reader(f)) - 1, 0)


def staging_files(name):
    """The data/staging/ files a fetch of `name` may replace."""
    if name == "bond_list":
        return [paths.BOND_LIST]
    if name == "company_list":
        return [paths.COMPANY_LIST]
    if name == "news_list":
        from src.io.web_news_list import TABLES
        return [paths.staging(f"{t}.csv") for t in TABLES.values()]
    from src.io.web_cbonds import SKIP_CONTAINERS, TAB_BY_CONTAINER
    return [paths.staging(f"{t}.csv") for c, t in TAB_BY_CONTAINER.items() if c not in SKIP_CONTAINERS]


def dry_run(name, passed):
    """Print what `pull-hnx name` would do. Reads raw/manifest.csv and data/staging/ only."""
    print(f"DRY RUN: pull-hnx {name} {' '.join(passed)}".rstrip())
    print("  no session is opened and no request is sent; nothing is written")
    if name == "cbonds":
        from src.io.web_cbonds import LOOKBACK_DAYS
        if "--full" in passed:
            print("  mode: full (every table fetched again from its first page)")
        else:
            days = next((int(a.split("=", 1)[1]) for a in passed if a.startswith("--days=")), LOOKBACK_DAYS)
            print(f"  mode: incremental: rows posted in the last {days} days replace the same window of each "
                  "existing file; a table with no file yet, or read from the main page, is fetched in full")
    else:
        print("  mode: full (the whole list, every page)")
    pages, when = None, None
    if os.path.exists(paths.RAW_MANIFEST):
        from src.io.manifest import last_fetch_run
        pages, when = last_fetch_run(name)
    if pages is None:
        print("  last run: none in raw/manifest.csv")
    else:
        print(f"  last run: {when}, {len(pages)} list pages answered (POST, status 200). For reference only: the "
              "next run may send a different number (cbonds finds the paging of each table on its first page)")
    print("  data/staging/ files it may replace:")
    for p in staging_files(name):
        n = _rows(p)
        print(f"    {paths.rel(p)}: " + ("no file yet" if n is None else f"{n} rows now"))


def _stamp(path):
    st = os.stat(path) if os.path.exists(path) else None
    return (st.st_size, st.st_mtime_ns) if st else None


def watched_files(name):
    """Files a fetch of `name` may write: its staging files, and every file now in data/staging/ (a table HNX adds
    is written under a name no list here knows, e.g. cbonds table_<k>.csv)."""
    import glob
    now = {p for p in glob.glob(os.path.join(paths.STAGING, "*")) if os.path.isfile(p) and ".part" not in p}
    return sorted(set(staging_files(name)) | now)


def written_outputs(files, before):
    """{project-relative path: {"sha256", "rows"}} of the files that changed since `before` ({path: _stamp})."""
    from src.io.rawstore import sha256_file
    return {paths.rel(p): {"sha256": sha256_file(p), "rows": _rows(p)}
            for p in files if os.path.exists(p) and _stamp(p) != before.get(p)}


def run_status(exc):
    """'ok' or 'failed' and the error text, from the exception that ended the scraper (None: it returned)."""
    if exc is None or (isinstance(exc, SystemExit) and exc.code in (None, 0)):
        return "ok", ""
    return "failed", f"{type(exc).__name__}: {exc}"[:500]


def recorded_run(store, name, script, argv, outputs=dict, facts=None):
    """Run the fetcher src/io/web_<name>.py with raw capture into `store`: a run id on every row and one run_end row at
    the end, written whatever happens. script = its name in the manifest; outputs() -> the files the run wrote;
    facts = more to note on the run_end row. Also the run of `pull-public`. Call secure_ssl() first."""
    import json
    import uuid

    from src.io.rawstore import RUN_END
    from src.io.web_session import USER_AGENT, RawSession
    fetcher = importlib.import_module(f"src.io.web_{name}")
    run_id = uuid.uuid4().hex
    session = RawSession(store, script=script, run_id=run_id)
    session.headers.update({"User-Agent": USER_AGENT})
    print(f"raw capture on: {paths.rel(store.MANIFEST)} ({len(store.rows)} rows before this run, run id {run_id})")
    exc = None
    try:
        fetcher.main(session=session, argv=argv)
    except BaseException as e:            # SystemExit, Ctrl+C, errors: recorded, then passed on
        exc = e
        raise
    finally:
        status, error = run_status(exc)
        written = outputs()
        store.log(script=script, kind=RUN_END, status=status, error=error, set_name=run_id,
                  resp_headers=json.dumps({"outputs": written, **(facts or {})}, ensure_ascii=False, sort_keys=True))
        print(f"\nrun {run_id}: {status}; files written under data/: {', '.join(written) or 'none'}")
        st = store.stats
        print(f"\nraw: {st['logged']} responses logged, {st['new_blobs']} new files "
              f"({st['new_bytes'] / 1e6:.1f} MB), the rest identical to files already stored")


def main():
    name, passed, dry = parse_args(sys.argv[1:])
    if dry:
        dry_run(name, passed)
        return

    from src.io.web_ssl import secure_ssl
    secure_ssl()
    from src.io.rawstore import RawStore
    paths.ensure_dirs()
    before = {p: _stamp(p) for p in watched_files(name)}
    recorded_run(RawStore(), name, name, passed,
                 outputs=lambda: written_outputs(sorted(set(watched_files(name)) | set(before)), before))


if __name__ == "__main__":
    main()
