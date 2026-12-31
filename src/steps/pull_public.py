"""On-request step 'pull-public': VSDC / VBMA pages -> raw/public/ (REQUESTS TO VSDC OR VBMA).

    python run.py pull-public vsdc [--list-only] [--dry]     # VSDC public bond list + one detail page per bond
    python run.py pull-public vbma --since=YYYY-MM [--dry]   # VBMA monthly report PDFs from that month on

Every argument is checked before anything else: an unknown, repeated or misspelt flag stops the run. --dry
reads raw/public/manifest.csv only and prints the plan: no session, no request, no folder or file created.

Same run protocol as `pull-hnx` (src/steps/pull_hnx.py): a run id on every row, one kind = run_end row
at the end (status ok / failed), written whatever happens. The pages are kept in raw/public/
(src/io/public_rawstore.py), never in raw/manifest.csv. This step writes nothing under data/: the
parse-public step reads the pages of the last run that ended ok.
"""
import re
import sys

from src import paths
from src.step import Step

STEP = Step("pull-public", on_request=True)

SOURCES = ("vsdc", "vbma")
SCRIPT = {"vsdc": "vsdc", "vbma": "vbma_monthly"}        # script column of raw/public/manifest.csv
USAGE = ("usage: python run.py pull-public vsdc [--list-only] [--dry]\n"
         "       python run.py pull-public vbma --since=YYYY-MM [--dry]")


def parse_args(argv):
    """argv after 'pull-public' -> (source, arguments for the fetcher, dry). Stops with a message on anything
    unknown, repeated or misplaced, a bad --since, or vbma without --since."""
    def stop(why):
        raise SystemExit(f"pull-public: {why}\n{USAGE}")
    if not argv or argv[0] not in SOURCES:
        stop("which source?" if not argv else f"unknown source '{argv[0]}'")
    src, rest = argv[0], argv[1:]
    seen, passed, dry = set(), [], False
    for a in rest:
        flag = a.split("=", 1)[0]
        if flag in seen:
            stop(f"{flag} given twice")
        seen.add(flag)
        if a == "--dry":
            dry = True
        elif a == "--list-only" and src == "vsdc":
            passed.append(a)
        elif flag == "--since" and src == "vbma":
            value = a[len("--since="):] if a.startswith("--since=") else ""
            if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", value):
                stop(f"--since needs a month written --since=YYYY-MM (got '{a}')")
            passed.append(a)
        elif flag in ("--list-only", "--since"):
            stop(f"{flag} is not an option of {src}")
        else:
            stop(f"unknown argument '{a}'")
    if src == "vbma" and "--since" not in seen:
        stop("vbma needs --since=YYYY-MM (the first report month to fetch)")
    return src, passed, dry


def dry_run(src, passed, manifest=None):
    print(f"DRY RUN: pull-public {src} {' '.join(passed)}".rstrip())
    print("  no session is opened and no request is sent; nothing is written")
    from src.io.manifest import last_run
    run, when = last_run(SCRIPT[src], manifest or paths.RAW_PUBLIC_MANIFEST)
    if src == "vsdc":
        from src.io.web_vsdc import PAUSE, plan
        n = None
        if run is not None:
            n = int(run["url"].str.contains("/s-detail/").sum())
        print("  sends: 1 GET of the list page (token), the list pages of bond type 5 (10 rows each), "
              + ("no detail page (--list-only)" if "--list-only" in passed else "1 GET per bond detail page"))
        if n is None:
            print("  last run: none in raw/public/manifest.csv; on 2026-12-20 the list had 212 bonds: "
                  "1 + 22 + 212 = 235 requests")
        else:
            g, s, d = plan(n, "--list-only" in passed)
            print(f"  last run: {when}, {n} detail pages; same list size now: {g} + {s} + {d} = {g + s + d} requests")
        print(f"  {PAUSE} s between requests")
    else:
        from src.io.web_vbma import MAX_PAGES, PAUSE, since_of
        print(f"  sends: list pages (newest first, at most {MAX_PAGES}) until one reaches a month before "
              f"{since_of(passed)}, then 1 GET per report PDF from {since_of(passed)} on; {PAUSE} s between requests")
        if run is None:
            print("  last run: none in raw/public/manifest.csv")
        else:
            pdfs = run[run["kind"].eq("attachment") & run["status"].eq("200")]
            print(f"  last run: {when}, {len(pdfs)} PDFs: {', '.join(pdfs['link_name'])}")
    print(f"  writes: raw/public/ only ({paths.rel(paths.RAW_PUBLIC_MANIFEST)} and its pages/files folders)")


def main():
    src, passed, dry = parse_args(sys.argv[1:])
    if dry:
        dry_run(src, passed)
        return

    from src.io.web_ssl import secure_ssl
    secure_ssl()
    from src.io.public_rawstore import PublicRawStore
    from src.steps.pull_hnx import recorded_run
    recorded_run(PublicRawStore(), src, SCRIPT[src], passed, facts={"argv": passed})


if __name__ == "__main__":
    main()
