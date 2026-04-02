"""Output: UAAC-compatible ADIF export.

UAAC (Universal ADIF Application Connector) expects a standard ADIF file.
This output accumulates all QSOs in memory and writes/refreshes an ADIF
file that UAAC can poll.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Iterable

from ..core.adif_parser import AdifWriter
from ..core.qso import QSO
from .base import BaseOutput

log = logging.getLogger(__name__)


class UaacOutput(BaseOutput):
    """Maintains a UAAC-compatible ADIF export file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._qsos: list[QSO] = []
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def handle(self, qso: QSO) -> None:
        with self._lock:
            self._qsos.append(qso)
            self._write()

    def _write(self) -> None:
        """Rewrite the entire ADIF file (called under lock)."""
        count = AdifWriter.write_file(self.path, self._qsos,
                                      program_id="ADIF Hub UAAC")
        log.debug("UAAC export: %d QSOs → %s", count, self.path)

    def export_snapshot(self, path: str | Path | None = None) -> str:
        """Return current QSOs as an ADIF string (or write to path)."""
        with self._lock:
            text = AdifWriter.write_string(self._qsos, program_id="ADIF Hub UAAC")
        if path:
            Path(path).write_text(text, encoding="utf-8")
        return text

    @property
    def qso_count(self) -> int:
        with self._lock:
            return len(self._qsos)
