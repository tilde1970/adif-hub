"""MSHV source — listens for UDP packets on the MSHV status/QSO port.

MSHV (Multi Signals Ham VHF, by LZ2HV) uses the same binary UDP protocol
as WSJT-X (magic 0xADBCCBDA, schema v2) for QSO logging.  The decoder
from the wsjtx module is reused directly; only the source label differs.

MSHV UDP settings: Tools → Settings → Network → UDP Server
Default port: 2237 (configure a different port when running both MSHV and
WSJT-X on the same machine, e.g. MSHV → 2238).

Reference: https://sourceforge.net/projects/mshv/
"""

from __future__ import annotations

import logging
import socket
import threading

from ..core.hub import AdifHub, SourceStatus
from .base import BaseSource
from .wsjtx import _decode_qso_logged   # protocol is identical

log = logging.getLogger(__name__)

_SOURCE_ID = "MSHV"


class MshvSource(BaseSource):
    """Listens on UDP for MSHV QSO-Logged messages.

    Uses the same binary protocol as WSJT-X (magic 0xADBCCBDA).
    """

    def __init__(self, hub: AdifHub,
                 host: str = "0.0.0.0",
                 port: int = 2237) -> None:
        super().__init__(hub, "mshv")
        self.host = host
        self.port = port
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    @property
    def label(self) -> str:
        return f"MSHV UDP :{self.port}"

    def _start(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.settimeout(0.2)
        self._sock.bind((self.host, self.port))
        self._thread = threading.Thread(
            target=self._listen, name="mshv-listener", daemon=True
        )
        self._thread.start()
        log.info("MSHV listener started on %s:%d", self.host, self.port)

    def _stop(self) -> None:
        if self._sock:
            self._sock.close()
            self._sock = None
        if self._thread:
            self._thread.join(timeout=3)

    def _listen(self) -> None:
        self._set_status(
            SourceStatus.ACTIVE,
            f"Wartet auf QSOs an UDP-Port {self.port} – in MSHV als "
            "UDP-Server diesen Rechner und Port eintragen")
        while self._active:
            try:
                data, _addr = self._sock.recvfrom(4096)
                qso = _decode_qso_logged(data)
                if qso:
                    qso._source = _SOURCE_ID
                    log.info("MSHV QSO: %s", qso)
                    self.hub.post(qso)
            except socket.timeout:
                continue
            except OSError:
                if self._active:
                    self._set_error("UDP-Empfang gestört")
                break
