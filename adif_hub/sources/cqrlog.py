"""CQRLOG source — polls a CQRLOG MySQL/MariaDB database for new QSOs.

CQRLOG stores QSOs in a table named `cqrlog_main` inside a per-log
database (default: `cqrlog`).
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date, time as dtime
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
        call=str(row.get("callsign", "")),
        qso_date=qso_date,
        time_on=time_on,
        time_off=time_off,
        band=str(row.get("band", "")),
        mode=str(row.get("mode", "")),
        freq=freq,
        rst_sent=str(row.get("rst_s", "")),
        rst_rcvd=str(row.get("rst_r", "")),
        qth=str(row.get("qth", "")),
        name=str(row.get("name", "")),
        qsl_sent=str(row.get("qsl_sent", "")),
        qsl_rcvd=str(row.get("qsl_rcvd", "")),
        lotw_qsl_sent=str(row.get("lotw_s", "")),
        lotw_qsl_rcvd=str(row.get("lotw_r", "")),
        gridsquare=str(row.get("gridsquare", "")),
        my_gridsquare=str(row.get("my_gridsquare", "")),
        dxcc=str(row.get("dxcc", "")),
        country=str(row.get("country", "")),
        cont=str(row.get("cont", "")),
        cqz=str(row.get("cqzone", "")),
        ituz=str(row.get("ituzone", "")),
        tx_pwr=str(row.get("power", "")),
        operator=str(row.get("operator", "")),
        comment=str(row.get("remarks", "")),
        prop_mode=str(row.get("propmode", "")),
        _source="CQRLOG",
    )


class CqrlogSource(BaseSource):
    """Polls a CQRLOG MySQL database for new QSO records."""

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
                        cursorclass=pymysql.cursors.DictCursor,
                    )
                    self._set_active()
                    log.info("CQRLOG: connected to %s:%d/%s",
                             self.host, self.port, self.database)

                # On first connect: load full history only on first-ever run
                if self._last_id == 0:
                    if self.hub.store.has_source("CQRLOG"):
                        with conn.cursor() as cur:
                            cur.execute("SELECT COALESCE(MAX(id),0) AS m FROM cqrlog_main")
                            self._last_id = cur.fetchone()["m"]
                        log.info("CQRLOG: Store bereits befüllt, überspringe History")
                    else:
                        self._set_status(SourceStatus.CONNECTING, "Lade History...")
                        self._begin_loading()
                        try:
                            with conn.cursor() as cur:
                                cur.execute(_QUERY, (0,))
                                rows = cur.fetchall()
                            count = 0
                            for row in rows:
                                qso = _row_to_qso(row)
                                qso._live = False
                                self._last_id = max(self._last_id, int(row.get("id", 0)))
                                self.hub.post(qso)
                                count += 1
                            log.info("CQRLOG: %d historische QSOs geladen", count)
                        finally:
                            self._end_loading()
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
                self._set_error(str(exc))
                if conn:
                    try:
                        conn.close()
                    except Exception:
                        pass
                    conn = None

            time.sleep(self.poll_interval)

        if conn:
            try:
                conn.close()
            except Exception:
                pass
