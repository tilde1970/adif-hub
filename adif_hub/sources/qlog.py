"""QLog source — polls a QLog SQLite database for new QSOs.

QLog stores its log in ~/.local/share/hamradio/QLog/qlog.db.
The main table is `contacts` with an `id` primary key and ISO-8601
timestamps in `start_time` / `end_time`.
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

_QUERY = """
    SELECT * FROM contacts
    WHERE id > ?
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


class QlogSource(BaseSource):
    """Polls a QLog SQLite database for new QSO records."""

    def __init__(self, hub: AdifHub,
                 db_path: str | Path = _DEFAULT_DB,
                 poll_interval: float = 5.0) -> None:
        super().__init__(hub, "qlog")
        self.db_path = Path(db_path)
        self.poll_interval = poll_interval
        self._thread: threading.Thread | None = None
        self._last_id: int = 0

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

                    # Load existing history only on first-ever run
                    # (store already has them after that)
                    if self._last_id == 0:
                        max_row = conn.execute(
                            "SELECT COALESCE(MAX(id),0) FROM contacts"
                        ).fetchone()[0]
                        if self.hub.store.has_source("QLog"):
                            # Store already has QLog data — just skip to current end
                            self._last_id = max_row
                            log.info("QLog: Store bereits befüllt, überspringe History")
                        else:
                            self._set_status(SourceStatus.CONNECTING, "Lade History...")
                            cur = conn.execute(_QUERY, (0,))
                            count = 0
                            for row in cur:
                                self._last_id = max(self._last_id, row["id"])
                                qso = _row_to_qso(row)
                                qso._live = False
                                self.hub.post(qso)
                                count += 1
                            log.info("QLog: %d historische QSOs geladen", count)

                    self._set_active()

                    # Poll for new QSOs
                    while self._active:
                        cur = conn.execute(_QUERY, (self._last_id,))
                        rows = cur.fetchall()
                        for row in rows:
                            self._last_id = max(self._last_id, row["id"])
                            qso = _row_to_qso(row)
                            log.info("QLog QSO (live): %s", qso)
                            self.hub.post(qso)
                        time.sleep(self.poll_interval)

            except Exception as exc:
                log.exception("QLog poll error")
                self._set_error(str(exc))
                time.sleep(self.poll_interval * 2)
