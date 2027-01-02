"""Log4OM source — polls a Log4OM 2 SQLite database for new QSOs.

Log4OM 2 stores its log in a SQLite file whose path the user configures.
Typical Windows location:
  C:\\Users\\<USER>\\Documents\\Ham Radio\\Log4OM-<CALL>-logfile.SQLite

The table name defaults to ``qso_data`` but is auto-detected at startup
if not specified.  Column names are mapped case-insensitively to ADIF
fields via ``_LOG4OM_RENAME``, or by their name without underscores.

Log4OM 2 keeps the log in the table ``Log``: date and time together in
``qsodate`` ("2026-12-30 12:00:15Z"), ``freq`` in kHz, the QSL states as JSON
in ``qsoconfirmations``, and a text key ``qsoid``.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from dataclasses import fields as _dc_fields
from datetime import date, datetime, timezone
from pathlib import Path

from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseSource

log = logging.getLogger(__name__)

# QSO field names for fast lookup
_QSO_FIELD_NAMES: frozenset[str] = frozenset(
    f.name for f in _dc_fields(QSO)
    if not f.name.startswith("_") and f.name != "extra"
)

# "stationcallsign" → "station_callsign", "mycqzone" → "my_cq_zone", …
_SQUASHED_NAMES: dict[str, str] = {
    name.replace("_", ""): name for name in _QSO_FIELD_NAMES
}

# qsoconfirmations: CT → (field set by "S": "Yes", field set by "R": "Yes")
_CONFIRMATIONS: dict[str, tuple[str, str]] = {
    "QSL":     ("qsl_sent", "qsl_rcvd"),
    "LOTW":    ("lotw_qsl_sent", "lotw_qsl_rcvd"),
    "EQSL":    ("eqsl_qsl_sent", "eqsl_qsl_rcvd"),
    "QRZCOM":  ("qrzcom_qso_upload_status", ""),
    "CLUBLOG": ("clublog_qso_upload_status", ""),
    "HRDLOG":  ("hrdlog_qso_upload_status", ""),
    "HAMQTH":  ("hamqth_qso_upload_status", ""),
}

# Log4OM column name (lowercase) → QSO field name
# Handles the many naming variations found across Log4OM versions.
_LOG4OM_RENAME: dict[str, str] = {
    # Call
    "callsign":         "call",
    "call_sign":        "call",
    "dx_call":          "call",
    # Date / time
    "qsodate":          "qso_date",
    "qso_date":         "qso_date",
    "timeon":           "time_on",
    "time_on":          "time_on",
    "qsoenddate":       "qso_date_off",
    "timeoff":          "time_off",
    "time_off":         "time_off",
    # Frequency / band
    "frequency":        "freq",
    "freq":             "freq",
    # Signal reports
    "rst_s":            "rst_sent",
    "rstsent":          "rst_sent",
    "rst_sent":         "rst_sent",
    "rst_r":            "rst_rcvd",
    "rstrcvd":          "rst_rcvd",
    "rst_rcvd":         "rst_rcvd",
    # Grid
    "gridlocator":      "gridsquare",
    "grid":             "gridsquare",
    "gridsquare":       "gridsquare",
    "mygridsquare":     "my_gridsquare",
    "mygrid":           "my_gridsquare",
    # QSL
    "qslrcvd":          "qsl_rcvd",
    "qsl_rcvd":         "qsl_rcvd",
    "qslsent":          "qsl_sent",
    "qsl_sent":         "qsl_sent",
    "lotwqslrcvd":      "lotw_qsl_rcvd",
    "lotw_qsl_rcvd":    "lotw_qsl_rcvd",
    "lotwqslsent":      "lotw_qsl_sent",
    "lotw_qsl_sent":    "lotw_qsl_sent",
    "eqslqslrcvd":      "eqsl_qsl_rcvd",
    "eqsl_qsl_rcvd":    "eqsl_qsl_rcvd",
    "eqslqslsent":      "eqsl_qsl_sent",
    "eqsl_qsl_sent":    "eqsl_qsl_sent",
    # Station info
    "txpower":          "tx_pwr",
    "txpwr":            "tx_pwr",
    "tx_pwr":           "tx_pwr",
    "mycall":           "station_callsign",
    "stationcall":      "station_callsign",
    "station_callsign": "station_callsign",
    # Location
    "cqzone":           "cqz",
    "cq_zone":          "cqz",
    "ituzone":          "ituz",
    "itu_zone":         "ituz",
    "dxccnumber":       "dxcc",
    # Awards
    "sotaref":          "sota_ref",
    "sota_ref":         "sota_ref",
    "wwffref":          "wwff_ref",
    "wwff_ref":         "wwff_ref",
    "potaref":          "pota_ref",
    "pota_ref":         "pota_ref",
    # Contest
    "serialreceived":   "srx",
    "serialsent":       "stx",
    "srxstring":        "srx_string",
    "stxstring":        "stx_string",
}

# Columns to skip in the generic mapping loop
_SKIP_COLS = frozenset({"id", "fields"})


# Log4OM fills untouched number columns with 0.  Where 0 cannot be a real
# value it means "empty"; antenna azimuth or K index 0 are real and stay.
_ZERO_IS_EMPTY = frozenset({
    "cqz", "ituz", "my_cq_zone", "my_itu_zone", "dxcc", "my_dxcc",
    "freq", "freq_rx", "tx_pwr", "rx_pwr", "distance", "age", "srx", "stx",
})


def _is_zero(value) -> bool:
    try:
        return float(value) == 0
    except (ValueError, TypeError):
        return False


def _detect_log_table(conn: sqlite3.Connection) -> str | None:
    """Return the first table that looks like a QSO log table."""
    tables = [
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    ]
    # Prefer these names (Log4OM uses 'qso_data' or 'Log')
    for preferred in ("qso_data", "Log", "log", "qsos", "contacts"):
        if preferred in tables:
            return preferred
    # Fallback: find any table with a callsign-like column
    for tbl in tables:
        cols = {r[1].lower() for r in
                conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
        if cols & {"callsign", "call", "call_sign", "dx_call"}:
            return tbl
    return None


def _detect_id_col(conn: sqlite3.Connection, table: str) -> str:
    """The column that identifies a row.

    Log4OM has a unique "qsoid" beside a composite key.  The rowid would not
    do: SQLite gives it out again after the last row was deleted.
    """
    info = conn.execute(f"PRAGMA table_info({table})").fetchall()
    for r in info:
        if r[1].lower() == "qsoid":
            return r[1]
    keys = [r[1] for r in info if r[5]]            # pk flag
    return keys[0] if len(keys) == 1 else "rowid"


def _parse_date(s: str | None) -> date | None:
    if not s:
        return None
    s = str(s).strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    # ISO-8601 with time component
    try:
        return datetime.fromisoformat(s).date()
    except Exception:
        return None


def _parse_time(s: str | None):
    if not s:
        return None
    from datetime import time as _time
    s = str(s).strip()
    # HHMMSS
    if len(s) == 6 and s.isdigit():
        try:
            return _time(int(s[0:2]), int(s[2:4]), int(s[4:6]))
        except ValueError:
            pass
    # HH:MM:SS or HH:MM
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(s, fmt).time()
        except ValueError:
            pass
    return None


def _parse_timestamp(s: str) -> datetime | None:
    """A value carrying date and time, as UTC.  None for a date alone."""
    s = s.strip()
    if len(s) <= 10:
        return None
    try:
        stamp = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp


def _apply_confirmations(qso: QSO, text: str) -> None:
    """Take over every "Yes"; anything else leaves the field empty."""
    try:
        entries = json.loads(text)
        for entry in entries:
            sent, rcvd = _CONFIRMATIONS.get(entry.get("CT"), ("", ""))
            for name, key in ((sent, "S"), (rcvd, "R")):
                if name and entry.get(key) == "Yes":
                    setattr(qso, name, "Y")
    except (ValueError, TypeError, AttributeError):
        log.warning("Log4OM: qsoconfirmations of %s not readable", qso.call)


def _row_to_qso(row: sqlite3.Row, col_map: dict[str, str]) -> QSO:
    """Convert a Log4OM row to a QSO using the pre-built column map."""
    d = dict(row)
    qso = QSO(_source="Log4OM")

    for col, raw_val in d.items():
        if raw_val is None or raw_val == "":
            continue
        col_lower = col.lower()
        if col_lower in _SKIP_COLS:
            continue
        if col_lower == "qsoconfirmations":
            _apply_confirmations(qso, str(raw_val))
            continue

        qso_field = col_map.get(col_lower)
        if qso_field is None:
            continue
        if qso_field in _ZERO_IS_EMPTY and _is_zero(raw_val):
            continue

        val = str(raw_val)

        if qso_field in ("qso_date", "qso_date_off"):
            stamp = _parse_timestamp(val)
            setattr(qso, qso_field, stamp.date() if stamp else _parse_date(val))
            if stamp:
                name = "time_on" if qso_field == "qso_date" else "time_off"
                if getattr(qso, name) is None:
                    setattr(qso, name, stamp.time())
        elif qso_field == "time_on":
            qso.time_on = _parse_time(val)
        elif qso_field == "time_off":
            qso.time_off = _parse_time(val)
        elif qso_field in ("freq", "freq_rx"):
            try:
                setattr(qso, qso_field, float(raw_val) / 1000)    # kHz
            except (ValueError, TypeError):
                pass
        elif qso_field in _QSO_FIELD_NAMES:
            setattr(qso, qso_field, val)
        else:
            qso.extra[qso_field] = val

    return qso


def _build_col_map(conn: sqlite3.Connection, table: str) -> dict[str, str]:
    """Build lowercase-column → qso_field mapping for *table*."""
    col_map: dict[str, str] = {}
    for r in conn.execute(f"PRAGMA table_info({table})").fetchall():
        col_name = r[1]
        col_lower = col_name.lower()
        if col_lower in _SKIP_COLS:
            continue
        # Try rename map first, then direct match
        qso_field = (_LOG4OM_RENAME.get(col_lower)
                     or (col_lower if col_lower in _QSO_FIELD_NAMES else None)
                     or _SQUASHED_NAMES.get(col_lower))
        if qso_field:
            col_map[col_lower] = qso_field
    return col_map


class Log4omSource(BaseSource):
    """Polls a Log4OM 2 SQLite database for new QSO records.

    Auto-detects the log table name and column mapping on first connection.
    Polls for keys it has not seen yet (the key is a text, not a counter).
    """

    loads_history = True

    def __init__(self, hub: AdifHub,
                 db_path: str | Path,
                 poll_interval: float = 5.0,
                 table_name: str = "") -> None:
        super().__init__(hub, "log4om")
        self.db_path = Path(db_path)
        self.poll_interval = poll_interval
        self._table_name = table_name   # empty = auto-detect
        self._thread: threading.Thread | None = None
        self._seen: set | None = None      # row keys; None: history unread

    @property
    def label(self) -> str:
        return f"Log4OM {self.db_path.stem}"

    def _start(self) -> None:
        self._thread = threading.Thread(
            target=self._poll, name="log4om-poller", daemon=True
        )
        self._thread.start()

    def _stop(self) -> None:
        if self._thread:
            self._thread.join(timeout=2)

    def _poll(self) -> None:
        while self._active:
            try:
                if not self.db_path.exists():
                    self._end_loading()
                    self._set_status(SourceStatus.CONNECTING,
                                     "Warte auf Datenbank…")
                    self._stop_event.wait(self.poll_interval)
                    continue

                with sqlite3.connect(
                    f"file:{self.db_path}?mode=ro",
                    uri=True,
                    check_same_thread=False,
                ) as conn:
                    conn.row_factory = sqlite3.Row

                    # Detect table
                    table = self._table_name or _detect_log_table(conn)
                    if not table:
                        self._set_error("Keine QSO-Tabelle gefunden")
                        self._end_loading()
                        self._stop_event.wait(self.poll_interval * 4)
                        continue

                    id_col = _detect_id_col(conn, table)
                    col_map = _build_col_map(conn, table)
                    log.info("Log4OM: Tabelle '%s', ID-Spalte '%s', "
                             "%d Felder gemappt", table, id_col, len(col_map))

                    # Startup: always read the history to catch up on QSOs
                    # logged while the Hub was closed.
                    if self._seen is None:
                        known = self.hub.store.history_known("Log4OM")
                        self._set_status(SourceStatus.CONNECTING,
                                         "Lade History…")
                        self._begin_loading()
                        seen = set()
                        try:
                            cur = conn.execute(
                                f"SELECT {id_col} AS hub_key, * FROM {table} "
                                f"ORDER BY {id_col} ASC"
                            )
                            count = 0
                            for row in cur:
                                if not self._active:
                                    break
                                seen.add(row["hub_key"])
                                qso = _row_to_qso(row, col_map)
                                if qso.call:
                                    qso._live = False
                                    qso._catchup = known
                                    self.hub.post(qso)
                                    count += 1
                            if self._active:    # else: read all again
                                self._seen = seen
                                self.hub.history_read("Log4OM")
                            log.info("Log4OM: %d historische QSOs gelesen",
                                     count)
                        finally:
                            self._end_loading()
                    else:           # restarted: nothing left to load
                        self._end_loading()

                    self._set_active()

                    while self._active:
                        if self._seen is None:
                            break
                        keys = [r[0] for r in conn.execute(
                            f"SELECT {id_col} FROM {table}")]
                        for key in keys:
                            if key in self._seen:
                                continue
                            row = conn.execute(
                                f"SELECT * FROM {table} WHERE {id_col} = ?",
                                (key,)).fetchone()
                            if row is None:
                                continue
                            self._seen.add(key)
                            qso = _row_to_qso(row, col_map)
                            if qso.call:
                                log.info("Log4OM QSO (live): %s", qso)
                                self.hub.post(qso)
                        self._stop_event.wait(self.poll_interval)

            except Exception as exc:
                self._end_loading()
                log.exception("Log4OM poll error")
                self._set_error(str(exc))
                self._stop_event.wait(self.poll_interval * 2)
