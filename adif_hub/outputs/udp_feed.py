"""Output: broadcast QSOs as ADIF UDP datagrams (real-time feed).

Format: one ADIF record per UDP packet, sent to all registered listeners.
Default target: 127.0.0.1:2238 (one port above WSJT-X default).
"""

from __future__ import annotations

import logging
import socket
from dataclasses import dataclass

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseOutput

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class UdpTarget:
    host: str
    port: int


class UdpFeedOutput(BaseOutput):
    """Sends each QSO as a UTF-8 ADIF record via UDP."""

    def __init__(self, hub: AdifHub,
                 targets: list[tuple[str, int]] | None = None) -> None:
        super().__init__(hub, "udp_feed")
        if targets is None:
            targets = [("127.0.0.1", 2238)]
        self._targets = [UdpTarget(h, p) for h, p in targets]
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._count = 0
        t = self._targets[0] if self._targets else None
        detail = f"{t.host}:{t.port}" if t else ""
        self._set_status(SourceStatus.ACTIVE, detail)

    @property
    def label(self) -> str:
        if self._targets:
            t = self._targets[0]
            return f"UDP: {t.host}:{t.port}"
        return "UDP Feed"

    def handle(self, qso: QSO) -> None:
        if qso._live:
            self.send(qso)

    def send(self, qso: QSO) -> bool:
        """Send *qso*, also a stored one (GUI).  True if every target got it."""
        payload = AdifWriter.record(qso).encode("utf-8")
        errors = []
        for target in self._targets:
            try:
                self._sock.sendto(payload, (target.host, target.port))
                log.debug("UDP feed → %s:%d  %s", target.host, target.port, qso)
            except OSError as exc:
                log.warning("UDP send failed to %s:%d: %s",
                            target.host, target.port, exc)
                errors.append(str(exc))
        if errors:
            self._set_error(errors[0])
        else:
            self._count += 1
            self._set_active(f"{self._count} gesendet")
        return not errors

    def close(self) -> None:
        self._sock.close()
