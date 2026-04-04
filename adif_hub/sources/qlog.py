"""QLog source — polls a QLog SQLite database for new QSOs.

QLog stores its log in ~/.local/share/hamradio/QLog/qlog.db.
The main table is `contacts` with an `id` primary key and ISO-8601
timestamps in `start_time` / `end_time`.

When the table has an `updated_at` column the poller also detects edits
to existing contacts (e.g. name / QTH filled in after the QSO) and
forwards them to the hub as _from_update=True / _live=False QSOs so that
the hub store is kept in sync with QLog.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseSource

log = logging.getLogger(__name__)

_DEFAULT_DB = Path.home() / ".local" / "share" / "hamradio" / "QLog" / "qlog.db"

_QUERY_NEW = """
    SELECT * FROM contacts
    WHERE id > ?
    ORDER BY id ASC
"""

_QUERY_UPDATED = """
    SELECT * FROM contacts
    WHERE updated_at > ?
      AND id <= ?
    ORDER BY updated_at ASC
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


class QlogSource(BaseSource):
    """Polls a QLog SQLite database for new and updated QSO records.

    New contacts (id > last_id) are posted as live QSOs.

    If the ``contacts`` table has an ``updated_at`` column, edits to
    existing contacts are also detected: they are posted with
    ``_from_update=True`` and ``_live=False`` so the hub store merges
    the changed fields without treating them as new QSOs.
    """

    def __init__(self, hub: AdifHub,
                 db_path: str | Path = _DEFAULT_DB,
                 poll_interval: float = 5.0) -> None:
        super().__init__(hub, "qlog")
        self.db_path = Path(db_path)
        self.poll_interval = poll_interval
        self._thread: threading.Thread | None = None
        self._last_id: int = 0
        # Timestamp of the last update-detection poll (UTC ISO-8601 string)
        self._last_update_dt: str = ""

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

    @staticmethod
    def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        return any(r[1] == column for r in rows)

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

                    has_updated_at = self._has_column(conn, "contacts", "updated_at")
                    if has_updated_at:
                        log.info("QLog: updated_at column detected — update tracking enabled")
                    else:
                        log.info("QLog: no updated_at column — update tracking disabled")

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
                                self._last_id = max(self._last_id, row["id"])
                                qso = _row_to_qso(row)
                                qso._live = False
                                self.hub.post(qso)
                                count += 1
                            log.info("QLog: %d historische QSOs geladen", count)

                    # Initialise update-tracking timestamp to now
                    if has_updated_at and not self._last_update_dt:
                        self._last_update_dt = datetime.now(
                            timezone.utc
                        ).strftime("%Y-%m-%dT%H:%M:%S+00:00")

                    self._set_active()

                    # ── Main poll loop ────────────────────────────────────
                    while self._active:
                        poll_start = datetime.now(timezone.utc).strftime(
                            "%Y-%m-%dT%H:%M:%S+00:00"
                        )

                        # New contacts
                        cur = conn.execute(_QUERY_NEW, (self._last_id,))
                        for row in cur.fetchall():
                            self._last_id = max(self._last_id, row["id"])
                            qso = _row_to_qso(row)
                            log.info("QLog QSO (live): %s", qso)
                            self.hub.post(qso)

                        # Updated contacts (only if updated_at exists)
                        if has_updated_at and self._last_update_dt:
                            cur = conn.execute(
                                _QUERY_UPDATED,
                                (self._last_update_dt, self._last_id),
                            )
                            for row in cur.fetchall():
                                qso = _row_to_qso(row)
                                qso._live = False
                                qso._from_update = True
                                log.info("QLog update: %s", qso)
                                self.hub.post(qso)

                        # Advance the update-tracking timestamp
                        if has_updated_at:
                            self._last_update_dt = poll_start

                        time.sleep(self.poll_interval)

            except Exception as exc:
                log.exception("QLog poll error")
                self._set_error(str(exc))
                time.sleep(self.poll_interval * 2)
