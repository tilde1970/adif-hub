"""QLog source — polls a QLog SQLite database for new QSOs.

QLog stores its log in ~/.local/share/qlog/qlog.db (or XDG_DATA_HOME).
The main table is `log` with columns matching ADIF field names.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseSource

log = logging.getLogger(__name__)

_DEFAULT_DB = (
    Path.home() / ".local" / "share" / "qlog" / "qlog.db"
)

# Query selects all columns; we map known names to QSO fields
_QUERY = """
    SELECT * FROM log
    WHERE ROWID > ?
    ORDER BY ROWID ASC
"""


def _row_to_qso(row: sqlite3.Row) -> QSO:
    d = dict(row)
    from ..core.adif_parser import _parse_date, _parse_time

    def _str(key: str) -> str:
        v = d.get(key)
        return str(v) if v is not None else ""

    def _date(key: str):
        v = d.get(key, "")
        if not v:
            return None
        return _parse_date(str(v).replace("-", ""))

    def _time(key: str):
        v = d.get(key, "")
        if not v:
            return None
        return _parse_time(str(v).replace(":", ""))

    def _float(key: str):
        v = d.get(key)
        try:
            return float(v) if v else None
        except (ValueError, TypeError):
            return None

    # QLog column names follow ADIF naming (lower-case)
    return QSO(
        call=_str("call"),
        qso_date=_date("qso_date"),
        time_on=_time("time_on"),
        time_off=_time("time_off"),
        band=_str("band"),
        mode=_str("mode"),
        submode=_str("submode"),
        freq=_float("freq"),
        rst_sent=_str("rst_sent"),
        rst_rcvd=_str("rst_rcvd"),
        gridsquare=_str("gridsquare"),
        my_gridsquare=_str("my_gridsquare"),
        name=_str("name"),
        qth=_str("qth"),
        comment=_str("comment"),
        operator=_str("operator"),
        station_callsign=_str("station_callsign"),
        tx_pwr=_str("tx_pwr"),
        dxcc=_str("dxcc"),
        country=_str("country"),
        cont=_str("cont"),
        cqz=_str("cqz"),
        ituz=_str("ituz"),
        prop_mode=_str("prop_mode"),
        lotw_qsl_sent=_str("lotw_qsl_sent"),
        lotw_qsl_rcvd=_str("lotw_qsl_rcvd"),
        eqsl_qsl_sent=_str("eqsl_qsl_sent"),
        eqsl_qsl_rcvd=_str("eqsl_qsl_rcvd"),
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
        self._last_rowid: int = 0

    @property
    def label(self) -> str:
        return f"QLog SQLite {self.db_path.name}"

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
                    detect_types=sqlite3.PARSE_DECLTYPES,
                    check_same_thread=False,
                ) as conn:
                    conn.row_factory = sqlite3.Row
                    self._set_active()

                    while self._active:
                        cur = conn.execute(_QUERY, (self._last_rowid,))
                        rows = cur.fetchall()
                        for row in rows:
                            self._last_rowid = max(self._last_rowid, row["ROWID"]
                                                   if "ROWID" in row.keys()
                                                   else self._last_rowid + 1)
                            qso = _row_to_qso(row)
                            log.info("QLog QSO: %s", qso)
                            self.hub.post(qso)
                        time.sleep(self.poll_interval)

            except Exception as exc:
                log.exception("QLog poll error")
                self._set_error(str(exc))
                time.sleep(self.poll_interval * 2)
