"""CQRLOG source — polls a CQRLOG MySQL/MariaDB database for new QSOs.

CQRLOG stores QSOs in a table named `cqrlog_main`, one database per log
(`cqrlog001`, `cqrlog002`, …).  With "save data to local machine" it runs its
own MariaDB on 127.0.0.1:64000 while it is open.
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

# All columns: an older log lacks some of them.
_QUERY = ("SELECT * FROM cqrlog_main WHERE id_cqrlog_main > %s "
          "ORDER BY id_cqrlog_main ASC")

# QSO field → column, taken over as text
_COLUMNS = {
    "call": "callsign", "band": "band", "mode": "mode",
    "rst_sent": "rst_s", "rst_rcvd": "rst_r", "qth": "qth", "name": "name",
    "gridsquare": "loc", "my_gridsquare": "my_loc", "cont": "cont",
    "iota": "iota", "state": "state", "tx_pwr": "pwr",
    "operator": "operator", "comment": "remarks", "prop_mode": "prop_mode",
    "sat_name": "satellite", "stx": "stx", "srx": "srx",
    "stx_string": "stx_string", "srx_string": "srx_string",
    "darc_dok": "dok", "qsl_via": "qsl_via",
    "lotw_qsl_sent": "lotw_qsls", "eqsl_qsl_sent": "eqsl_qsl_sent",
}
_NUMBERS = {"dxcc": "adif", "cqz": "waz", "ituz": "itu"}    # 0: unknown


def _text(row: dict[str, Any], column: str) -> str:
    """Column as text; NULL becomes "" (not "None")."""
    value = row.get(column)
    return "" if value is None else str(value).strip()


def _time(value: Any) -> dtime | None:
    """CQRLOG keeps times as "HH:MM"."""
    try:
        hour, minute, *_ = str(value).split(":")
        return dtime(int(hour), int(minute))
    except ValueError:
        return None


def _mhz(value: Any) -> float | None:
    try:
        return float(value) or None
    except (ValueError, TypeError):
        return None


def _qsl_sent(code: str) -> str:
    """As CQRLOG's own ADIF export reads its QSL codes."""
    if not code:
        return ""
    return "R" if "S" in code else "I" if code.startswith("N") else "Y"


def _row_to_qso(row: dict[str, Any]) -> QSO:
    qso_date = row.get("qsodate")
    if isinstance(qso_date, str):
        from ..core.adif_parser import _parse_date
        qso_date = _parse_date(qso_date.replace("-", ""))
    fields = {name: _text(row, column) for name, column in _COLUMNS.items()}
    for name, column in _NUMBERS.items():
        value = _text(row, column)
        fields[name] = "" if value == "0" else value
    return QSO(
        **fields,
        qso_date=qso_date,
        time_on=_time(row.get("time_on")),
        time_off=_time(row.get("time_off")),
        freq=_mhz(row.get("freq")),
        freq_rx=_mhz(row.get("rxfreq")),
        qsl_sent=_qsl_sent(_text(row, "qsl_s")),
        qsl_rcvd="Y" if _text(row, "qsl_r") else "",
        lotw_qsl_rcvd="Y" if _text(row, "lotw_qslr") == "L" else "",
        eqsl_qsl_rcvd="Y" if _text(row, "eqsl_qsl_rcvd") == "E" else "",
        _source="CQRLOG",
    )


class CqrlogSource(BaseSource):
    """Polls a CQRLOG MySQL database for new QSO records."""

    loads_history = True

    def __init__(self, hub: AdifHub,
                 host: str = "127.0.0.1",
                 port: int = 64000,
                 user: str = "cqrlog",
                 password: str = "cqrlog",
                 database: str = "cqrlog001",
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
            self._set_error("pymysql fehlt (pip install pymysql)")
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
                            self._last_id = max(self._last_id, int(row.get("id_cqrlog_main", 0)))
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
                else:               # restarted: nothing left to load
                    self._end_loading()

                with conn.cursor() as cur:
                    cur.execute(_QUERY, (self._last_id,))
                    rows = cur.fetchall()

                for row in rows:
                    qso = _row_to_qso(row)
                    self._last_id = max(self._last_id, int(row.get("id_cqrlog_main", 0)))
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
