"""Central QSO store — SQLite-backed, with deduplication and field merging.

Every QSO that passes through the hub is written here first.
Duplicate detection uses a configurable time window:
  same CALL + BAND + MODE, time_on within ±window_seconds → merge fields.

When merging, the existing record keeps its non-empty fields;
empty fields are filled from the incoming QSO.
Exception: QSL/upload status fields always take the latest non-empty value.
"""

from __future__ import annotations

import copy
import json
import logging
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path

from .qso import QSO
from .merge_rules import (
    _DEFAULT_TIER,
    _GENERIC_MODES,
    _MODE_ALIASES,
    _MODE_KEY_SQL,
    _QSO_FIELDS,
    _base_call,
    _call_variant,
    _closest_match,
    _fill_from_catchup,
    _merge_into,
    _mode_key,
    _online_grid,
    _pack_extra,
    _seconds_apart,
    _qso_to_row,
    _row_to_qso,
    _same_exchange,
    _source_tier,
    _unpack_extra,
    status_upgrades,
    _is_status_field,
)
from .store_maintenance import (
    StoreMaintenance,
)

log = logging.getLogger(__name__)

# What identifies a contact; remembered per contact of a local log
_ORIGIN_FIELDS = (
    "call", "band", "mode", "submode", "qso_date", "time_on",
    "station_callsign", "my_gridsquare", "sat_name", "prop_mode", "stx")

_DB_VERSION = 1





































































# Seconds a get_all() result stays cached.
_CACHE_TTL_S = 30.0


class QsoStore(StoreMaintenance):
    """SQLite-backed persistent QSO store with deduplication and merging."""

    def __init__(self, db_path: str | Path,
                 time_window_s: int = 120) -> None:
        """
        Args:
            db_path: path to the SQLite file (created if absent)
            time_window_s: seconds within which two contacts are considered
                           duplicates (default: 120 = ±2 minutes)
        """
        self.db_path = Path(db_path)
        self.time_window_s = time_window_s
        self._lock = threading.Lock()       # serialises all write operations
        self._rlock = threading.Lock()      # serialises the read connection
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        # get_all() cache, keyed by (order, min_sources). Converting SQL rows
        # to QSO objects is pure-Python and CPU-bound (~0.1ms/row); at
        # startup several components (GUI table, UAAC/Wavelog outputs) each
        # call get_all() for the full table within the same second, and
        # under the GIL that work doesn't parallelise — it just queues up
        # and multiplies wall-clock time. Caching avoids repeating it.
        # Invalidated on every write (see _invalidate_read_cache()).
        self._read_cache_lock = threading.Lock()
        self._read_cache: dict[tuple[str, int], list[QSO]] = {}
        # "Singleflight" guard: if several threads miss the cache for the same
        # key at once (e.g. at startup, GUI + UAAC + Wavelog all call
        # get_all() within milliseconds of each other), only the first
        # ("leader") actually queries+converts; the rest wait on its Event
        # and reuse the result instead of redoing the same CPU-bound work
        # concurrently (which the GIL would serialise anyway, just slower).
        self._read_cache_inflight: dict[tuple[str, int], threading.Event] = {}
        self._read_cache_generation = 0
        self._read_cache_timer: threading.Timer | None = None

        # Write connection — held by _lock during every mutation
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            detect_types=sqlite3.PARSE_DECLTYPES,
        )
        self._conn.row_factory = sqlite3.Row

        # Separate read-only connection — WAL allows concurrent readers + writer
        # without contention, so reads never block writes and vice-versa.
        self._rconn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            detect_types=sqlite3.PARSE_DECLTYPES,
        )
        self._rconn.row_factory = sqlite3.Row

        self._init_schema()
        log.info("QsoStore opened: %s  (window=%ds)", self.db_path, time_window_s)

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------

    def _init_schema(self) -> None:
        cols = ",\n    ".join(
            f"{name} REAL" if name in ("freq", "freq_rx") else f'"{name}" TEXT'
            for name in _QSO_FIELDS
        )
        with self._lock:
            self._conn.executescript(f"""
                CREATE TABLE IF NOT EXISTS qsos (
                    id      INTEGER PRIMARY KEY AUTOINCREMENT,
                    {cols},
                    _extra  TEXT,
                    _source TEXT,
                    _merged INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_call_band_mode
                    ON qsos (call, band, mode);
                CREATE INDEX IF NOT EXISTS idx_date_time
                    ON qsos (qso_date, time_on);
                -- The duplicate search compares UPPER(call).
                CREATE INDEX IF NOT EXISTS idx_upper_call
                    ON qsos (UPPER(call));
                PRAGMA journal_mode=WAL;
                PRAGMA synchronous=NORMAL;
                PRAGMA busy_timeout=5000;
                PRAGMA cache_size=-64000;
            """)
        # Apply performance / concurrency PRAGMAs to the read connection too.
        # busy_timeout lets the reader retry for up to 5 s before giving up.
        with self._rlock:
            for stmt in (
                "PRAGMA journal_mode=WAL",
                "PRAGMA synchronous=NORMAL",
                "PRAGMA busy_timeout=5000",
                "PRAGMA cache_size=-64000",
            ):
                self._rconn.execute(stmt)
            # Add any columns missing due to QSO dataclass expansion
            existing = {
                row[1]
                for row in self._conn.execute("PRAGMA table_info(qsos)").fetchall()
            }
            for name in _QSO_FIELDS:
                if name not in existing:
                    col_type = "REAL" if name in ("freq", "freq_rx") else "TEXT"
                    self._conn.execute(
                        f'ALTER TABLE qsos ADD COLUMN "{name}" {col_type}'
                    )
                    log.info("Store: added column %s", name)
            # Source-priority column — added in a later migration.
            if "_priority" not in existing:
                self._conn.execute(
                    "ALTER TABLE qsos ADD COLUMN \"_priority\" INTEGER DEFAULT 99"
                )
                log.info("Store: added column _priority")
            # Normalise any alias mode values already in the DB so that
            # future dedup matches work correctly.
            for alias, canonical in _MODE_ALIASES.items():
                self._conn.execute(
                    "UPDATE qsos SET mode = ? WHERE UPPER(mode) = UPPER(?)",
                    (canonical, alias),
                )
            self._conn.commit()
        self._migrate_source_names()
        self._migrate_priorities()
        self._migrate_mfsk16()
        self._migrate_qsl_dates()
        self._migrate_submodes()
        self._migrate_calls_and_bands()
        self._migrate_lotw_sent()
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS deleted "
                "(call TEXT, band TEXT, mode TEXT, qso_date TEXT, minute TEXT)")
            # local logs: was their history read completely at least once?
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS history "
                "(source TEXT PRIMARY KEY, complete INTEGER)")
            # local logs: each contact as it was when last processed
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS origins "
                "(source TEXT, origin TEXT, data TEXT, "
                "PRIMARY KEY (source, origin))")
            self._conn.commit()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def insert_or_merge(self, qso: QSO) -> tuple[QSO, str]:
        """Store a QSO with dedup+merge.

        Returns:
            (stored_qso, action) where action is one of:
            'inserted'  — new record added
            'merged'    — existing record updated with new fields
            'duplicate' — exact duplicate, nothing changed
        """
        try:
            return self._store(qso)
        except sqlite3.Error:
            # nothing half-written: the caller may try again
            with self._lock:
                self._conn.rollback()
            raise

    def _store(self, qso: QSO) -> tuple[QSO, str]:
        moved = False
        if qso.call and qso._previous is not None:
            with self._lock:
                moved = self._follow_edit(qso._previous, qso)
        stored, action = self._insert_or_merge(qso)
        if qso._origin:
            # only now: an edit that was not processed is found again
            self._remember_origin(qso)
        if moved and action == "duplicate":
            action = "merged"
        return stored, action

    def _insert_or_merge(self, qso: QSO) -> tuple[QSO, str]:
        if not qso.call:
            return qso, "skipped"

        incoming_tier = _source_tier(qso._source or "")

        with self._lock:
            duplicate = self._find_duplicate(qso)
            if duplicate is None:
                if self._was_deleted(qso):
                    return qso, "skipped"
                self._insert(qso, tier=incoming_tier)
                return qso, "inserted"

            row_id, row_dict = duplicate
            if qso._catchup:
                if not _fill_from_catchup(row_dict, qso):
                    return _row_to_qso(row_dict), "duplicate"
                columns = {k: v for k, v in row_dict.items() if k != "id"}
                self._write_columns(row_id, columns)
                return _row_to_qso(row_dict), "merged"
            existing_tier = int(row_dict.get("_priority") or _DEFAULT_TIER)
            updated, changed = _merge_into(row_dict, qso, incoming_tier, existing_tier)
            # Promote stored priority if incoming source is more authoritative.
            if incoming_tier < existing_tier:
                updated["_priority"] = incoming_tier
                changed = True
            if changed:
                self._update(row_id, updated)
                merged_qso = _row_to_qso(
                    self._conn.execute(
                        "SELECT * FROM qsos WHERE id=?", (row_id,)
                    ).fetchone()
                )
                return merged_qso, "merged"
            return _row_to_qso(
                self._conn.execute(
                    "SELECT * FROM qsos WHERE id=?", (row_id,)
                ).fetchone()
            ), "duplicate"

    def _follow_edit(self, previous: QSO, qso: QSO) -> bool:
        """Move the record along when the logbook corrected what identifies it.

        Caller holds _lock.  Returns True if the record was changed.
        """
        old, new = _qso_to_row(previous), _qso_to_row(qso)
        changes = {n: new[n] for n in ("call", "band", "qso_date", "time_on")
                   if new[n] and new[n] != old[n]}
        # these may also have been removed
        changes.update({n: new[n] for n in (
            "station_callsign", "my_gridsquare", "sat_name", "prop_mode")
            if new[n] != old[n]})
        # only a corrected number: an added one separates nothing
        if old["stx"] and new["stx"] and old["stx"] != new["stx"]:
            changes["stx"] = new["stx"]
        if new["mode"] and (new["mode"], new["submode"]) != (old["mode"],
                                                            old["submode"]):
            changes.update(mode=new["mode"], submode=new["submode"])
        if not changes:
            return False
        found = self._find_duplicate(previous)
        if found is None:
            return False
        row_id, row = found
        if self._deleted_key(row) != self._deleted_key({**row, **changes}):
            self._remember_deleted(row)    # the wrong entry must not return
        self._write_columns(row_id, changes)
        return True

    def _remember_origin(self, qso: QSO) -> None:
        row = _qso_to_row(qso)
        data = json.dumps({n: row[n] for n in _ORIGIN_FIELDS if row[n]},
                          sort_keys=True)
        key = (qso._source, qso._origin)
        with self._lock:
            known = self._conn.execute(
                "SELECT data FROM origins WHERE source=? AND origin=?",
                key).fetchone()
            if known is None or known[0] != data:
                self._conn.execute(
                    "INSERT OR REPLACE INTO origins VALUES (?,?,?)",
                    (*key, data))
                self._conn.commit()

    def origins(self, source: str) -> dict[str, QSO]:
        """The contacts of log *source* as last processed, by their id there."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT origin, data FROM origins WHERE source=?",
                (source,)).fetchall()
        result = {}
        for origin, data in rows:
            qso = _row_to_qso(json.loads(data))
            qso._source = source
            result[origin] = qso
        return result

    def _remember_deleted(self, row: dict) -> None:
        """Note a removed contact so a re-read log does not bring it back."""
        self._conn.execute(
            "INSERT INTO deleted (call, band, mode, qso_date, minute) "
            "VALUES (?,?,?,?,?)", self._deleted_key(row))

    @staticmethod
    def _deleted_key(row: dict) -> tuple:
        return ((row.get("call") or "").upper(), (row.get("band") or "").lower(),
                _mode_key(row.get("mode")), row.get("qso_date") or "",
                (row.get("time_on") or "")[:4])

    def _was_deleted(self, qso: QSO) -> bool:
        key = self._deleted_key(_qso_to_row(qso))
        where = "call=? AND band=? AND mode=? AND qso_date=? AND minute=?"
        if not self._conn.execute(
                f"SELECT 1 FROM deleted WHERE {where}", key).fetchone():
            return False
        # A contact logged right now by the radio software is a new one.
        if qso._live and (qso._source or "").lower() in ("wsjtx", "wsjt-x", "mshv"):
            self._conn.execute(f"DELETE FROM deleted WHERE {where}", key)
            self._conn.commit()
            return False
        return True

    def history_known(self, source: str) -> bool:
        """True if the history of log *source* has been read completely before.

        Only then is a record unknown to the store a QSO logged while the Hub
        was closed; otherwise it is old history that must not be uploaded.
        """
        with self._lock:
            row = self._conn.execute(
                "SELECT complete FROM history WHERE source=?", (source,)).fetchone()
            if row is not None:
                return bool(row[0])
        known = self.has_source(source)     # databases of older versions
        with self._lock:
            self._conn.execute("INSERT OR IGNORE INTO history VALUES (?,?)",
                               (source, int(known)))
            self._conn.commit()
        return known

    def history_done(self, source: str) -> None:
        with self._lock:
            self._conn.execute("INSERT OR REPLACE INTO history VALUES (?,1)", (source,))
            self._conn.commit()

    def is_deleted(self, qso: QSO) -> bool:
        """True if *qso* was deleted and no such record exists any more."""
        key = self._deleted_key(_qso_to_row(qso))
        with self._lock:
            if not self._conn.execute(
                    "SELECT 1 FROM deleted WHERE call=? AND band=? AND mode=? "
                    "AND qso_date=? AND minute=?", key).fetchone():
                return False
            rows = self._conn.execute(
                "SELECT * FROM qsos WHERE UPPER(call)=? AND qso_date=?",
                (key[0], key[3])).fetchall()
        return not any(self._deleted_key(dict(r)) == key for r in rows)

    def restore(self, qsos: list[QSO]) -> None:
        """Forget that these contacts were deleted, so they can come back."""
        with self._lock:
            for qso in qsos:
                self._conn.execute(
                    "DELETE FROM deleted WHERE call=? AND band=? AND mode=? "
                    "AND qso_date=? AND minute=?", self._deleted_key(_qso_to_row(qso)))
            self._conn.commit()

    def put_back(self, qso: QSO, row_id: int, copies: list[QSO]) -> bool:
        """Write *qso*, saved before an edit or merge, back into its row.

        *copies* are all records of the same safety copy.  A value found in
        none of them arrived later (a confirmation, say) and is not lost.
        Returns False if the row now holds another contact.
        """
        wanted = _qso_to_row(qso)
        saved = [_qso_to_row(q) for q in copies]
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM qsos WHERE id=?", (row_id,)).fetchone()
            if row is None:                     # removed by the merge
                columns = {**wanted, "id": row_id,
                           "_priority": _source_tier(qso._source)}
                names = ", ".join(f'"{k}"' for k in columns)
                marks = ", ".join("?" for _ in columns)
                self._conn.execute(f"INSERT INTO qsos ({names}) VALUES ({marks})",
                                   list(columns.values()))
                self._conn.commit()
                self._invalidate_read_cache()
                return True
            if ((row["call"] or "").upper()
                    not in {(c["call"] or "").upper() for c in saved}
                    or row["qso_date"] != wanted["qso_date"]
                    or (row["band"] or "").lower() != (wanted["band"] or "").lower()):
                return False
            columns = {}
            for name in _QSO_FIELDS:
                new, now = wanted[name], row[name]
                later = now not in (None, "") and now not in [c[name] for c in saved]
                if later and (new in (None, "") or _is_status_field(name)):
                    continue
                columns[name] = new
            seen = set().union(*(_unpack_extra(c["_extra"]) for c in saved))
            extra = {k: v for k, v in _unpack_extra(row["_extra"]).items()
                     if k not in seen}
            columns["_extra"] = _pack_extra({**extra, **qso.extra})
            parts = [s for c in saved for s in (c["_source"] or "").split("+")]
            sources = (qso._source.split("+")
                       + [s for s in (row["_source"] or "").split("+")
                          if s not in parts])
            columns["_source"] = "+".join(dict.fromkeys(filter(None, sources)))
            self._write_columns(row_id, columns)
        return True

    def merge_records(self, keeper: QSO, dropped: QSO) -> QSO:
        """Store the user's merge result in *keeper*'s row and remove *dropped*."""
        with self._lock:
            old = self._conn.execute(
                "SELECT * FROM qsos WHERE id=?", (keeper._db_id,)).fetchone()
            if old is None:
                raise LookupError(f"QSO nicht mehr in der Datenbank: {keeper}")
            columns = {k: v for k, v in _qso_to_row(keeper).items()
                       if not k.startswith("_") or k == "_extra"}
            sources = [p for q in (old["_source"], dropped._source)
                       for p in (q or "").split("+") if p]
            columns["_source"] = "+".join(dict.fromkeys(sources))
            columns["_merged"] = int(old["_merged"] or 0) + 1
            self._write_columns(keeper._db_id, columns)
            result = _row_to_qso(self._conn.execute(
                "SELECT * FROM qsos WHERE id=?", (keeper._db_id,)).fetchone())
        # outside the lock: delete() takes it itself
        if dropped._db_id is not None and dropped._db_id != keeper._db_id:
            self.delete([dropped._db_id])
        return result

    def _write_columns(self, row_id: int, columns: dict) -> None:
        """Update columns without counting it as a merge (caller holds _lock)."""
        sets = ", ".join(f'"{k}"=?' for k in columns)
        self._conn.execute(f"UPDATE qsos SET {sets} WHERE id=?",
                           list(columns.values()) + [row_id])
        if not self._in_transaction:
            self._conn.commit()
        self._invalidate_read_cache()

    def set_fields(self, qso: QSO, fields: dict[str, str],
                   source: str = "") -> QSO | None:
        """Set (or clear, with "") *fields* on the stored record matching *qso*.

        Returns the updated record, or None if nothing matched or changed.
        """
        unknown = [k for k in fields if k not in _QSO_FIELDS]
        if unknown:
            raise ValueError(f"unknown QSO fields: {unknown}")
        with self._lock:
            row = None
            if qso._db_id is not None:
                row = self._conn.execute(
                    "SELECT * FROM qsos WHERE id=?", (qso._db_id,)).fetchone()
            if row is None:
                found = self._find_duplicate(qso)
                if found is None:
                    return None
                row = found[1]
            row = dict(row)
            changes = {k: v or None for k, v in fields.items()
                       if row.get(k) != (v or None)}
            sources = [s for s in (row.get("_source") or "").split("+") if s]
            if source and source not in sources:
                changes["_source"] = "+".join(sources + [source])
            if not changes:
                return None
            self._write_columns(row["id"], changes)
            row.update(changes)
            return _row_to_qso(row)

    def fill_empty(self, db_id: int, fields: dict[str, str]) -> QSO | None:
        """Write *fields* where the record with *db_id* has nothing.

        Returns the updated record, or None if it is gone or lacks nothing.
        """
        unknown = [k for k in fields if k not in _QSO_FIELDS]
        if unknown:
            raise ValueError(f"unknown QSO fields: {unknown}")
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM qsos WHERE id=?", (db_id,)).fetchone()
            if row is None:
                return None
            row = dict(row)
            changes = {k: v for k, v in fields.items() if v and not row.get(k)}
            if not changes:
                return None
            self._write_columns(db_id, changes)
            row.update(changes)
            return _row_to_qso(row)

    def upgrade_status(self, qso: QSO) -> QSO | None:
        """Take over "sent" and "confirmed" that *qso* reports for its record.

        Never inserts.  Returns the updated record, or None if nothing changed.
        """
        with self._lock:
            found = self._find_duplicate(qso)
            if found is None:
                return None
            row_id, row = found
            fields = status_upgrades(_row_to_qso(row), qso)
            if not fields:
                return None
            self._write_columns(row_id, fields)
            row.update(fields)
            return _row_to_qso(row)

    def confirm_qrz(self, qso: QSO) -> QSO | None:
        """Note that QRZ.com reports the stored record matching *qso* confirmed.

        Never inserts.  Returns the updated record, or None if nothing changed.
        """
        with self._lock:
            found = self._find_duplicate(qso)
            if found is None:
                log.debug("QRZ-Bestätigung ohne passendes QSO: %s", qso)
                return None
            row_id, row = found
            record = _row_to_qso(row)
            if record.qrz_qsl_rcvd == "Y":
                return None
            record.extra["app_qrzlog_status"] = "C"
            date_ = qso.extra.get("app_qrzlog_qsldate")
            if date_:
                record.extra["app_qrzlog_qsldate"] = date_
            self._write_columns(row_id, {"_extra": _qso_to_row(record)["_extra"]})
            return record

    def _invalidate_read_cache(self) -> None:
        with self._read_cache_lock:
            self._read_cache.clear()
            self._read_cache_generation += 1

    def _schedule_cache_release(self) -> None:
        """Drop the cache later; it only serves bursts.  Hold the cache lock."""
        if self._read_cache_timer:
            self._read_cache_timer.cancel()
        self._read_cache_timer = threading.Timer(
            _CACHE_TTL_S, self._invalidate_read_cache)
        self._read_cache_timer.daemon = True
        self._read_cache_timer.start()

    def get_all(self, order: str = "qso_date ASC, time_on ASC",
                min_sources: int = 0) -> list[QSO]:
        cache_key = (order, min_sources)
        with self._read_cache_lock:
            cached = self._read_cache.get(cache_key)
            if cached is not None:
                # Shallow copies so callers can freely set e.g. qso._live
                # without mutating the cached (or other callers') objects.
                # ``extra`` is shared by reference — no caller mutates it.
                return [copy.copy(q) for q in cached]
            event = self._read_cache_inflight.get(cache_key)
            am_leader = event is None
            if am_leader:
                event = threading.Event()
                self._read_cache_inflight[cache_key] = event
            generation = self._read_cache_generation

        if not am_leader:
            event.wait()
            with self._read_cache_lock:
                cached = self._read_cache.get(cache_key)
            if cached is not None:
                return [copy.copy(q) for q in cached]
            # Leader's result was invalidated before it could be cached
            # (a write landed mid-fetch) — retry, possibly as new leader.
            return self.get_all(order=order, min_sources=min_sources)

        try:
            # Use the dedicated read connection so this never blocks writers.
            with self._rlock:
                if min_sources > 1:
                    rows = self._rconn.execute(
                        f"SELECT * FROM qsos WHERE _merged >= ? ORDER BY {order}",
                        (min_sources - 1,)
                    ).fetchall()
                else:
                    rows = self._rconn.execute(
                        f"SELECT * FROM qsos ORDER BY {order}"
                    ).fetchall()
            result = [_row_to_qso(r) for r in rows]
            with self._read_cache_lock:
                if self._read_cache_generation == generation:
                    self._read_cache[cache_key] = result
                    self._schedule_cache_release()
            return [copy.copy(q) for q in result]
        finally:
            with self._read_cache_lock:
                self._read_cache_inflight.pop(cache_key, None)
            event.set()

    def find_existing(self, qso: QSO,
                      window_s: int | None = None) -> QSO | None:
        """Return the stored QSO matching *qso* by the dedup key, or None.

        Uses the read connection — never blocks writers.
        Returns None when no match is found (e.g. QSO only in remote source).
        """
        if not qso.call or not qso.qso_date:
            return None
        window = window_s or self.time_window_s
        date_val = qso.qso_date
        date_str = date_val.strftime("%Y%m%d") if hasattr(date_val, "strftime") else str(date_val)[:8]
        generic_list = ",".join(f"'{m}'" for m in _GENERIC_MODES)
        band_clause = "AND UPPER(band) = UPPER(?)" if qso.band else ""
        band_params: tuple = (qso.band,) if qso.band else ()
        if qso.time_on:
            time_val = qso.time_on
            if hasattr(time_val, "strftime"):
                from datetime import datetime as _dt
                dt = _dt.combine(date_val, time_val)
            else:
                from datetime import datetime as _dt
                dt = _dt.strptime(f"{date_str}{str(time_val).replace(':','')[:6]:0<6}", "%Y%m%d%H%M%S")
            lo = (dt - timedelta(seconds=window)).strftime("%Y%m%d%H%M%S")
            hi = (dt + timedelta(seconds=window)).strftime("%Y%m%d%H%M%S")
            time_clause = "(time_on IS NOT NULL AND (qso_date || time_on) BETWEEN ? AND ?) OR (time_on IS NULL AND qso_date = ?)"
            time_params = (lo, hi, date_str)
        else:
            time_clause = "qso_date = ?"
            time_params = (date_str,)
        with self._rlock:
            rows = self._rconn.execute(
                f"""SELECT * FROM qsos
                   WHERE UPPER(call) = UPPER(?)
                     {band_clause}
                     AND (
                         {_MODE_KEY_SQL} = ?
                         OR UPPER(?) IN ({generic_list})
                         OR UPPER(mode) IN ({generic_list})
                     )
                     AND ({time_clause})
                """,
                (qso.call,) + band_params + (_mode_key(qso.mode), qso.mode) + time_params,
            ).fetchall()
        match = _closest_match(rows, qso)
        if match is None:
            # a service may lack (or add) a portable prefix or suffix
            wanted = _qso_to_row(qso)
            with self._rlock:
                rows = self._rconn.execute(
                    f"SELECT * FROM qsos WHERE INSTR(UPPER(call), ?) > 0 "
                    f"{band_clause} AND ({time_clause})",
                    (_base_call(qso.call),) + band_params + time_params,
                ).fetchall()
            match = _closest_match(
                [r for r in rows if _call_variant(dict(r), wanted)], qso)
        return _row_to_qso(match) if match else None

    def get_by_ids(self, db_ids: list[int]) -> list[QSO]:
        """Return fresh QSO objects for the given primary keys (preserves order)."""
        if not db_ids:
            return []
        placeholders = ",".join("?" * len(db_ids))
        with self._rlock:
            rows = self._rconn.execute(
                f"SELECT * FROM qsos WHERE id IN ({placeholders})", db_ids
            ).fetchall()
        by_id = {row["id"]: _row_to_qso(row) for row in rows}
        return [by_id[i] for i in db_ids if i in by_id]

    def delete(self, db_ids: list[int]) -> int:
        """Delete QSOs by their primary key. Returns the number of rows removed."""
        if not db_ids:
            return 0
        placeholders = ",".join("?" * len(db_ids))
        with self._lock:
            for row in self._conn.execute(
                    f"SELECT * FROM qsos WHERE id IN ({placeholders})",
                    db_ids).fetchall():
                self._remember_deleted(dict(row))
            cur = self._conn.execute(
                f"DELETE FROM qsos WHERE id IN ({placeholders})", db_ids
            )
            self._conn.commit()
            self._invalidate_read_cache()
        removed = cur.rowcount
        log.info("QsoStore: deleted %d QSO(s)", removed)
        return removed

    def clear_fields(self, db_id: int, field_names: list[str]) -> None:
        """Set the given fields to NULL for a single record.

        This is the only way to erase a value — insert_or_merge silently
        skips empty incoming values, so clearing requires an explicit UPDATE.
        ``field_names`` may contain regular QSO column names or ``extra:<key>``
        for fields stored in the ``_extra`` blob.
        """
        if not db_id:
            return
        col_names = [n for n in field_names
                     if n in _QSO_FIELDS and not n.startswith("extra:")]
        extra_keys = [n[6:] for n in field_names if n.startswith("extra:")]

        with self._lock:
            if col_names:
                set_clause = ", ".join(f"{n} = NULL" for n in col_names)
                self._conn.execute(
                    f"UPDATE qsos SET {set_clause} WHERE id = ?", (db_id,))

            if extra_keys:
                row = self._conn.execute(
                    "SELECT _extra FROM qsos WHERE id = ?", (db_id,)
                ).fetchone()
                if row:
                    extra = _unpack_extra(row[0])
                    for k in extra_keys:
                        extra.pop(k, None)
                    new_extra = _pack_extra(extra)
                    self._conn.execute(
                        "UPDATE qsos SET _extra = ? WHERE id = ?",
                        (new_extra, db_id))

            self._conn.commit()
            self._invalidate_read_cache()

    def clear(self) -> None:
        """Delete all QSOs from the store (irreversible)."""
        with self._lock:
            self._conn.execute("DELETE FROM qsos")
            self._conn.execute("DELETE FROM deleted")
            self._conn.execute("DELETE FROM history")
            self._conn.execute("DELETE FROM origins")
            self._conn.execute("DELETE FROM sqlite_sequence WHERE name='qsos'")
            self._conn.commit()
            self._invalidate_read_cache()
        log.info("QsoStore cleared")

    def count(self) -> int:
        with self._rlock:
            return self._rconn.execute(
                "SELECT COUNT(*) FROM qsos"
            ).fetchone()[0]

    def has_source(self, source_id: str) -> bool:
        """Return True if the store already has QSOs from this source.

        Matches both exact values (``"QLog"``) and composite values
        created by multi-source merges (``"WSJT-X+QLog"``, ``"QLog+LoTW"``).
        """
        with self._rlock:
            row = self._rconn.execute(
                """SELECT 1 FROM qsos
                   WHERE _source = ?
                      OR _source LIKE ?
                      OR _source LIKE ?
                      OR _source LIKE ?
                   LIMIT 1""",
                (source_id,
                 f"{source_id}+%",
                 f"%+{source_id}",
                 f"%+{source_id}+%"),
            ).fetchone()
            return row is not None




    # ------------------------------------------------------------------
    # Duplicate-detection helpers (shared by insert_or_merge + deduplicate)
    # ------------------------------------------------------------------






    _in_transaction = False     # set while a migration must be all or nothing






    def close(self) -> None:
        with self._lock:
            self._conn.close()
        with self._rlock:
            self._rconn.close()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _find_duplicate(self, qso: QSO) -> tuple[int, dict] | None:
        """Return (id, row_dict) of a matching duplicate, or None.

        Mode matching is relaxed: a generic mode (DATA, MFSK …) in
        either the stored or the incoming record matches any other mode
        for the same call/band/time.

        Band matching is relaxed: if the incoming QSO has no band the
        band condition is omitted entirely so that QLog contacts without
        a band value can still match hub records that have band filled in.

        Time matching:
          - Both have time_on  → ±time_window_s window check
          - Stored has no time_on → date-only match (fallback)
          - Incoming has no time_on → date-only match (fallback)
        """
        if not qso.qso_date:
            return None

        generic_list = ",".join(f"'{m}'" for m in _GENERIC_MODES)
        date_str = qso.qso_date.strftime("%Y%m%d")

        # Band filter — skipped when incoming band is unknown
        if qso.band:
            band_clause = "AND UPPER(band) = UPPER(?)"
            band_params: tuple = (qso.band,)
        else:
            band_clause = ""
            band_params = ()

        if qso.time_on:
            dt = datetime.combine(qso.qso_date, qso.time_on)
            lo = (dt - timedelta(seconds=self.time_window_s)).strftime("%Y%m%d%H%M%S")
            hi = (dt + timedelta(seconds=self.time_window_s)).strftime("%Y%m%d%H%M%S")
            time_clause = "(time_on IS NOT NULL AND (qso_date || time_on) BETWEEN ? AND ?) OR (time_on IS NULL AND qso_date = ?)"
            time_params = (lo, hi, date_str)
        else:
            # Incoming has no time — match any record on the same date
            time_clause = "qso_date = ?"
            time_params = (date_str,)

        rows = self._conn.execute(
            f"""SELECT * FROM qsos
               WHERE UPPER(call) = UPPER(?)
                 {band_clause}
                 AND (
                     {_MODE_KEY_SQL} = ?
                     OR UPPER(?) IN ({generic_list})
                     OR UPPER(mode) IN ({generic_list})
                 )
                 AND ({time_clause})
            """,
            (qso.call,) + band_params + (_mode_key(qso.mode), qso.mode) + time_params,
        ).fetchall()

        match = _closest_match(rows, qso)
        if match is None and qso.time_on and qso.band:
            wanted = _qso_to_row(qso)
            wanted["_source"] = qso._source
            match = next(iter(sorted(
                (dict(r) for r in rows if _online_grid(dict(r), wanted)),
                key=lambda r: _seconds_apart(r, wanted))), None)
        if match is None and qso.time_on and qso.band:
            others = self._conn.execute(
                f"""SELECT * FROM qsos WHERE UPPER(call) = UPPER(?)
                    {band_clause} AND ({time_clause})""",
                (qso.call,) + band_params + time_params).fetchall()
            match = _closest_match(
                [r for r in others if _same_exchange(dict(r), wanted)], qso)
            if match is None:
                others = self._conn.execute(
                    f"""SELECT * FROM qsos WHERE qso_date BETWEEN ? AND ?
                        AND INSTR(UPPER(call), ?) > 0
                        {band_clause} AND ({time_clause})""",
                    # the dates let the index skip the rest of the log
                    (lo[:8], hi[:8], _base_call(qso.call))
                    + band_params + time_params).fetchall()
                match = _closest_match(
                    [r for r in others if _call_variant(dict(r), wanted)], qso)
        return (match["id"], match) if match else None

    def _insert(self, qso: QSO, tier: int = _DEFAULT_TIER) -> None:
        row = _qso_to_row(qso)
        row["_priority"] = tier
        cols = ", ".join(f'"{k}"' for k in row.keys())
        placeholders = ", ".join("?" for _ in row)
        cur = self._conn.execute(
            f"INSERT INTO qsos ({cols}) VALUES ({placeholders})",
            list(row.values()),
        )
        self._conn.commit()
        qso._db_id = cur.lastrowid
        self._invalidate_read_cache()

    def _update(self, row_id: int, row: dict) -> None:
        sets = ", ".join(f'"{k}"=?' for k in row if k != "id")
        vals = [v for k, v in row.items() if k != "id"]
        self._conn.execute(
            f'UPDATE qsos SET {sets}, _merged=_merged+1 WHERE id=?',
            vals + [row_id],
        )
        if not self._in_transaction:
            self._conn.commit()
        self._invalidate_read_cache()
