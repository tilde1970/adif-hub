"""QLog source — polls a QLog SQLite database for new QSOs.

QLog stores its log in ~/.local/share/hamradio/QLog/qlog.db.
The main table is `contacts` with an `id` primary key and ISO-8601
timestamps in `start_time` / `end_time`.

Update detection strategy
-------------------------
QLog has no `updated_at` column (confirmed via migration_001–037).
We use a two-tier hash-based scan:

Fast scan (every poll, last RESCAN_WINDOW contacts)
    Catches edits to recent QSOs within a few seconds.

Full scan (every FULL_SCAN_INTERVAL polls, all contacts)
    Catches QSL-status changes and other edits to older records.
    Default interval: 60 × poll_interval ≈ 5 minutes.

Startup history read
    On every start all contacts are read: their hashes are recorded and
    contacts missing from the hub store are added.  Existing records are
    not modified, so no false updates are emitted.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseSource

log = logging.getLogger(__name__)

_DEFAULT_DB = Path.home() / ".local" / "share" / "hamradio" / "QLog" / "qlog.db"

# Re-check this many most-recent contacts on EVERY poll
RESCAN_WINDOW: int = 500
# How many polls between full-table hash scans (0 = disabled)
FULL_SCAN_INTERVAL: int = 60   # 60 × 5 s = 5 minutes

_QUERY_NEW = """
    SELECT * FROM contacts
    WHERE id > ?
    ORDER BY id ASC
"""

_QUERY_RANGE = """
    SELECT * FROM contacts
    WHERE id > ? AND id <= ?
    ORDER BY id ASC
"""

_QUERY_ALL = """
    SELECT * FROM contacts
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
    "callsign":    "call",
    "my_cq_zone":  "my_cq_zone",
    "my_itu_zone": "my_itu_zone",
    "class":       "class_",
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

    qso.qso_date, qso.time_on = _parse_iso(d.get("start_time"))
    _, qso.time_off            = _parse_iso(d.get("end_time"))

    for col, raw_val in d.items():
        if col in _QLOG_SKIP or raw_val is None or raw_val == "":
            continue
        qso_field = _QLOG_RENAME.get(col, col)
        val = str(raw_val)
        if qso_field in ("freq", "freq_rx"):
            try:
                setattr(qso, qso_field, float(raw_val))
            except (ValueError, TypeError):
                qso.extra[col] = val
        elif qso_field in _QSO_FIELD_NAMES:
            setattr(qso, qso_field, val)
        else:
            qso.extra[col] = val

    return qso


def _row_hash(row: sqlite3.Row) -> str:
    """MD5 of all column values — cheap change-detection fingerprint."""
    raw = "|".join("" if v is None else str(v) for v in row)
    return hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()


def _same_contact(before: QSO, now: QSO) -> bool:
    """False if a contact id now holds another QSO.

    QLog gives the id of a deleted last contact to the next one logged.
    """
    if (before.call or "").upper() == (now.call or "").upper():
        return True
    one, two = before.datetime_on, now.datetime_on
    return bool(one and two) and abs((two - one).total_seconds()) <= 600


class QlogSource(BaseSource):
    """Polls QLog's SQLite DB for new contacts and field-level edits.

    Two-tier update detection (no ``updated_at`` column in QLog):

    * **Fast scan** — last ``rescan_window`` contacts on every poll.
    * **Full scan** — all contacts every ``full_scan_interval`` polls.

    On startup all contacts are read once; missing ones are added to the hub.
    """

    loads_history = True

    def __init__(self, hub: AdifHub,
                 db_path: str | Path = _DEFAULT_DB,
                 poll_interval: float = 5.0,
                 rescan_window: int = RESCAN_WINDOW,
                 full_scan_interval: int = FULL_SCAN_INTERVAL) -> None:
        super().__init__(hub, "qlog")
        self.db_path = Path(db_path)
        self.poll_interval = poll_interval
        self.rescan_window = rescan_window
        self.full_scan_interval = full_scan_interval
        self._thread: threading.Thread | None = None
        self._last_id: int = 0
        # contact_id → MD5 hash of all columns
        self._hashes: dict[int, str] = {}
        self._known: dict = {}     # contact_id → QSO as last read
        self._poll_count: int = 0

    @property
    def label(self) -> str:
        return f"QLog {self.db_path.name}"

    def advance_past(self, contact_id: int) -> None:
        """Skip contacts up to *contact_id* (avoid feedback after direct DB write)."""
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
            self._thread.join(timeout=2)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _scan_for_updates(self, conn: sqlite3.Connection,
                          id_from: int, id_to: int) -> int:
        """Re-read contacts in (id_from, id_to] and post changed ones.

        A contact is only posted as an update when it was *already known*
        in ``self._hashes`` and its hash has since changed.  Contacts seen
        for the first time (not yet in ``_hashes``) just get their hash
        recorded silently — this avoids false-update floods for contacts
        written via "In QLog schreiben" or after an app restart.

        Returns the number of genuine updates detected.
        """
        if id_from >= id_to:
            return 0
        cur = conn.execute(_QUERY_RANGE, (id_from, id_to))
        updates = 0
        for row in cur.fetchall():
            cid = row["id"]
            new_hash = _row_hash(row)
            old_hash = self._hashes.get(cid)

            if old_hash is None:
                # First time seeing this contact — just record, don't post
                self._hashes[cid] = new_hash
                self._known[cid] = _row_to_qso(row)
                continue

            if old_hash == new_hash:
                continue  # unchanged

            # Hash changed → genuine field edit in QLog
            self._hashes[cid] = new_hash
            qso = _row_to_qso(row)
            qso._origin = str(cid)
            before = self._known.get(cid)
            self._known[cid] = _row_to_qso(row)
            if before is not None and not _same_contact(before, qso):
                log.info("QLog QSO (neu unter alter Nummer): %s", qso)
            else:
                qso._live = False
                qso._from_update = True
                qso._previous = before
                log.info("QLog Feldaktualisierung: %s", qso)
            self.hub.post(qso)
            updates += 1
        return updates

    # ------------------------------------------------------------------
    # Main poll loop
    # ------------------------------------------------------------------

    def _poll(self) -> None:
        while self._active:
            try:
                if not self.db_path.exists():
                    self._end_loading()
                    self._set_status(SourceStatus.CONNECTING,
                                     f"Warte auf Datenbank: {self.db_path}")
                    self._stop_event.wait(self.poll_interval)
                    continue

                with sqlite3.connect(
                    str(self.db_path),
                    check_same_thread=False,
                ) as conn:
                    conn.row_factory = sqlite3.Row
                    # Read-only semantics without the URI mode=ro flag.
                    # mode=ro prevents SQLite from reading WAL-committed pages
                    # written by concurrent writers (e.g. our own QLog export),
                    # causing spurious "database disk image is malformed" errors.
                    # query_only=ON gives the same protection against accidental
                    # writes while still allowing correct WAL reads.
                    conn.execute("PRAGMA query_only = ON")
                    conn.execute("PRAGMA busy_timeout = 5000")
                    log.info("QLog: verbunden mit %s", self.db_path)

                    # ── First-run / startup init ──────────────────────────
                    if self._last_id == 0:
                        # Always read the full history so that contacts logged
                        # while the Hub was closed are picked up.
                        known = self.hub.store.history_known("QLog")
                        self._set_status(SourceStatus.CONNECTING,
                                         "Lade History…")
                        self._begin_loading()
                        try:
                            saved = self.hub.store.origins("QLog")
                            cur = conn.execute(_QUERY_NEW, (0,))
                            count = 0
                            for row in cur:
                                if not self._active:
                                    self._last_id = 0   # read all again when restarted
                                    break
                                cid = row["id"]
                                self._last_id = max(self._last_id, cid)
                                self._hashes[cid] = _row_hash(row)
                                self._known[cid] = _row_to_qso(row)
                                qso = _row_to_qso(row)
                                qso._live = False
                                qso._catchup = known
                                qso._origin = str(cid)
                                before = saved.get(qso._origin)
                                if before and _same_contact(before, qso):
                                    # corrected while the Hub was closed?
                                    qso._previous = before
                                self.hub.post(qso)
                                count += 1
                            if self._active:
                                self.hub.history_read("QLog")
                            log.info("QLog: %d historische QSOs gelesen", count)
                        finally:
                            self._end_loading()
                    else:           # restarted: nothing left to load
                        self._end_loading()

                    self._set_active()

                    # ── Main poll loop ────────────────────────────────────
                    while self._active:
                        self._poll_count += 1

                        # 1. New contacts (always)
                        cur = conn.execute(_QUERY_NEW, (self._last_id,))
                        for row in cur.fetchall():
                            cid = row["id"]
                            self._last_id = max(self._last_id, cid)
                            self._hashes[cid] = _row_hash(row)
                            self._known[cid] = _row_to_qso(row)
                            qso = _row_to_qso(row)
                            qso._origin = str(cid)
                            log.info("QLog QSO (live): %s", qso)
                            self.hub.post(qso)

                        # 2. Fast scan: last RESCAN_WINDOW contacts (always)
                        fast_from = max(0, self._last_id - self.rescan_window)
                        n = self._scan_for_updates(conn, fast_from, self._last_id)
                        if n:
                            log.debug("QLog fast scan: %d Update(s)", n)

                        # 3. Full scan: everything older (periodic)
                        do_full = (
                            self.full_scan_interval > 0
                            and self._poll_count % self.full_scan_interval == 0
                        )
                        if do_full and fast_from > 0:
                            log.debug("QLog full scan läuft (id 1..%d)…", fast_from)
                            n = self._scan_for_updates(conn, 0, fast_from)
                            if n:
                                log.info("QLog full scan: %d Update(s)", n)

                        self._stop_event.wait(self.poll_interval)

            except sqlite3.DatabaseError as exc:
                self._end_loading()
                # "database disk image is malformed" and similar SQLite errors
                # are often transient (write contention, incomplete checkpoint).
                # Log a warning instead of an exception and reconnect quickly.
                log.warning("QLog DB-Fehler (wird neu verbunden): %s", exc)
                self._set_status(SourceStatus.CONNECTING, str(exc))
                self._stop_event.wait(self.poll_interval)
            except Exception as exc:
                self._end_loading()
                log.exception("QLog poll error")
                self._set_error(str(exc))
                self._stop_event.wait(self.poll_interval * 2)
