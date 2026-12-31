"""On-request step 'update': pull the newest data of the three sources, then rebuild (REQUESTS TO HNX, VSDC AND VBMA).

    python run.py update --dry     # run the checks, show what would be pulled, stop: no request
    python run.py update           # the same, ask, pull, rebuild, show what changed and what waits for a person

The four HNX lists count as one source: when one fails, data/staging/ is put back as it was and the update stops. A
pull that is cut off (power, window closed) is put right by the next update. bond_list comes last because the date of
the HNX data is that of its last complete pull. When VSDC or VBMA fails, its last good copy stays in use. VSDC and VBMA
are pulled only when the project already holds their data; the VBMA Excel file never is (python run.py import-vbma).

Exit code: 0 = done, 1 = stopped or failed, 2 = wrong argument.
"""
import subprocess
import sys

from src import paths as P
from src.step import Step

STEP = Step("update", on_request=True)

USAGE = "usage: python run.py update [--dry]"
PULL_HNX, PULL_PUBLIC = "src.steps.pull_hnx", "src.steps.pull_public"
MARGIN_DAYS = 30      # cbonds reads a window of days: it must reach back past the last pull
REMINDERS_SHOWN = 5


def parse_args(argv):
    """argv after 'update' -> dry."""
    if argv in ([], ["--dry"]):
        return bool(argv)
    print(f"update: unknown argument '{' '.join(argv)}'\n{USAGE}", file=sys.stderr)
    sys.exit(2)


# ---------------------------------------------------------------- before the first request
def check_code():
    """The unit tests, and the recorded results on the data before the pull."""
    for command in (["-m", "pytest", "-q", "tests"], ["run.py", "selftest"]):
        print(f"\n=== python {' '.join(command)}", flush=True)
        if subprocess.call([sys.executable, *command], cwd=P.ROOT):
            sys.exit(f"stopped before any request: python {' '.join(command)} failed. (selftest also differs when the last "
                     "update brought new data: look at the differences, then run python run.py selftest --record)")


def cbonds_window():
    """Arguments of `pull-hnx cbonds`: a longer window when the last pull is older than the usual one covers."""
    import datetime as dt

    from src.io.manifest import snapshot_date
    from src.io.web_cbonds import LOOKBACK_DAYS
    needed = (dt.date.today() - snapshot_date("cbonds")).days + MARGIN_DAYS
    return [f"--days={needed}"] if needed > LOOKBACK_DAYS else []


def hnx_pulls():
    return [["company_list"], ["news_list"], ["cbonds", *cbonds_window()], ["bond_list"]]


def public_pulls():
    import os

    from src.io.tables import read_csv
    if not os.path.exists(P.VBMA_MONTHLY_HEADLINE):
        return []
    return [["vsdc"], ["vbma", f"--since={read_csv(P.VBMA_MONTHLY_HEADLINE)['report_month'].max()}"]]


def show_plan():
    from src.pipeline import run_module
    for module, pulls in ((PULL_HNX, hnx_pulls()), (PULL_PUBLIC, public_pulls())):
        for args in pulls:
            if run_module(module, [*args, "--dry"]):
                sys.exit("stopped before any request: the plan could not be shown")


# ---------------------------------------------------------------- the pulls
def pull_hnx():
    """The four lists, or none of them."""
    from src.io import staging_backup
    from src.pipeline import run_module
    pulls = hnx_pulls()
    staging_backup.backup_staging()
    complete = False
    try:
        for args in pulls:
            if run_module(PULL_HNX, args):
                sys.exit(f"HNX {args[0]} was not pulled: data/staging/ is as before, nothing was rebuilt")
        complete = True
    finally:                                 # also on Ctrl+C
        if complete:
            staging_backup.drop_staging_backup()
        else:
            staging_backup.restore_staging()


def pull_public():
    from src.pipeline import run_module
    for args in public_pulls():
        if run_module(PULL_PUBLIC, args):
            print(f"WARNING: {args[0].upper()} was not pulled: its last good copy stays in use")


# ---------------------------------------------------------------- after the rebuild
def check_data():
    """The hard limits of selftest and the rules on the built tables."""
    import os

    import pandas as pd

    from src.io.tables import read_csv
    from src.selftest import check_hard
    from src.transform.quality_rules import table_errors
    check_hard()
    tables = {"bond_master": read_csv(P.BOND_MASTER), "bond_month": pd.read_parquet(P.BOND_MONTH),
              "terms_history": read_csv(P.TERMS_HISTORY), "payment_ledger": read_csv(P.LEDGER)}
    if os.path.exists(P.MARKET_BOND_MONTH):
        tables["market_bond_month"] = pd.read_parquet(P.MARKET_BOND_MONTH)
    errors = table_errors(tables)
    if errors:
        sys.exit("the built tables break a rule:\n  " + "\n  ".join(errors))


def report():
    """What changed since the recorded results, and what waits for a person."""
    import os

    from src.io.tables import read_csv
    from src.selftest import changed_metrics
    from src.transform import late_status
    from src.transform import quality_rules as Q
    print("\nKey results that differ from the recorded ones:")
    print("\n".join(f"  {line}" for line in changed_metrics()) or "  none")
    answers = late_status.as_table(read_csv(P.LATE_STATUS))
    match = read_csv(P.PUBLIC_MATCH) if os.path.exists(P.PUBLIC_MATCH) else None
    items = Q.review_items(answers, read_csv(P.ISSUERS), read_csv(P.HNX_CORRECTIONS), match)
    print_reminders([i for i in items if i.severity is Q.Severity.REMIND])
    to_check = [i for i in items if i.severity is Q.Severity.CHECK]
    if to_check:
        print(f"\nTO CHECK: {len(to_check)} bonds in {Q.LATE_STATUS}. Until they are answered, the dashboard may be wrong about them.")
        print("\n".join(f"  {x}" for x in late_status.to_do(answers)))
        print("Read the notices, fill in status (late, paid, or same = nothing changes) and save, then: python run.py rebuild\n"
              "How to fill it in: data/manual/README.md")


def print_reminders(items):
    kinds = {}
    for i in items:
        kinds.setdefault((i.kind, i.file), []).append(i)
    print("\nReminders: " + ("" if kinds else "none"))
    for (kind, file), rows in kinds.items():
        print(f"  {kind}: {len(rows)} in {file}")
        for i in rows[:REMINDERS_SHOWN]:
            print(f"      {i.key}: {i.detail}")
        if len(rows) > REMINDERS_SHOWN:
            print(f"      ... and {len(rows) - REMINDERS_SHOWN} more")


def main():
    from src import pipeline
    from src.cli import ask_yes
    from src.io import staging_backup
    dry = parse_args(sys.argv[1:])
    if not dry:
        print(staging_backup.recover_staging() or "no unfinished pull")
    check_code()
    show_plan()
    if dry:
        return
    if not ask_yes("Send these requests to HNX, VSDC and VBMA?"):
        sys.exit("not approved: no request was sent")
    pull_hnx()
    pull_public()
    pipeline.rebuild(False)
    check_data()
    report()


if __name__ == "__main__":
    main()
