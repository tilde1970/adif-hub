"""Duplicate clean-up and database migrations of the store."""

from __future__ import annotations
import logging
from contextlib import contextmanager
from .adif_modes import ADIF_VERSION, to_hub
from .merge_rules import (
    _DEFAULT_TIER,
    _GENERIC_MODES,
    _MODE_KEY_SQL,
    _base_call,
    _call_variant,
    _online_grid,
    _merge_into,
    _mode_key,
    _online_only,
    _pack_extra,
    _row_to_qso,
    _same_exchange,
    _seconds_apart,
    _separate_contacts,
    _source_tier,
)

log = logging.getLogger(__name__)




class StoreMaintenance:
    """Duplicate clean-up and database migrations of the store."""

    @contextmanager
    def _all_or_nothing(self):
        """Hold the write lock; commit everything at the end or nothing."""
        with self._lock:
            self._in_transaction = True
            try:
                yield
                self._conn.commit()
            except BaseException:
                self._conn.rollback()
                raise
            finally:
                self._in_transaction = False
                self._invalidate_read_cache()

    def deduplicate(self) -> int:
        """Find and merge near-duplicate rows using the same ±time_window_s
        logic as insert_or_merge().

        Two records are considered duplicates when they share the same
        CALL + BAND + MODE (or one is a generic mode) + QSO_DATE and their
        TIME_ON values are within ±time_window_s seconds of each other.

        The oldest record (smallest id) is kept; all field values from newer
        records are merged into it.  Newer rows are then deleted.

        Returns the number of rows removed.
        """
        with self._all_or_nothing():
            # Load all rows sorted so near-duplicates are adjacent.
            rows = self._conn.execute(
                f"""SELECT * FROM qsos
                   ORDER BY UPPER(COALESCE(call,'')),
                            UPPER(COALESCE(band,'')),
                            {_MODE_KEY_SQL},
                            COALESCE(qso_date,''),
                            COALESCE(time_on,'')"""
            ).fetchall()

            to_delete: set[int] = set()
            # keep_id → merged row dict (will be written back once at the end)
            to_update: dict[int, dict] = {}
            removed = 0

            for i, raw_a in enumerate(rows):
                row_id_a = raw_a["id"]
                if row_id_a in to_delete:
                    continue
                keep_row = to_update.get(row_id_a, dict(raw_a))
                merged_into_this = 0  # how many rows were absorbed by THIS anchor

                for raw_b in rows[i + 1 :]:
                    row_id_b = raw_b["id"]
                    if row_id_b in to_delete:
                        continue
                    # Rows are sorted: once call/band/mode/date differ we stop.
                    if not self._same_identity(keep_row, dict(raw_b)):
                        break
                    if (not self._within_window(keep_row, dict(raw_b))
                            or (_separate_contacts(keep_row, dict(raw_b))
                                and not _online_grid(keep_row, dict(raw_b)))):
                        continue
                    # Merge raw_b into keep_row
                    dup_qso = _row_to_qso(raw_b)
                    keep_row, _ = _merge_into(keep_row, dup_qso)
                    to_delete.add(row_id_b)
                    removed += 1
                    merged_into_this += 1

                if merged_into_this:
                    to_update[row_id_a] = keep_row

            for row_id in to_delete:
                self._conn.execute("DELETE FROM qsos WHERE id=?", (row_id,))
            for row_id, row in to_update.items():
                self._update(row_id, row)
            removed += self._merge_wrong_modes()
            removed += self._merge_call_variants()

            log.info("Deduplicate: %d row(s) removed", removed)
            return removed

    def _merge_wrong_modes(self) -> int:
        """Merge online-only rows that differ from a logged contact in mode only.

        Caller holds _lock.
        """
        removed = 0
        rows = self._conn.execute(
            "SELECT id, _source FROM qsos WHERE time_on IS NOT NULL").fetchall()
        for row_id in [r["id"] for r in rows if _online_only(r["_source"])]:
            stray = dict(self._conn.execute(
                "SELECT * FROM qsos WHERE id=?", (row_id,)).fetchone())
            candidates = self._conn.execute(
                """SELECT * FROM qsos WHERE id != ? AND UPPER(call) = UPPER(?)
                   AND UPPER(band) = UPPER(?) AND qso_date = ?
                   AND time_on IS NOT NULL""",
                (row_id, stray["call"], stray["band"], stray["qso_date"])).fetchall()
            matches = [dict(r) for r in candidates
                       if self._within_window(dict(r), stray)
                       and _same_exchange(dict(r), stray)]
            if not matches:
                continue
            keep = min(matches, key=lambda r: _seconds_apart(r, stray))
            merged, _ = _merge_into(keep, _row_to_qso(stray), 3,
                                    int(keep.get("_priority") or _DEFAULT_TIER))
            self._conn.execute("DELETE FROM qsos WHERE id=?", (row_id,))
            self._update(keep["id"], merged)
            removed += 1
        return removed

    def _merge_call_variants(self) -> int:
        """Merge online-only rows that differ from a logged contact in the
        portable prefix or suffix of the call only.  Caller holds _lock.
        """
        removed = 0
        rows = self._conn.execute(
            "SELECT id, _source FROM qsos WHERE time_on IS NOT NULL").fetchall()
        for row_id in [r["id"] for r in rows if _online_only(r["_source"])]:
            stray = dict(self._conn.execute(
                "SELECT * FROM qsos WHERE id=?", (row_id,)).fetchone())
            matches = [dict(r) for r in self._conn.execute(
                "SELECT * FROM qsos WHERE id != ? AND qso_date = ? "
                "AND time_on IS NOT NULL AND INSTR(UPPER(call), ?) > 0",
                (row_id, stray["qso_date"], _base_call(stray["call"])))]
            matches = [m for m in matches
                       if self._within_window(m, stray) and _call_variant(m, stray)]
            if not matches:
                continue
            keep = min(matches, key=lambda r: _seconds_apart(r, stray))
            merged, _ = _merge_into(keep, _row_to_qso(stray), 3,
                                    int(keep.get("_priority") or _DEFAULT_TIER))
            self._conn.execute("DELETE FROM qsos WHERE id=?", (row_id,))
            self._update(keep["id"], merged)
            removed += 1
        return removed

    @staticmethod
    def _same_identity(a: dict, b: dict) -> bool:
        """True when two row dicts share call + band + mode (or generic) + date."""
        if (a.get("call") or "").upper() != (b.get("call") or "").upper():
            return False
        if (a.get("qso_date") or "") != (b.get("qso_date") or ""):
            return False
        # Band: if either side is empty, skip the band check
        ba, bb = (a.get("band") or "").upper(), (b.get("band") or "").upper()
        if ba and bb and ba != bb:
            return False
        # Mode: generic modes match anything
        ma, mb = _mode_key(a.get("mode")), _mode_key(b.get("mode"))
        if ma and mb and ma != mb:
            if ma not in _GENERIC_MODES and mb not in _GENERIC_MODES:
                return False
        return True

    def _within_window(self, a: dict, b: dict) -> bool:
        """True when the time_on values of two rows are within time_window_s."""
        ta, tb = a.get("time_on") or "", b.get("time_on") or ""
        if not ta or not tb:
            return True  # One has no time → match by date only
        try:
            def _secs(s: str) -> int:
                s = s.ljust(6, "0")
                return int(s[0:2]) * 3600 + int(s[2:4]) * 60 + int(s[4:6])
            diff = abs(_secs(ta) - _secs(tb))
            if diff > 43200:          # midnight crossing
                diff = 86400 - diff
            return diff <= self.time_window_s
        except (ValueError, IndexError):
            return False

    def _migrate_priorities(self) -> None:
        """One-time: recompute _priority (labels used to rank as tier 2)."""
        with self._lock:
            if self._conn.execute("PRAGMA user_version").fetchone()[0] >= 1:
                return
            rows = self._conn.execute("SELECT id, _source FROM qsos").fetchall()
            self._conn.executemany(
                "UPDATE qsos SET _priority=? WHERE id=?",
                [(_source_tier(r["_source"] or ""), r["id"]) for r in rows])
            self._conn.execute("PRAGMA user_version = 1")
            self._conn.commit()

    def _migrate_mfsk16(self) -> None:
        """One-time: fold "MFSK16" rows into their FT4 twin."""
        with self._lock:
            if self._conn.execute("PRAGMA user_version").fetchone()[0] >= 2:
                return
            removed = 0
            for row in self._conn.execute(
                    "SELECT * FROM qsos WHERE UPPER(mode)='MFSK16'").fetchall():
                for twin in self._conn.execute(
                        "SELECT * FROM qsos WHERE UPPER(mode)='FT4' "
                        "AND UPPER(call)=UPPER(?) AND UPPER(band)=UPPER(?) "
                        "AND qso_date=?",
                        (row["call"], row["band"], row["qso_date"])).fetchall():
                    if (not self._within_window(dict(twin), dict(row))
                            or _separate_contacts(dict(twin), dict(row))):
                        continue
                    merged, _ = _merge_into(dict(twin), _row_to_qso(row))
                    merged["mode"] = "FT4"
                    self._update(twin["id"], merged)
                    self._conn.execute("DELETE FROM qsos WHERE id=?", (row["id"],))
                    removed += 1
                    break
            self._conn.execute("PRAGMA user_version = 2")
            self._conn.commit()
            self._invalidate_read_cache()
            if removed:
                log.info("Store: %d doppelte MFSK16-Zeile(n) mit FT4 zusammengeführt",
                         removed)

    def _migrate_qsl_dates(self) -> None:
        """One-time: QSLRDATE/QSLSDATE used to end up in the unknown fields."""
        with self._lock:
            if self._conn.execute("PRAGMA user_version").fetchone()[0] >= 3:
                return
            for row in self._conn.execute(
                    "SELECT * FROM qsos WHERE _extra LIKE '%qsl_date=%' "
                    "OR _extra LIKE '%qslrdate=%' "
                    "OR _extra LIKE '%qslsdate=%'").fetchall():
                qso = _row_to_qso(row)
                received = qso.extra.pop("qslrdate", "")
                sent = qso.extra.pop("qslsdate", "")
                if not received and not sent:
                    continue
                changes = {"_extra": _pack_extra(qso.extra)}
                # Without paper-QSL status the dates belong to LoTW.
                if received:
                    if qso.qsl_rcvd.upper() == "Y":
                        changes["qsl_rdate"] = qso.qsl_rdate or received
                    elif qso.lotw_qsl_rcvd.upper() in ("Y", "V"):
                        changes["lotw_qslrdate"] = qso.lotw_qslrdate or received
                if sent and qso.qsl_sent.upper() == "Y":
                    changes["qsl_sdate"] = qso.qsl_sdate or sent
                self._write_columns(row["id"], changes)
            self._conn.execute("PRAGMA user_version = 3")
            self._conn.commit()

    def _migrate_submodes(self) -> None:
        """All or nothing: a half-done run could not find the twins again."""
        with self._lock:
            self._in_transaction = True
            try:
                self._migrate_submodes_locked()
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            finally:
                self._in_transaction = False

    def _migrate_submodes_locked(self) -> None:
        """Once per ADIF version: one spelling per mode (adif_modes.to_hub).

        Merges rows with their twins from services that spell it differently.
        """
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        done = self._conn.execute(
            "SELECT value FROM meta WHERE key='adif_modes'").fetchone()
        if done and done[0] == ADIF_VERSION:
            return
        changed = []
        for row in self._conn.execute(
                "SELECT id, mode, submode FROM qsos").fetchall():
            old = (row["mode"] or "", row["submode"] or "")
            new = to_hub(*old)
            if new != old:
                self._write_columns(row["id"], {"mode": new[0],
                                                "submode": new[1] or None})
                changed.append(row["id"])
        removed = 0
        for row_id in changed:
            row = self._conn.execute(
                "SELECT * FROM qsos WHERE id=?", (row_id,)).fetchone()
            if row is None:      # merged into an earlier one
                continue
            row = dict(row)
            twins = [dict(t) for t in self._conn.execute(
                "SELECT * FROM qsos WHERE id != ? AND UPPER(mode)=UPPER(?) "
                "AND UPPER(call)=UPPER(?) AND UPPER(band)=UPPER(?) "
                "AND qso_date=?",
                (row_id, row["mode"], row["call"], row["band"],
                 row["qso_date"]))]
            for twin in twins:
                if (not self._within_window(row, twin)
                        or _separate_contacts(row, twin)):
                    continue
                row, _ = _merge_into(
                    row, _row_to_qso(twin),
                    int(twin.get("_priority") or _DEFAULT_TIER),
                    int(row.get("_priority") or _DEFAULT_TIER))
                self._conn.execute("DELETE FROM qsos WHERE id=?", (twin["id"],))
                removed += 1
            self._update(row_id, row)
        # deleted contacts carry no submode; VARA HF is the usual one
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS deleted "
            "(call TEXT, band TEXT, mode TEXT, qso_date TEXT, minute TEXT)")
        for (mode,) in self._conn.execute(
                "SELECT DISTINCT mode FROM deleted").fetchall():
            new = ("VARA HF" if (mode or "").upper() == "DYNAMIC"
                   else to_hub(mode or "", "")[0])
            if new != (mode or ""):
                self._conn.execute(
                    "UPDATE deleted SET mode=? WHERE mode=?", (new, mode))
        self._conn.execute(
            "INSERT OR REPLACE INTO meta VALUES ('adif_modes', ?)",
            (ADIF_VERSION,))
        self._invalidate_read_cache()
        if removed:
            log.info("Store: %d doppelte Zeile(n) nach Mode-Angleich "
                     "zusammengeführt", removed)

    def _migrate_calls_and_bands(self) -> None:
        """One-time: bands in lower case, call variants of online services merged."""
        with self._lock:
            if self._conn.execute(
                    "SELECT 1 FROM meta WHERE key='call_variants'").fetchone():
                return
            self._conn.execute(
                "UPDATE qsos SET band = LOWER(band) WHERE band != LOWER(band)")
            removed = self._merge_call_variants()
            self._conn.execute("INSERT INTO meta VALUES ('call_variants', '1')")
            self._conn.commit()
            self._invalidate_read_cache()
            if removed:
                log.info("Store: %d doppelte Zeile(n) mit abweichendem "
                         "Rufzeichen-Zusatz zusammengeführt", removed)

    def _migrate_lotw_sent(self) -> None:
        """One-time: what LoTW confirmed was sent there."""
        with self._lock:
            if self._conn.execute(
                    "SELECT 1 FROM meta WHERE key='lotw_sent'").fetchone():
                return
            self._conn.execute(
                "UPDATE qsos SET lotw_qsl_sent='Y' "
                "WHERE UPPER(lotw_qsl_rcvd) IN ('Y','V') "
                "AND UPPER(COALESCE(lotw_qsl_sent,'')) != 'Y'")
            self._conn.execute("INSERT INTO meta VALUES ('lotw_sent', '1')")
            self._conn.commit()
            self._invalidate_read_cache()

    def _migrate_source_names(self) -> None:
        """Normalise legacy filename-based _source values to proper labels.

        Before the label-consistency fix, AdifFileSource wrote QSOs with
        the raw filename (e.g. ``wsjtx_log.adi``) instead of the configured
        label (``WSJT-X ADIF``).  This one-time migration remaps those
        parts in existing rows and deduplicates the result.

        Idempotent: rows that don't contain any known filename are skipped.
        """
        # raw filename → proper label (AdifFileSource default labels)
        remap = {
            "wsjtx_log.adi": "WSJT-X ADIF",
            "mshvlog.adi":   "MSHV ADIF",
        }
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, _source FROM qsos WHERE _source IS NOT NULL"
            ).fetchall()
            updated = 0
            for row in rows:
                src = row[1] or ""
                parts = [s for s in src.split("+") if s]
                new_parts: list[str] = []
                changed = False
                for part in parts:
                    mapped = remap.get(part)
                    if mapped:
                        if mapped not in new_parts:
                            new_parts.append(mapped)
                        changed = True
                    else:
                        if part not in new_parts:
                            new_parts.append(part)
                if changed:
                    new_src = "+".join(new_parts)
                    self._conn.execute(
                        "UPDATE qsos SET _source = ? WHERE id = ?",
                        (new_src, row[0]),
                    )
                    updated += 1
            if updated:
                self._conn.commit()
                log.info("Store: _source-Migration: %d Zeile(n) bereinigt "
                         "(wsjtx_log.adi/mshvlog.adi → korrekte Labels)", updated)
