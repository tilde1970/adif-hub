"""Output: UAAC-compatible ADIF export.

UAAC (Universal ADIF Application Connector) expects a standard ADIF file.
This output accumulates all QSOs in memory and writes/refreshes an ADIF
file that UAAC can poll.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseOutput

log = logging.getLogger(__name__)


class UaacOutput(BaseOutput):
    """Maintains a UAAC-compatible ADIF export file."""

    def __init__(self, hub: AdifHub, path: str | Path,
                 min_sources: int = 0) -> None:
        super().__init__(hub, "uaac")
        self.path = Path(path)
        self.min_sources = min_sources
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Keyed by _db_id so that merge-updates overwrite instead of duplicate.
        # QSOs without a db_id (shouldn't happen in practice) are keyed by object id.
        initial = hub.store.get_all(min_sources=min_sources)
        self._qsos: dict[int, QSO] = {
            (q._db_id if q._db_id is not None else id(q)): q
            for q in initial
        }
        if self._qsos:
            self._write()
        self._set_status(SourceStatus.ACTIVE,
                         str(self.path).replace(str(Path.home()), "~"))

    @property
    def label(self) -> str:
        return f"UAAC: {self.path.name}"

    def handle(self, qso: QSO) -> None:
        if self.min_sources > 1 and qso._merged < self.min_sources - 1:
            return
        key = qso._db_id if qso._db_id is not None else id(qso)
        try:
            with self._lock:
                self._qsos[key] = qso
                self._write()
            self._set_active(f"{len(self._qsos)} QSOs")
        except Exception as exc:
            log.error("UAAC write error: %s", exc)
            self._set_error(str(exc))

    def _write(self) -> None:
        """Rewrite the entire ADIF file (called under lock)."""
        count = AdifWriter.write_file(self.path, list(self._qsos.values()),
                                      program_id="ADIF Hub UAAC")
        log.debug("UAAC export: %d QSOs → %s", count, self.path)

    def export_snapshot(self, path: str | Path | None = None) -> str:
        """Return current QSOs as an ADIF string (or write to path)."""
        with self._lock:
            text = AdifWriter.write_string(list(self._qsos.values()),
                                           program_id="ADIF Hub UAAC")
        if path:
            Path(path).write_text(text, encoding="utf-8")
        return text

    @property
    def qso_count(self) -> int:
        with self._lock:
            return len(self._qsos)
