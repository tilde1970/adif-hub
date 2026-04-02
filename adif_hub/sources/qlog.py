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


def _parse_iso(s: str | None):
    """Parse QLog ISO-8601 timestamp → (date, time) tuple or (None, None)."""
    if not s:
        return None, None
    try:
        # e.g. "2018-10-23T18:07:16.000+00:00"
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        dt = dt.astimezone(timezone.utc)
        return dt.date(), dt.time().replace(tzinfo=None)
    except Exception:
        return None, None


def _row_to_qso(row: sqlite3.Row) -> QSO:
    d = dict(row)

    def _s(key: str) -> str:
        v = d.get(key)
        return str(v) if v is not None else ""

    def _f(key: str):
        v = d.get(key)
        try:
            return float(v) if v is not None else None
        except (ValueError, TypeError):
            return None

    qso_date, time_on = _parse_iso(d.get("start_time"))
    _, time_off       = _parse_iso(d.get("end_time"))

    return QSO(
        call=_s("callsign"),
        qso_date=qso_date,
        time_on=time_on,
        time_off=time_off,
        band=_s("band"),
        mode=_s("mode"),
        submode=_s("submode"),
        freq=_f("freq"),
        rst_sent=_s("rst_sent"),
        rst_rcvd=_s("rst_rcvd"),
        gridsquare=_s("gridsquare"),
        my_gridsquare=_s("my_gridsquare"),
        name=_s("name"),
        qth=_s("qth"),
        comment=_s("comment"),
        notes=_s("notes"),
        operator=_s("operator"),
        station_callsign=_s("station_callsign"),
        tx_pwr=_s("tx_pwr"),
        dxcc=_s("dxcc"),
        country=_s("country"),
        cont=_s("cont"),
        cqz=_s("cqz"),
        ituz=_s("ituz"),
        prop_mode=_s("prop_mode"),
        sat_name=_s("sat_name"),
        sat_mode=_s("sat_mode"),
        contest_id=_s("contest_id"),
        srx=_s("srx"),
        stx=_s("stx"),
        srx_string=_s("srx_string"),
        stx_string=_s("stx_string"),
        lotw_qsl_sent=_s("lotw_qsl_sent"),
        lotw_qsl_rcvd=_s("lotw_qsl_rcvd"),
        eqsl_qsl_sent=_s("eqsl_qsl_sent"),
        eqsl_qsl_rcvd=_s("eqsl_qsl_rcvd"),
        qsl_sent=_s("qsl_sent"),
        qsl_rcvd=_s("qsl_rcvd"),
        _source="QLog",
    )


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
