"""Write QSOs directly into a QLog SQLite contacts table.

QLog schema documented in res/sql/migration_001.sql + subsequent migrations
at https://github.com/foldynl/QLog
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .mojibake import repair
from .qso import MFSK_SUBMODES, QSO
from .store import _STATUS_RANK

log = logging.getLogger(__name__)

_DEFAULT_DB = Path.home() / ".local" / "share" / "hamradio" / "QLog" / "qlog.db"

# QSL status values accepted by QLog CHECK constraints
_QSL_RCVD = frozenset({"N", "Y", "R", "I"})
_QSL_SENT = frozenset({"N", "Y", "R", "Q", "I"})


def _qsl_rcvd(val: str) -> str:
    return val if val.upper() in _QSL_RCVD else "N"


def _qsl_sent(val: str) -> str:
    return val if val.upper() in _QSL_SENT else "N"


def _is_status_upgrade(column: str, old, new) -> bool:
    """True if *new* is a higher QSL/upload status than QLog's *old* one.

    "M" (modified) and "I" (ignore) in QLog are left alone.
    """
    if not column.endswith(("_sent", "_rcvd", "_upload_status")):
        return False
    old, new = str(old).upper(), str(new).upper()
    if old in ("M", "I"):
        return False
    return _STATUS_RANK.get(new, -1) > _STATUS_RANK.get(old, 99)


def _int_or_none(val: str) -> int | None:
    try:
        return int(val) if val else None
    except (ValueError, TypeError):
        return None


def _float_or_none(val) -> float | None:
    try:
        return float(val) if val else None
    except (ValueError, TypeError):
        return None


def _f(qso: QSO, attr: str) -> str | None:
    """Return the effective field value: dataclass attr → extra fallback."""
    return getattr(qso, attr, None) or qso.extra.get(attr) or None


def qso_to_contacts_row(qso: QSO) -> dict:
    """Convert a QSO object to a dict suitable for INSERT INTO contacts.

    Only non-empty / non-None values are included so that QLog's column
    defaults (e.g. qsl_rcvd = 'N') apply automatically where we have no data.
    Exception: qsl_rcvd and qsl_sent are always included because they have
    NOT NULL constraints.
    """
    def _ts(d, t) -> str | None:
        if d and t:
            return f"{d}T{str(t)[:8]}+00:00"
        return None

    row: dict = {
        # NOT NULL → always present
        "callsign":     qso.call or "",
        "qsl_rcvd":     _qsl_rcvd(qso.qsl_rcvd),
        "qsl_sent":     _qsl_sent(qso.qsl_sent),
        "lotw_qsl_rcvd": _qsl_rcvd(qso.lotw_qsl_rcvd),
        "lotw_qsl_sent": _qsl_sent(qso.lotw_qsl_sent),
        "eqsl_qsl_rcvd": _qsl_rcvd(qso.eqsl_qsl_rcvd),
        "eqsl_qsl_sent": _qsl_sent(qso.eqsl_qsl_sent),
    }

    mode, submode = _f(qso, "mode"), _f(qso, "submode")
    if mode and mode.upper() in MFSK_SUBMODES:
        mode, submode = "MFSK", mode.upper()

    # Nullable columns — only set when we have a value
    optional: dict = {
        "start_time":       _ts(qso.qso_date, qso.time_on),
        "end_time":         _ts(qso.qso_date_off or qso.qso_date, qso.time_off),
        "band":             _f(qso, "band"),
        "mode":             mode,
        "submode":          submode,
        "freq":             _float_or_none(qso.freq),
        "freq_rx":          _float_or_none(qso.freq_rx),
        "band_rx":          _f(qso, "band_rx"),
        "rst_sent":         _f(qso, "rst_sent"),
        "rst_rcvd":         _f(qso, "rst_rcvd"),
        "name":             _f(qso, "name"),
        # QLog displays *_intl columns in its table view.  Mirror every text
        # field to its _intl counterpart so externally-written contacts appear
        # exactly like contacts logged via QLog's own pipeline.
        "name_intl":        _f(qso, "name"),
        "qth":              _f(qso, "qth"),
        "qth_intl":         _f(qso, "qth"),
        "gridsquare":       _f(qso, "gridsquare"),
        "gridsquare_ext":   _f(qso, "gridsquare_ext"),
        "lat":              _f(qso, "lat"),
        "lon":              _f(qso, "lon"),
        "dxcc":             _int_or_none(_f(qso, "dxcc")),
        "country":          _f(qso, "country"),
        "country_intl":     _f(qso, "country"),
        "cont":             _f(qso, "cont"),
        "cqz":              _int_or_none(_f(qso, "cqz")),
        "ituz":             _int_or_none(_f(qso, "ituz")),
        "pfx":              _f(qso, "pfx"),
        "state":            _f(qso, "state"),
        "cnty":             _f(qso, "cnty"),
        "iota":             _f(qso, "iota"),
        "tx_pwr":           _float_or_none(qso.tx_pwr),
        "qsl_rdate":        _f(qso, "qsl_rdate"),
        "qsl_sdate":        _f(qso, "qsl_sdate"),
        "lotw_qslrdate":    _f(qso, "lotw_qslrdate"),
        "lotw_qslsdate":    _f(qso, "lotw_qslsdate"),
        "eqsl_qslrdate":    _f(qso, "eqsl_qslrdate"),
        "eqsl_qslsdate":    _f(qso, "eqsl_qslsdate"),
        "comment":          _f(qso, "comment"),
        "comment_intl":     _f(qso, "comment"),
        "notes":            _f(qso, "notes"),
        "notes_intl":       _f(qso, "notes"),
        "station_callsign": _f(qso, "station_callsign"),
        # QLog only displays name/qth in the table view for contacts that have
        # 'operator' set (filled by QLog's own logging pipeline from the station
        # profile).  Fall back to station_callsign so externally-written records
        # are treated the same as live-logged ones.
        "operator":         (_f(qso, "operator")
                             or _f(qso, "station_callsign")
                             or None),
        "owner_callsign":   _f(qso, "owner_callsign"),
        "rig":              _f(qso, "rig"),
        "rig_intl":         _f(qso, "rig"),
        "my_gridsquare":    _f(qso, "my_gridsquare"),
        "my_gridsquare_ext":_f(qso, "my_gridsquare_ext"),
        "my_city":          _f(qso, "my_city"),
        "my_city_intl":     _f(qso, "my_city"),
        "my_cnty":          _f(qso, "my_cnty"),
        "my_country":       _f(qso, "my_country"),
        "my_country_intl":  _f(qso, "my_country"),
        "my_cq_zone":       _int_or_none(qso.my_cq_zone),
        "my_itu_zone":      _int_or_none(qso.my_itu_zone),
        "my_dxcc":          _int_or_none(qso.my_dxcc),
        "my_iota":          _f(qso, "my_iota"),
        "my_lat":           _f(qso, "my_lat"),
        "my_lon":           _f(qso, "my_lon"),
        "my_name":          _f(qso, "my_name"),
        "my_name_intl":     _f(qso, "my_name"),
        "my_rig":           _f(qso, "my_rig"),
        "my_rig_intl":      _f(qso, "my_rig"),
        "my_sig":           _f(qso, "my_sig"),
        "my_sig_intl":      _f(qso, "my_sig"),
        "my_sig_info":      _f(qso, "my_sig_info"),
        "my_sig_info_intl": _f(qso, "my_sig_info"),
        "my_sota_ref":      _f(qso, "my_sota_ref"),
        "my_state":         _f(qso, "my_state"),
        "my_arrl_sect":     _f(qso, "my_arrl_sect"),
        "my_wwff_ref":      _f(qso, "my_wwff_ref"),
        "my_pota_ref":      _f(qso, "my_pota_ref"),
        "sota_ref":         _f(qso, "sota_ref"),
        "wwff_ref":         _f(qso, "wwff_ref"),
        "pota_ref":         _f(qso, "pota_ref"),
        "sig":              _f(qso, "sig"),
        "sig_intl":         _f(qso, "sig"),
        "sig_info":         _f(qso, "sig_info"),
        "sig_info_intl":    _f(qso, "sig_info"),
        "prop_mode":        _f(qso, "prop_mode"),
        "sat_name":         _f(qso, "sat_name"),
        "sat_mode":         _f(qso, "sat_mode"),
        "contest_id":       _f(qso, "contest_id"),
        "srx":              _int_or_none(qso.srx),
        "stx":              _int_or_none(qso.stx),
        "srx_string":       _f(qso, "srx_string"),
        "stx_string":       _f(qso, "stx_string"),
        "class":            qso.class_ or qso.extra.get("class_") or None,
        "check":            _f(qso, "check"),
        "precedence":       _f(qso, "precedence"),
        "email":            _f(qso, "email"),
        "web":              _f(qso, "web"),
        "k_index":          _int_or_none(qso.k_index),
        "sfi":              _int_or_none(qso.sfi),
        "usaca_counties":   _f(qso, "usaca_counties"),
        "vucc_grids":       _f(qso, "vucc_grids"),
        "eq_call":          _f(qso, "eq_call"),
        "contacted_op":     _f(qso, "contacted_op"),
        "qsl_via":          _f(qso, "qsl_via"),
    }
    row.update({k: v for k, v in optional.items() if v is not None})
    return row


# Fields the user may overwrite in QLog → columns that have to change.
OVERWRITE_FIELDS: dict[str, tuple[str, ...]] = {
    "name": ("name", "name_intl"),
    "qth": ("qth", "qth_intl"),
    "gridsquare": ("gridsquare",),
}
# Same contact if call and band match within this time (as in the hub's dedup).
_MATCH_WINDOW = timedelta(seconds=120)


def _find_contact(conn: sqlite3.Connection, row: dict) -> sqlite3.Row | None:
    """Return the QLog contact *row* describes, or None.

    QLog stores times as "…T17:27:30.000+00:00", so compare to the second and
    not the whole text.  If clocks differ slightly, take the closest contact
    with the same call, band and mode.
    """
    start = row.get("start_time")
    if not start:
        return None
    exact = conn.execute(
        "SELECT * FROM contacts WHERE upper(callsign) = upper(?) "
        "AND substr(start_time, 1, 19) = ?", (row["callsign"], start[:19])
    ).fetchone()
    if exact is not None:
        return exact

    wanted = datetime.fromisoformat(start[:19])
    day = timedelta(days=1)
    modes = {str(row.get(k) or "").upper() for k in ("mode", "submode")} - {""}
    if "MFSK16" in modes:       # how some logs label old FT4 contacts
        modes |= {"FT4", "MFSK"}
    best, best_gap = None, _MATCH_WINDOW
    for found in conn.execute(
        "SELECT * FROM contacts WHERE upper(callsign) = upper(?) "
        "AND substr(start_time, 1, 10) BETWEEN ? AND ?",
        (row["callsign"], str((wanted - day).date()), str((wanted + day).date())),
    ):
        gap = abs(datetime.fromisoformat(found["start_time"][:19]) - wanted)
        same_band = (found["band"] or "").lower() == (row.get("band") or "").lower()
        found_modes = {str(found[k] or "").upper() for k in ("mode", "submode")}
        if same_band and modes & found_modes and gap <= best_gap:
            best, best_gap = found, gap
    return best


def plan_overwrites(qsos: list[QSO], db_path: Path | str | None = None) -> list[dict]:
    """Return the filled QLog values the hub would change.

    Empty QLog fields are not listed; the normal write fills them anyway.
    Read-only.  Each entry: id, call, date, field, old, new.
    """
    path = Path(db_path) if db_path else _DEFAULT_DB
    if not path.exists():
        raise FileNotFoundError(f"QLog-Datenbank nicht gefunden: {path}")

    changes: dict[tuple[int, str], dict] = {}
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        for qso in qsos:
            row = qso_to_contacts_row(qso)
            found = _find_contact(conn, row)
            if found is None:
                continue
            for field in OVERWRITE_FIELDS:
                old, new = found[field] or "", (row.get(field) or "").strip()
                if not old.strip() or not new or old.strip() == new:
                    continue
                # A locator differing only in case or precision is no gain.
                if field == "gridsquare" and old.upper().startswith(new.upper()):
                    continue
                changes[found["id"], field] = {
                    "id": found["id"], "call": found["callsign"],
                    "date": found["start_time"][:10], "field": field,
                    "old": old, "new": new,
                }
    finally:
        conn.close()
    return list(changes.values())


def plan_encoding_fixes(db_path: Path | str | None = None) -> list[dict]:
    """Return the changes that repair mis-decoded text in any QLog column.

    Read-only.  A column and its "_intl" twin become one entry when both
    repair to the same text; "columns" holds the old value of each.
    """
    path = Path(db_path) if db_path else _DEFAULT_DB
    if not path.exists():
        raise FileNotFoundError(f"QLog-Datenbank nicht gefunden: {path}")

    changes: list[dict] = []
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        for row in conn.execute("SELECT * FROM contacts ORDER BY start_time DESC"):
            found: dict[tuple[str, str], dict] = {}
            for column in row.keys():
                old = row[column]
                if not isinstance(old, str) or (new := repair(old)) == old:
                    continue
                field = column.removesuffix("_intl")
                entry = found.setdefault((field, new), {
                    "id": row["id"], "call": row["callsign"],
                    "date": (row["start_time"] or "")[:10], "field": field,
                    "old": old, "new": new, "columns": {}})
                entry["columns"][column] = old
            changes += found.values()
    finally:
        conn.close()
    return changes


def apply_overwrites(changes: list[dict], db_path: Path | str | None = None) -> int:
    """Write the confirmed *changes* of a plan_…() function; return the count."""
    path = Path(db_path) if db_path else _DEFAULT_DB
    done = 0
    conn = sqlite3.connect(str(path), timeout=5)
    try:
        conn.create_function(
            "REGEXP", 2,
            lambda pattern, string: (
                bool(re.search(pattern, string)) if string is not None else False
            ),
        )
        with conn:
            for change in changes:
                # column → value it must still hold (what the user saw)
                expected = change.get("columns") or {change["field"]: change["old"]}
                columns = change.get("columns") or OVERWRITE_FIELDS[change["field"]]
                sets = ", ".join(f'"{c}"=?' for c in columns)
                same = " AND ".join(f'"{c}"=?' for c in expected)
                done += conn.execute(
                    f"UPDATE contacts SET {sets} WHERE id=? AND {same}",
                    [change["new"]] * len(columns) + [change["id"], *expected.values()],
                ).rowcount
    finally:
        conn.close()
    return done


def backup_qlog_db(db_path: Path) -> Path:
    """Create a timestamped backup copy of the QLog database.

    The backup is placed in the same directory as the original with the
    name  ``<stem>_backup_YYYYMMDD_HHMMSS<suffix>``  (e.g.
    ``qlog_backup_20240401_143012.db``).

    Returns the path of the newly created backup file.
    Raises FileNotFoundError when the source database does not exist.
    """
    if not db_path.exists():
        raise FileNotFoundError(f"QLog-Datenbank nicht gefunden: {db_path}")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = db_path.parent / f"{db_path.stem}_backup_{stamp}{db_path.suffix}"
    # SQLite's backup also includes what is still in the WAL file.
    source = sqlite3.connect(str(db_path), timeout=5)
    target = sqlite3.connect(str(backup))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    log.info("QLog-Backup erstellt: %s", backup)
    return backup


def write_qsos_to_qlog(qsos: list[QSO],
                       db_path: Path | str | None = None,
                       backup: bool = False,
                       ) -> tuple[int, int, int, int, Path | None]:
    """Insert QSOs into a QLog SQLite database.

    Existing contacts (see _find_contact) only get their empty fields filled
    and their QSL/upload status raised.

    Args:
        qsos:    QSO objects to write.
        db_path: Path to the QLog SQLite file; defaults to the standard location.
        backup:  When True, a timestamped backup is created before any write.

    Returns:
        (inserted_count, merged_count, skipped_count, max_id, backup_path)

        inserted    — new rows added
        merged      — existing rows where at least one empty field was filled in
        skipped     — existing rows already complete (nothing to add)
        max_id      — highest new contacts.id, or 0 if nothing was inserted
        backup_path — Path of the backup file, or None when backup=False
    """
    path = Path(db_path) if db_path else _DEFAULT_DB
    if not path.exists():
        raise FileNotFoundError(f"QLog-Datenbank nicht gefunden: {path}")

    backup_path: Path | None = None
    if backup:
        backup_path = backup_qlog_db(path)

    inserted = 0
    merged   = 0
    skipped  = 0
    max_id   = 0

    with sqlite3.connect(str(path)) as conn:
        conn.row_factory = sqlite3.Row
        # Enable WAL so concurrent readers (QLog poller) can read while we
        # write.  busy_timeout lets us wait up to 5 s instead of failing
        # immediately when QLog itself holds a write lock.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        # QLog registers REGEXP as a custom SQLite function; Python's sqlite3
        # doesn't provide it by default, but INSERT triggers may call it.
        conn.create_function(
            "REGEXP", 2,
            lambda pattern, string: (
                bool(re.search(pattern, string)) if string is not None else False
            ),
        )

        # Pre-load DXCC → continent mapping from QLog's own table so we can
        # fill 'cont' for QSOs that don't have it.  QLog needs 'cont' to be
        # set before it will show name/qth in its table view.
        dxcc_cont: dict[int, str] = {}
        try:
            for r in conn.execute(
                "SELECT dxcc, cont FROM dxcc_entities_ad1c WHERE cont IS NOT NULL"
            ).fetchall():
                dxcc_cont[int(r[0])] = r[1]
        except Exception:
            pass  # table absent in very old QLog versions — ignore

        for qso in qsos:
            row = qso_to_contacts_row(qso)
            # Fill 'cont' from QLog's DXCC table when missing
            if not row.get("cont") and row.get("dxcc"):
                cont = dxcc_cont.get(int(row["dxcc"]))
                if cont:
                    row["cont"] = cont
            start_time = row.get("start_time")

            # Check whether this contact already exists in QLog
            existing = _find_contact(conn, row)

            if existing is None:
                # New contact — insert
                cols = ", ".join(f'"{k}"' for k in row)
                placeholders = ", ".join("?" for _ in row)
                cur = conn.execute(
                    f"INSERT INTO contacts ({cols}) VALUES ({placeholders})",
                    list(row.values()),
                )
                new_id = cur.lastrowid or 0
                max_id = max(max_id, new_id)
                log.info("QLog: inserted %s @ %s (id=%d)",
                         row["callsign"], start_time, new_id)
                inserted += 1
            else:
                # Contact exists — fill only NULL / empty fields (merge)
                updates: dict[str, object] = {}
                for col, val in row.items():
                    # keep QLog's own timestamps
                    if val is None or col == "start_time":
                        continue
                    existing_val = existing[col] if col in existing.keys() else None
                    if existing_val is None or existing_val == "":
                        updates[col] = val
                    elif _is_status_upgrade(col, existing_val, val):
                        updates[col] = val

                # Backfill _intl columns from the existing non-intl values when
                # ADIF Hub itself doesn't carry the data (e.g. names that came
                # from QLog's own callbook lookup but were never mirrored).
                _intl_pairs = [
                    ("name_intl",        "name"),
                    ("qth_intl",         "qth"),
                    ("country_intl",     "country"),
                    ("comment_intl",     "comment"),
                    ("notes_intl",       "notes"),
                    ("rig_intl",         "rig"),
                    ("my_name_intl",     "my_name"),
                    ("my_rig_intl",      "my_rig"),
                    ("my_city_intl",     "my_city"),
                    ("my_country_intl",  "my_country"),
                    ("my_sig_intl",      "my_sig"),
                    ("my_sig_info_intl", "my_sig_info"),
                    ("sig_intl",         "sig"),
                    ("sig_info_intl",    "sig_info"),
                ]
                existing_keys = set(existing.keys())
                for intl_col, base_col in _intl_pairs:
                    if intl_col not in existing_keys:
                        continue
                    if existing[intl_col] is not None and existing[intl_col] != "":
                        continue  # already filled
                    base_val = existing[base_col] if base_col in existing_keys else None
                    if base_val:
                        updates[intl_col] = base_val

                if updates:
                    set_clause = ", ".join(f'"{k}"=?' for k in updates)
                    conn.execute(
                        f"UPDATE contacts SET {set_clause} WHERE id=?",
                        list(updates.values()) + [existing["id"]],
                    )
                    filled = ", ".join(updates.keys())
                    log.info("QLog: merged %s @ %s — filled: %s",
                             row["callsign"], start_time, filled)
                    merged += 1
                else:
                    log.debug("QLog: vollständig %s @ %s (qlog-id=%s) — nichts zu ergänzen",
                              row["callsign"], start_time, existing["id"])
                    skipped += 1

        conn.commit()

    return inserted, merged, skipped, max_id, backup_path
