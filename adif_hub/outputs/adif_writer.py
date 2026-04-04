"""Output: append QSOs to a rolling ADIF log file."""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseOutput

log = logging.getLogger(__name__)


class AdifFileOutput(BaseOutput):
    """Appends each incoming QSO as an ADIF record to a file."""

    def __init__(self, hub: AdifHub, path: str | Path) -> None:
        super().__init__(hub, "adif_file")
        self.path = Path(path)
        self._lock = threading.Lock()
        self._count = 0
        self._ensure_header()

    @property
    def label(self) -> str:
        return f"ADIF: {self.path.name}"

    def _ensure_header(self) -> None:
        try:
            if not self.path.exists() or self.path.stat().st_size == 0:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("w", encoding="utf-8") as fh:
                    fh.write(AdifWriter.header())
                log.info("Created ADIF output file: %s", self.path)
            self._set_status(SourceStatus.ACTIVE,
                             str(self.path).replace(str(Path.home()), "~"))
        except OSError as exc:
            log.error("ADIF output init error: %s", exc)
            self._set_error(str(exc))

    def handle(self, qso: QSO) -> None:
        if not qso._live:
            return
        record = AdifWriter.record(qso)
        try:
            with self._lock:
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(record)
                self._count += 1
            self._set_active(f"{self._count} QSOs")
            log.debug("ADIF file: wrote %s", qso)
        except OSError as exc:
            log.error("ADIF file write error: %s", exc)
            self._set_error(str(exc))
