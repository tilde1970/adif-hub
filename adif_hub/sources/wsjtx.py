"""WSJT-X source — listens for UDP packets on the WSJT-X status/QSO port.

WSJT-X broadcasts status packets on UDP port 2237 (default).
We decode the "QSO Logged" message type (id=5) per the WSJT-X UDP
protocol specification (schema version 2).

Reference: https://sourceforge.net/p/wsjt/wsjtx/ci/master/tree/NetworkMessage.hpp
"""

from __future__ import annotations

import logging
import socket
import struct
import threading
from datetime import date, time

from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseSource

log = logging.getLogger(__name__)

# WSJT-X magic number (big-endian uint32)
_MAGIC = 0xADBCCBDA
_SCHEMA_VERSION = 2

# Message type IDs
_MSG_HEARTBEAT = 0
_MSG_STATUS = 1
_MSG_DECODE = 2
_MSG_CLEAR = 3
_MSG_REPLY = 4
_MSG_QSO_LOGGED = 5
_MSG_CLOSE = 6


def _read_uint8(data: bytes, pos: int) -> tuple[int, int]:
    return data[pos], pos + 1


def _read_uint32(data: bytes, pos: int) -> tuple[int, int]:
    return struct.unpack_from(">I", data, pos)[0], pos + 4


def _read_utf8(data: bytes, pos: int) -> tuple[str, int]:
    """Read a Qt-style UTF-8 string: uint32 length + bytes.
    Length of 0xFFFFFFFF means null/empty string."""
    length, pos = _read_uint32(data, pos)
    if length == 0xFFFFFFFF:
        return "", pos
    value = data[pos: pos + length].decode("utf-8", errors="replace")
    return value, pos + length


def _read_qdatetime(data: bytes, pos: int) -> tuple[tuple[date | None, time | None], int]:
    """Read Qt QDateTime → (date, time).

    Wire format: Julian day (uint64) + ms-since-midnight (uint32) + tz-spec (uint8).
    """
    julian_day = struct.unpack_from(">Q", data, pos)[0]
    pos += 8
    ms = struct.unpack_from(">I", data, pos)[0]
    pos += 4
    pos += 1
    try:
        # Julian day → Gregorian calendar (algorithm from Wikipedia)
        l = julian_day + 68569
        n = (4 * l) // 146097
        l = l - (146097 * n + 3) // 4
        i = (4000 * (l + 1)) // 1461001
        l = l - (1461 * i) // 4 + 31
        j = (80 * l) // 2447
        day = l - (2447 * j) // 80
        l = j // 11
        month = j + 2 - 12 * l
        year = 100 * (n - 49) + i + l
        d = date(year, month, day)
        # ms since midnight → time
        total_s = ms // 1000
        t = time(total_s // 3600, (total_s % 3600) // 60, total_s % 60)
        return (d, t), pos
    except Exception:
        return (None, None), pos


def _decode_qso_logged(data: bytes) -> QSO | None:
    """Decode a WSJT-X 'QSO Logged' UDP packet into a QSO object."""
    try:
        pos = 0
        magic, pos = _read_uint32(data, pos)
        if magic != _MAGIC:
            return None
        _schema, pos = _read_uint32(data, pos)
        msg_type, pos = _read_uint32(data, pos)
        if msg_type != _MSG_QSO_LOGGED:
            return None
        _id, pos = _read_utf8(data, pos)           # client id

        # Required fields (NetworkMessage.hpp QSO Logged schema 2)
        (date_off, time_off), pos = _read_qdatetime(data, pos)  # DateTimeOff
        dx_call,   pos = _read_utf8(data, pos)
        dx_grid,   pos = _read_utf8(data, pos)
        freq_hz        = struct.unpack_from(">Q", data, pos)[0]; pos += 8
        mode,      pos = _read_utf8(data, pos)
        rst_sent,  pos = _read_utf8(data, pos)
        rst_rcvd,  pos = _read_utf8(data, pos)
        tx_pwr,    pos = _read_utf8(data, pos)
        comments,  pos = _read_utf8(data, pos)
        name,      pos = _read_utf8(data, pos)

        qso = QSO(
            call=dx_call,
            gridsquare=dx_grid,
            freq=freq_hz / 1_000_000.0,
            mode=mode,
            rst_sent=rst_sent,
            rst_rcvd=rst_rcvd,
            tx_pwr=tx_pwr,
            comment=comments,
            name=name,
            qso_date=date_off,   # overwritten below if DateTimeOn present
            time_off=time_off,
            _source="WSJT-X",
        )

        # Optional fields — exact order from NetworkMessage.hpp:
        #   DateTimeOn, OperatorCall, MyCall, MyGrid, ExchangeSent,
        #   ExchangeRcvd, ADIFPropMode
        if pos < len(data):
            (date_on, time_on), pos = _read_qdatetime(data, pos)  # DateTimeOn
            if date_on:
                qso.qso_date = date_on   # prefer start time for dedup
                qso.time_on  = time_on
        if pos < len(data):
            _operator, pos = _read_utf8(data, pos)               # OperatorCall
        if pos < len(data):
            my_call, pos = _read_utf8(data, pos)
            qso.station_callsign = my_call
        if pos < len(data):
            my_grid, pos = _read_utf8(data, pos)
            qso.my_gridsquare = my_grid
        if pos < len(data):
            exchange_sent, pos = _read_utf8(data, pos)
            qso.stx_string = exchange_sent
        if pos < len(data):
            exchange_rcvd, pos = _read_utf8(data, pos)
            qso.srx_string = exchange_rcvd
        if pos < len(data):
            prop_mode, pos = _read_utf8(data, pos)
            qso.prop_mode = prop_mode

        # Derive band from frequency
        if qso.freq:
            qso.band = _freq_to_band(qso.freq)

        return qso
    except Exception:
        log.exception("Failed to decode WSJT-X QSO Logged packet")
        return None


def _freq_to_band(freq_mhz: float) -> str:
    """Return ADIF band string from frequency in MHz."""
    bands = [
        (0.1357, 0.1378, "2190m"), (0.472, 0.479, "630m"),
        (0.501, 0.504, "560m"), (1.8, 2.0, "160m"), (3.5, 4.0, "80m"),
        (5.0, 5.5, "60m"), (7.0, 7.3, "40m"), (10.1, 10.15, "30m"),
        (14.0, 14.35, "20m"), (18.068, 18.168, "17m"), (21.0, 21.45, "15m"),
        (24.89, 24.99, "12m"), (28.0, 29.7, "10m"), (40.0, 45.0, "8m"),
        (50.0, 54.0, "6m"), (54.000001, 69.9, "5m"), (70.0, 71.0, "4m"),
        (144.0, 148.0, "2m"), (222.0, 225.0, "1.25m"), (420.0, 450.0, "70cm"),
        (902.0, 928.0, "33cm"), (1240.0, 1300.0, "23cm"),
        (2300.0, 2450.0, "13cm"), (3300.0, 3500.0, "9cm"),
        (5650.0, 5925.0, "6cm"), (10000.0, 10500.0, "3cm"),
        (24000.0, 24250.0, "1.25cm"), (47000.0, 47200.0, "6mm"),
        (75500.0, 81000.0, "4mm"), (119980.0, 123000.0, "2.5mm"),
        (134000.0, 149000.0, "2mm"), (241000.0, 250000.0, "1mm"),
    ]
    for lo, hi, band in bands:
        if lo <= freq_mhz <= hi:
            return band
    return ""


class WsjtxSource(BaseSource):
    """Listens on UDP for WSJT-X QSO-Logged messages."""

    def __init__(self, hub: AdifHub,
                 host: str = "0.0.0.0",
                 port: int = 2237) -> None:
        super().__init__(hub, "wsjtx")
        self.host = host
        self.port = port
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    @property
    def label(self) -> str:
        return f"WSJT-X UDP :{self.port}"

    def _start(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.settimeout(0.2)
        self._sock.bind((self.host, self.port))
        self._thread = threading.Thread(
            target=self._listen, name="wsjtx-listener", daemon=True
        )
        self._thread.start()
        log.info("WSJT-X listener started on %s:%d", self.host, self.port)

    def _stop(self) -> None:
        if self._sock:
            self._sock.close()
            self._sock = None
        if self._thread:
            self._thread.join(timeout=3)

    def _listen(self) -> None:
        self._set_status(
            SourceStatus.ACTIVE,
            f"Wartet auf QSOs an UDP-Port {self.port} – in WSJT-X als "
            "UDP-Server diesen Rechner und Port eintragen")
        while self._active:
            try:
                data, addr = self._sock.recvfrom(4096)
                qso = _decode_qso_logged(data)
                if qso:
                    log.info("WSJT-X QSO: %s", qso)
                    self.hub.post(qso)
            except socket.timeout:
                continue
            except OSError:
                if self._active:
                    self._set_error("UDP-Empfang gestört")
                break
