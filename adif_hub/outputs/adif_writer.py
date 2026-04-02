"""Output: append QSOs to a rolling ADIF log file."""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from ..core.adif_parser import AdifWriter
from ..core.qso import QSO
from .base import BaseOutput

log = logging.getLogger(__name__)


class AdifFileOutput(BaseOutput):
    """Appends each incoming QSO as an ADIF record to a file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._ensure_header()

    def _ensure_header(self) -> None:
        if not self.path.exists() or self.path.stat().st_size == 0:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("w", encoding="utf-8") as fh:
                fh.write(AdifWriter.header())
            log.info("Created ADIF output file: %s", self.path)

    def handle(self, qso: QSO) -> None:
        record = AdifWriter.record(qso)
        with self._lock:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(record)
        log.debug("ADIF file: wrote %s", qso)
