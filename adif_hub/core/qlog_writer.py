"""Write QSOs directly into a QLog SQLite contacts table.

QLog schema documented in res/sql/migration_001.sql + subsequent migrations
at https://github.com/foldynl/QLog
"""

from __future__ import annotations

import logging
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from .qso import QSO

log = logging.getLogger(__name__)

_DEFAULT_DB = Path.home() / ".local" / "share" / "hamradio" / "QLog" / "qlog.db"

# QSL status values accepted by QLog CHECK constraints
_QSL_RCVD = frozenset({"N", "Y", "R", "I"})
_QSL_SENT = frozenset({"N", "Y", "R", "Q", "I"})


def _qsl_rcvd(val: str) -> str:
    return val if val.upper() in _QSL_RCVD else "N"


def _qsl_sent(val: str) -> str:
    return val if val.upper() in _QSL_SENT else "N"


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

    # Nullable columns — only set when we have a value
    optional: dict = {
        "start_time":       _ts(qso.qso_date, qso.time_on),
        "end_time":         _ts(qso.qso_date_off or qso.qso_date, qso.time_off),
        "band":             qso.band or None,
        "mode":             qso.mode or None,
        "submode":          qso.submode or None,
        "freq":             _float_or_none(qso.freq),
        "freq_rx":          _float_or_none(qso.freq_rx),
        "band_rx":          qso.band_rx or None,
        "rst_sent":         qso.rst_sent or None,
        "rst_rcvd":         qso.rst_rcvd or None,
        "name":             qso.name or None,
        "qth":              qso.qth or None,
        "gridsquare":       qso.gridsquare or None,
        "gridsquare_ext":   qso.gridsquare_ext or None,
        "lat":              qso.lat or None,
        "lon":              qso.lon or None,
        "dxcc":             _int_or_none(qso.dxcc),
        "country":          qso.country or None,
        "cont":             qso.cont or None,
        "cqz":              _int_or_none(qso.cqz),
        "ituz":             _int_or_none(qso.ituz),
        "pfx":              qso.pfx or None,
        "state":            qso.state or None,
        "cnty":             qso.cnty or None,
        "iota":             qso.iota or None,
        "tx_pwr":           _float_or_none(qso.tx_pwr),
        "qsl_rdate":        qso.qsl_rdate or None,
        "qsl_sdate":        qso.qsl_sdate or None,
        "lotw_qslrdate":    qso.lotw_qslrdate or None,
        "lotw_qslsdate":    qso.lotw_qslsdate or None,
        "eqsl_qslrdate":    qso.eqsl_qslrdate or None,
        "eqsl_qslsdate":    qso.eqsl_qslsdate or None,
        "comment":          qso.comment or None,
        "notes":            qso.notes or None,
        "station_callsign": qso.station_callsign or None,
        "operator":         qso.operator or None,
        "owner_callsign":   qso.owner_callsign or None,
        "rig":              qso.rig or None,
        "my_gridsquare":    qso.my_gridsquare or None,
        "my_gridsquare_ext":qso.my_gridsquare_ext or None,
        "my_city":          qso.my_city or None,
        "my_cnty":          qso.my_cnty or None,
        "my_country":       qso.my_country or None,
        "my_cq_zone":       _int_or_none(qso.my_cq_zone),
        "my_itu_zone":      _int_or_none(qso.my_itu_zone),
        "my_dxcc":          _int_or_none(qso.my_dxcc),
        "my_iota":          qso.my_iota or None,
        "my_lat":           qso.my_lat or None,
        "my_lon":           qso.my_lon or None,
        "my_name":          qso.my_name or None,
        "my_rig":           qso.my_rig or None,
        "my_sig":           qso.my_sig or None,
        "my_sig_info":      qso.my_sig_info or None,
        "my_sota_ref":      qso.my_sota_ref or None,
        "my_state":         qso.my_state or None,
        "my_arrl_sect":     qso.my_arrl_sect or None,
        "my_wwff_ref":      qso.my_wwff_ref or None,
        "my_pota_ref":      qso.my_pota_ref or None,
        "sota_ref":         qso.sota_ref or None,
        "wwff_ref":         qso.wwff_ref or None,
        "pota_ref":         qso.pota_ref or None,
        "sig":              qso.sig or None,
        "sig_info":         qso.sig_info or None,
        "prop_mode":        qso.prop_mode or None,
        "sat_name":         qso.sat_name or None,
        "sat_mode":         qso.sat_mode or None,
        "contest_id":       qso.contest_id or None,
        "srx":              _int_or_none(qso.srx),
        "stx":              _int_or_none(qso.stx),
        "srx_string":       qso.srx_string or None,
        "stx_string":       qso.stx_string or None,
        "class":            qso.class_ or None,
        "check":            qso.check or None,
        "precedence":       qso.precedence or None,
        "email":            qso.email or None,
        "web":              qso.web or None,
        "k_index":          _int_or_none(qso.k_index),
        "sfi":              _int_or_none(qso.sfi),
        "usaca_counties":   qso.usaca_counties or None,
        "vucc_grids":       qso.vucc_grids or None,
        "eq_call":          qso.eq_call or None,
        "contacted_op":     qso.contacted_op or None,
        "qsl_via":          qso.qsl_via or None,
    }
    row.update({k: v for k, v in optional.items() if v is not None})
    return row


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
    shutil.copy2(db_path, backup)
    log.info("QLog-Backup erstellt: %s", backup)
    return backup


def write_qsos_to_qlog(qsos: list[QSO],
                       db_path: Path | str | None = None,
                       backup: bool = False,
                       ) -> tuple[int, int, int, Path | None]:
    """Insert QSOs into a QLog SQLite database.

    Skips QSOs that already exist (same callsign + start_time).

    Args:
        qsos:    QSO objects to write.
        db_path: Path to the QLog SQLite file; defaults to the standard location.
        backup:  When True, a timestamped backup is created before any write.

    Returns:
        (inserted_count, merged_count, skipped_count, max_id, backup_path)

        inserted  — new rows added
        merged    — existing rows where at least one empty field was filled in
        skipped   — existing rows where nothing was missing (no change needed)
        max_id    — highest new contacts.id, or 0 if nothing was inserted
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

        for qso in qsos:
            log.debug("QLog write QSO attrs — call=%r name=%r country=%r qth=%r "
                      "extra_keys=%s",
                      qso.call, qso.name, qso.country, qso.qth,
                      list(qso.extra.keys()) if qso.extra else [])
            row = qso_to_contacts_row(qso)
            start_time = row.get("start_time")

            # Check whether this contact already exists in QLog
            existing = None
            if start_time:
                existing = conn.execute(
                    "SELECT * FROM contacts WHERE callsign = ? AND start_time = ?",
                    (row["callsign"], start_time),
                ).fetchone()

            if existing is None:
                # New contact — insert
                log.debug("QLog INSERT %s @ %s — fields: %s",
                          row["callsign"], start_time,
                          {k: v for k, v in row.items() if v is not None})
                cols = ", ".join(f'"{k}"' for k in row)
                placeholders = ", ".join("?" for _ in row)
                cur = conn.execute(
                    f"INSERT INTO contacts ({cols}) VALUES ({placeholders})",
                    list(row.values()),
                )
                new_id = cur.lastrowid or 0
                max_id = max(max_id, new_id)
                # Read back the stored row to detect trigger overwrites
                if new_id:
                    stored = conn.execute(
                        "SELECT name, country, qth FROM contacts WHERE id=?",
                        (new_id,)
                    ).fetchone()
                    if stored:
                        log.debug("QLog stored (id=%d): name=%r  country=%r  qth=%r",
                                  new_id, stored["name"], stored["country"], stored["qth"])
                log.info("QLog: inserted %s @ %s (id=%d)",
                         row["callsign"], start_time, new_id)
                inserted += 1
            else:
                # Contact exists — fill only NULL / empty fields (merge)
                updates: dict[str, object] = {}
                for col, val in row.items():
                    if val is None:
                        continue
                    existing_val = existing[col] if col in existing.keys() else None
                    if existing_val is None or existing_val == "":
                        updates[col] = val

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
                    log.debug("QLog: no new data for %s @ %s — skipped",
                              row["callsign"], start_time)
                    skipped += 1

        conn.commit()

    return inserted, merged, skipped, max_id, backup_path
