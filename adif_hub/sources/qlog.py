"""QLog source — polls a QLog SQLite database for new QSOs.

QLog stores its log in ~/.local/share/hamradio/QLog/qlog.db.
The main table is `contacts` with an `id` primary key and ISO-8601
timestamps in `start_time` / `end_time`.

Update detection strategy
-------------------------
QLog has no `updated_at` column (confirmed through migration_001–037).
We therefore use a hash-based sliding-window approach:

* On each poll we re-read the last RESCAN_WINDOW contacts (by id).
* For each contact we compute a lightweight hash over all its columns.
* If the hash differs from the previously stored one the contact was
  edited in QLog; we post it as _from_update=True / _live=False so the
  hub store merges the new field values.
* The window is intentionally small (default 500) so the re-scan is fast
  even for large logs.  Users typically enrich only recent QSOs.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
import threading
import time
from datetime import timezone, datetime
from pathlib import Path

from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseSource

log = logging.getLogger(__name__)

_DEFAULT_DB = Path.home() / ".local" / "share" / "hamradio" / "QLog" / "qlog.db"

# Number of most-recent QLog contacts to re-check for edits on every poll
RESCAN_WINDOW = 500

_QUERY_NEW = """
    SELECT * FROM contacts
    WHERE id > ?
    ORDER BY id ASC
"""

_QUERY_RESCAN = """
    SELECT * FROM contacts
    WHERE id > ? AND id <= ?
    ORDER BY id ASC
"""


from dataclasses import fields as _dc_fields

# QSO field names as a set for fast lookup
_QSO_FIELD_NAMES: frozenset[str] = frozenset(
    f.name for f in _dc_fields(QSO)
    if not f.name.startswith("_") and f.name != "extra"
)

# QLog column → QSO field name (only where they differ)
_QLOG_RENAME: dict[str, str] = {
    "callsign":   "call",
    "my_cq_zone": "my_cq_zone",   # same — kept for clarity
    "my_itu_zone": "my_itu_zone",  # same
    "class":      "class_",        # Python keyword
}

# Columns handled specially — skip in generic loop
_QLOG_SKIP = frozenset({"id", "start_time", "end_time", "fields"})


def _parse_iso(s: str | None):
    """Parse QLog ISO-8601 timestamp → (date, time) or (None, None)."""
    if not s:
        return None, None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        dt = dt.astimezone(timezone.utc)
        return dt.date(), dt.time().replace(tzinfo=None)
    except Exception:
        return None, None


def _row_to_qso(row: sqlite3.Row) -> QSO:
    d = dict(row)
    qso = QSO(_source="QLog")

    # Special timestamp columns
    qso.qso_date, qso.time_on = _parse_iso(d.get("start_time"))
    _, qso.time_off            = _parse_iso(d.get("end_time"))

    for col, raw_val in d.items():
        if col in _QLOG_SKIP or raw_val is None or raw_val == "":
            continue

        # Resolve field name
        qso_field = _QLOG_RENAME.get(col, col)
        val = str(raw_val)

        if qso_field == "freq" or qso_field == "freq_rx":
            try:
                setattr(qso, qso_field, float(raw_val))
            except (ValueError, TypeError):
                qso.extra[col] = val
        elif qso_field in _QSO_FIELD_NAMES:
            setattr(qso, qso_field, val)
        else:
            # Unknown column → extra dict
            qso.extra[col] = val

    return qso


def _row_hash(row: sqlite3.Row) -> str:
    """Return a short hash of all column values in *row* (for change detection)."""
    raw = "|".join("" if v is None else str(v) for v in row)
    return hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()


class QlogSource(BaseSource):
    """Polls a QLog SQLite database for new and updated QSO records.

    New contacts (id > last_id) are posted as live QSOs.

    Because QLog has no ``updated_at`` column, edits to existing contacts
    are detected via a hash-based sliding window: on every poll the last
    RESCAN_WINDOW contacts are re-read and their column hashes are compared
    against the values from the previous poll.  Changed rows are posted as
    ``_from_update=True`` / ``_live=False`` so the hub store merges the
    updated fields without creating duplicate rows in the GUI.
    """

    def __init__(self, hub: AdifHub,
                 db_path: str | Path = _DEFAULT_DB,
                 poll_interval: float = 5.0,
                 rescan_window: int = RESCAN_WINDOW) -> None:
        super().__init__(hub, "qlog")
        self.db_path = Path(db_path)
        self.poll_interval = poll_interval
        self.rescan_window = rescan_window
        self._thread: threading.Thread | None = None
        self._last_id: int = 0
        # contact_id → MD5 hash of all columns; used for change detection
        self._hashes: dict[int, str] = {}

    @property
    def label(self) -> str:
        return f"QLog {self.db_path.name}"

    def advance_past(self, contact_id: int) -> None:
        """Tell the poller to skip contacts up to and including contact_id.

        Call this after writing rows directly into QLog's DB so the poller
        doesn't feed them back into the hub as live QSOs.
        """
        if contact_id > self._last_id:
            self._last_id = contact_id
            log.debug("QLog poller: _last_id advanced to %d", contact_id)

    def _start(self) -> None:
        self._thread = threading.Thread(
            target=self._poll, name="qlog-poller", daemon=True
        )
        self._thread.start()

    def _stop(self) -> None:
        if self._thread:
            self._thread.join(timeout=5)

    def _poll(self) -> None:
        while self._active:
            try:
                if not self.db_path.exists():
                    self._set_status(SourceStatus.CONNECTING,
                                     "Waiting for database…")
                    time.sleep(self.poll_interval)
                    continue

                with sqlite3.connect(
                    f"file:{self.db_path}?mode=ro",
                    uri=True,
                    check_same_thread=False,
                ) as conn:
                    conn.row_factory = sqlite3.Row
                    log.info("QLog: connected to %s", self.db_path)

                    # ── First-run history load ────────────────────────────
                    if self._last_id == 0:
                        max_row = conn.execute(
                            "SELECT COALESCE(MAX(id),0) FROM contacts"
                        ).fetchone()[0]
                        if self.hub.store.has_source("QLog"):
                            self._last_id = max_row
                            log.info("QLog: Store bereits befüllt, überspringe History")
                        else:
                            self._set_status(SourceStatus.CONNECTING, "Lade History...")
                            cur = conn.execute(_QUERY_NEW, (0,))
                            count = 0
                            for row in cur:
                                cid = row["id"]
                                self._last_id = max(self._last_id, cid)
                                self._hashes[cid] = _row_hash(row)
                                qso = _row_to_qso(row)
                                qso._live = False
                                self.hub.post(qso)
                                count += 1
                            log.info("QLog: %d historische QSOs geladen", count)

                    self._set_active()

                    # ── Main poll loop ────────────────────────────────────
                    while self._active:
                        # 1. New contacts
                        cur = conn.execute(_QUERY_NEW, (self._last_id,))
                        for row in cur.fetchall():
                            cid = row["id"]
                            self._last_id = max(self._last_id, cid)
                            self._hashes[cid] = _row_hash(row)
                            qso = _row_to_qso(row)
                            log.info("QLog QSO (live): %s", qso)
                            self.hub.post(qso)

                        # 2. Re-scan recent contacts for edits
                        rescan_from = max(0, self._last_id - self.rescan_window)
                        cur = conn.execute(_QUERY_RESCAN, (rescan_from, self._last_id))
                        for row in cur.fetchall():
                            cid = row["id"]
                            new_hash = _row_hash(row)
                            if self._hashes.get(cid) == new_hash:
                                continue  # unchanged
                            self._hashes[cid] = new_hash
                            qso = _row_to_qso(row)
                            qso._live = False
                            qso._from_update = True
                            log.info("QLog update detected: %s", qso)
                            self.hub.post(qso)

                        # Evict hashes outside the window to keep memory bounded
                        cutoff = max(0, self._last_id - self.rescan_window * 2)
                        self._hashes = {
                            k: v for k, v in self._hashes.items() if k > cutoff
                        }

                        time.sleep(self.poll_interval)

            except Exception as exc:
                log.exception("QLog poll error")
                self._set_error(str(exc))
                time.sleep(self.poll_interval * 2)
