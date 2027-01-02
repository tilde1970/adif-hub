"""Automatic database backups and the "rebuild the database" request.

Backups live in ``backups/`` next to the database.  The newest ``KEEP`` daily
ones stay, and apart from them the newest ``KEEP`` made before data was changed
or deleted (``…_vor.db``), so that a week of daily copies does not push those out.
A rebuild is only *requested* by the GUI and carried out at the next start,
when no source is running that could write its fetch markers again.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

KEEP = 7
_REBUILD_FLAG = "rebuild_requested"
# What the sources remember about earlier fetches.  The upload tracking
# databases are deliberately not listed: nothing may be uploaded twice.
FETCH_MARKERS = (
    "lotw_since.txt", "lotw_last_poll.txt",
    "eqsl_since.txt", "eqsl_last_poll.txt",
    "lotw_last_full.txt", "eqsl_last_full.txt",
    "qrz_last_logid.txt", "qrz_logbook_last_poll.txt",
    "wavelog_last_fetchid.txt", "wavelog_source_last_poll.txt",
)
# Fetch LoTW and eQSL from the very beginning; without a date they would only
# go back "since_days".
_SINCE_FILES = ("lotw_since.txt", "eqsl_since.txt")
_EPOCH_DATE = "1970-01-01"


def backup_database(db_path: Path, before_change: bool = False) -> Path | None:
    """Copy the database into ``backups/``; None if it holds no QSOs.

    Raises on failure, so that callers never delete data without a copy.
    """
    db_path = Path(db_path)
    if not db_path.exists():
        return None
    source = sqlite3.connect(str(db_path), timeout=5)
    try:
        if not source.execute("SELECT COUNT(*) FROM qsos").fetchone()[0]:
            return None     # would only push a useful backup out
        folder = db_path.parent / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        suffix = "_vor" if before_change else ""
        path = folder / f"{db_path.stem}_{datetime.now():%Y%m%d_%H%M%S_%f}{suffix}.db"
        partial = path.with_suffix(".tmp")
        target = sqlite3.connect(str(partial))
        try:
            source.backup(target)   # includes what is still in the WAL file
        finally:
            target.close()
        partial.replace(path)
    finally:
        source.close()
    pool = [p for p in _backups(db_path)
            if p.stem.endswith("_vor") == before_change]
    for old in pool[:-KEEP]:
        old.unlink()
    log.info("Datenbank gesichert: %s", path)
    return path


def _backups(db_path: Path) -> list[Path]:
    """Existing backups, oldest first."""
    return sorted((db_path.parent / "backups").glob(f"{db_path.stem}_*.db"))


def daily_backup(db_path: Path) -> None:
    """Back up once a day; a failure must not stop the program."""
    today = f"{Path(db_path).stem}_{datetime.now():%Y%m%d}_"
    try:
        if not any(p.name.startswith(today) for p in _backups(Path(db_path))):
            backup_database(db_path)
    except Exception:
        log.exception("Tägliche Datenbank-Sicherung fehlgeschlagen")


def request_rebuild(db_path: Path) -> None:
    (Path(db_path).parent / _REBUILD_FLAG).touch()


def run_requested_rebuild(db_path: Path, state_dir: Path | None = None) -> bool:
    """If requested: back up, delete database and fetch markers.

    Call before the database is opened.  Without a successful backup
    nothing is deleted.
    """
    db_path = Path(db_path)
    flag = db_path.parent / _REBUILD_FLAG
    if not flag.exists():
        return False
    flag.unlink()           # one attempt only, never a loop
    try:
        backup_database(db_path, before_change=True)
    except Exception:
        log.exception("Neuaufbau abgebrochen: Sicherung fehlgeschlagen")
        return False
    state_dir = state_dir or Path.home() / ".local" / "share" / "adif_hub"
    for path in [db_path.with_name(db_path.name + s) for s in ("", "-wal", "-shm")] \
            + [state_dir / name for name in FETCH_MARKERS]:
        path.unlink(missing_ok=True)
    for name in _SINCE_FILES:
        (state_dir / name).write_text(_EPOCH_DATE)
    log.info("Datenbank wird neu aufgebaut")
    return True
