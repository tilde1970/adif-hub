"""Output: broadcast QSOs as ADIF UDP datagrams (real-time feed).

Format: one ADIF record per UDP packet, sent to all registered listeners.
Default target: 127.0.0.1:2238 (one port above WSJT-X default).
"""

from __future__ import annotations

import logging
import socket
from dataclasses import dataclass

from ..core.adif_parser import AdifWriter
from ..core.qso import QSO
from .base import BaseOutput

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class UdpTarget:
    host: str
    port: int


class UdpFeedOutput(BaseOutput):
    """Sends each QSO as a UTF-8 ADIF record via UDP."""

    def __init__(self, targets: list[tuple[str, int]] | None = None) -> None:
        if targets is None:
            targets = [("127.0.0.1", 2238)]
        self._targets = [UdpTarget(h, p) for h, p in targets]
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def add_target(self, host: str, port: int) -> None:
        self._targets.append(UdpTarget(host, port))

    def handle(self, qso: QSO) -> None:
        payload = AdifWriter.record(qso).encode("utf-8")
        for target in self._targets:
            try:
                self._sock.sendto(payload, (target.host, target.port))
                log.debug("UDP feed → %s:%d  %s", target.host, target.port, qso)
            except OSError as exc:
                log.warning("UDP send failed to %s:%d: %s", target.host, target.port, exc)

    def close(self) -> None:
        self._sock.close()
