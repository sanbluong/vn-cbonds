"""The copy of data/staging/ kept while an update pulls the HNX lists, so that a failed pull leaves the tables whole.

The folder appears and disappears with one rename: a power cut never leaves half a copy that looks whole.
"""
import datetime as dt
import os
import shutil

from src import paths as P
from src.io.rawstore import RUN_END
from src.io.tables import write_text

TAKEN_AT = "taken_at.txt"


def _unfinished():
    return P.STAGING_BACKUP + ".part", P.STAGING_BACKUP + ".old"


def _clear_unfinished():
    for path in _unfinished():
        if os.path.isdir(path):
            shutil.rmtree(path)


def backup_staging():
    """Copy data/staging/ with the file times (so that no step looks stale after a restore)."""
    _clear_unfinished()
    part = _unfinished()[0]
    shutil.copytree(P.STAGING, os.path.join(part, "staging"))
    write_text(os.path.join(part, TAKEN_AT), dt.datetime.now(dt.timezone.utc).isoformat())
    os.rename(part, P.STAGING_BACKUP)


def drop_staging_backup():
    os.rename(P.STAGING_BACKUP, _unfinished()[1])
    _clear_unfinished()


def restore_staging():
    """Put data/staging/ back as it was, every file, then drop the copy. Can be run again after an interruption."""
    source = os.path.join(P.STAGING_BACKUP, "staging")
    kept = set(os.listdir(source))
    for name in kept:
        part = os.path.join(P.STAGING, name + ".part")
        shutil.copy2(os.path.join(source, name), part)
        os.replace(part, os.path.join(P.STAGING, name))
    for name in set(os.listdir(P.STAGING)) - kept:         # written by the failed fetch
        os.remove(os.path.join(P.STAGING, name))
    drop_staging_backup()


def recover_staging():
    """After a fetch that was cut off: put the old tables back, unless the four HNX lists had all been fetched
    (bond_list comes last). -> what was done, '' when there was nothing to do."""
    _clear_unfinished()
    if not os.path.isdir(P.STAGING_BACKUP):
        return ""
    with open(os.path.join(P.STAGING_BACKUP, TAKEN_AT), encoding="utf-8") as f:
        taken = dt.datetime.fromisoformat(f.read().strip())
    if _bond_list_fetched_after(taken):
        drop_staging_backup()
        return "the last update was cut off after the four HNX lists were fetched: the new tables are kept"
    restore_staging()
    return "the last update was cut off while fetching HNX: data/staging/ was put back as it was before"


def _bond_list_fetched_after(moment):
    from src.io.manifest import read_manifest
    m = read_manifest()
    ends = m[m["script"].eq("bond_list") & m["kind"].eq(RUN_END) & m["status"].eq("ok")]
    return any(dt.datetime.fromisoformat(t) > moment for t in ends["fetched_at_utc"])
