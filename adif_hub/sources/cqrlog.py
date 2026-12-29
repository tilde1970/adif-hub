"""CQRLOG source — polls a CQRLOG MySQL/MariaDB database for new QSOs.

CQRLOG stores QSOs in a table named `cqrlog_main` inside a per-log
database (default: `cqrlog`).
"""

from __future__ import annotations

import logging
import threading
from datetime import time as dtime
from typing import Any

from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseSource

log = logging.getLogger(__name__)

_QUERY = """
    SELECT
        callsign, qsodate, time_on, time_off,
        band, mode, freq, rst_s, rst_r,
        qth, name, qsl_sent, qsl_rcvd,
        lotw_s, lotw_r, gridsquare, my_gridsquare,
        dxcc, country, cont, cqzone, ituzone,
        power, operator, remarks, propmode,
        id
    FROM cqrlog_main
    WHERE id > %s
    ORDER BY id ASC
"""


def _text(row: dict[str, Any], column: str) -> str:
    """Column as text; NULL becomes "" (not "None")."""
    value = row.get(column)
    return "" if value is None else str(value)


def _row_to_qso(row: dict[str, Any]) -> QSO:
    qso_date = row.get("qsodate")
    if isinstance(qso_date, str):
        from ..core.adif_parser import _parse_date
        qso_date = _parse_date(qso_date.replace("-", ""))

    time_on = row.get("time_on")
    if isinstance(time_on, str) and ":" in time_on:
        parts = time_on.split(":")
        try:
            time_on = dtime(int(parts[0]), int(parts[1]),
                            int(parts[2]) if len(parts) > 2 else 0)
        except (ValueError, IndexError):
            time_on = None

    time_off = row.get("time_off")
    if isinstance(time_off, str) and ":" in time_off:
        parts = time_off.split(":")
        try:
            time_off = dtime(int(parts[0]), int(parts[1]),
                             int(parts[2]) if len(parts) > 2 else 0)
        except (ValueError, IndexError):
            time_off = None

    freq = row.get("freq")
    try:
        freq = float(freq) if freq else None
    except (ValueError, TypeError):
        freq = None

    return QSO(
        call=_text(row, "callsign"),
        qso_date=qso_date,
        time_on=time_on,
        time_off=time_off,
        band=_text(row, "band"),
        mode=_text(row, "mode"),
        freq=freq,
        rst_sent=_text(row, "rst_s"),
        rst_rcvd=_text(row, "rst_r"),
        qth=_text(row, "qth"),
        name=_text(row, "name"),
        qsl_sent=_text(row, "qsl_sent"),
        qsl_rcvd=_text(row, "qsl_rcvd"),
        lotw_qsl_sent=_text(row, "lotw_s"),
        lotw_qsl_rcvd=_text(row, "lotw_r"),
        gridsquare=_text(row, "gridsquare"),
        my_gridsquare=_text(row, "my_gridsquare"),
        dxcc=_text(row, "dxcc"),
        country=_text(row, "country"),
        cont=_text(row, "cont"),
        cqz=_text(row, "cqzone"),
        ituz=_text(row, "ituzone"),
        tx_pwr=_text(row, "power"),
        operator=_text(row, "operator"),
        comment=_text(row, "remarks"),
        prop_mode=_text(row, "propmode"),
        _source="CQRLOG",
    )


class CqrlogSource(BaseSource):
    """Polls a CQRLOG MySQL database for new QSO records."""

    loads_history = True

    def __init__(self, hub: AdifHub,
                 host: str = "127.0.0.1",
                 port: int = 3306,
                 user: str = "cqrlog",
                 password: str = "",
                 database: str = "cqrlog",
                 poll_interval: float = 5.0) -> None:
        super().__init__(hub, "cqrlog")
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.database = database
        self.poll_interval = poll_interval
        self._thread: threading.Thread | None = None
        self._last_id: int = 0

    @property
    def label(self) -> str:
        return f"CQRLOG MySQL {self.host}/{self.database}"

    def _start(self) -> None:
        self._thread = threading.Thread(
            target=self._poll, name="cqrlog-poller", daemon=True
        )
        self._thread.start()

    def _stop(self) -> None:
        if self._thread:
            self._thread.join(timeout=2)

    def _poll(self) -> None:
        try:
            import pymysql  # type: ignore
        except ImportError:
            self._set_error("pymysql not installed (pip install pymysql)")
            self._end_loading()
            return

        conn = None
        while self._active:
            try:
                if conn is None:
                    conn = pymysql.connect(
                        host=self.host, port=self.port,
                        user=self.user, password=self.password,
                        database=self.database,
                        connect_timeout=5,
                        # otherwise REPEATABLE READ hides new QSOs
                        autocommit=True,
                        cursorclass=pymysql.cursors.DictCursor,
                    )
                    self._set_active()
                    log.info("CQRLOG: connected to %s:%d/%s",
                             self.host, self.port, self.database)

                # On first connect: always read the history to catch up on
                # QSOs logged while the Hub was closed.
                if self._last_id == 0:
                    known = self.hub.store.history_known("CQRLOG")
                    self._set_status(SourceStatus.CONNECTING, "Lade History...")
                    self._begin_loading()
                    try:
                        with conn.cursor() as cur:
                            cur.execute(_QUERY, (0,))
                            rows = cur.fetchall()
                        count = 0
                        for row in rows:
                            if not self._active:
                                self._last_id = 0   # read all again when restarted
                                break
                            qso = _row_to_qso(row)
                            qso._live = False
                            qso._catchup = known
                            self._last_id = max(self._last_id, int(row.get("id", 0)))
                            self.hub.post(qso)
                            count += 1
                        if self._active:
                            self.hub.history_read("CQRLOG")
                        log.info("CQRLOG: %d historische QSOs gelesen", count)
                    finally:
                        self._end_loading()
                    if not self._active:
                        break       # or the query below posts the log as new QSOs
                    self._set_active()

                with conn.cursor() as cur:
                    cur.execute(_QUERY, (self._last_id,))
                    rows = cur.fetchall()

                for row in rows:
                    qso = _row_to_qso(row)
                    self._last_id = max(self._last_id, int(row.get("id", 0)))
                    log.info("CQRLOG QSO (live): %s", qso)
                    self.hub.post(qso)

            except Exception as exc:
                log.exception("CQRLOG poll error")
                self._end_loading()
                self._set_error(str(exc))
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
                    conn = None

            self._stop_event.wait(self.poll_interval)

        if conn:
            try:
                conn.close()
            except Exception:
                pass
