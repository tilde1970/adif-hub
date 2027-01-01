"""Output: ADIF log file.

Auto mode  — appends each new live QSO to the file as it arrives.
Manual mode — buffers live QSOs; write_now() writes a full snapshot of all
              QSOs in the hub store (+ any buffered live records).
write_now() always produces a complete snapshot regardless of mode.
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


class AdifFileOutput(BaseOutput):
    """ADIF log file output — append on each live QSO, or write-on-demand."""

    def __init__(self, hub: AdifHub, path: str | Path,
                 manual: bool = False) -> None:
        super().__init__(hub, "adif_file")
        self._hub = hub
        self.path = Path(path)
        self._manual = manual
        self._lock = threading.Lock()
        self._count = 0
        self._ensure_header()
        self._set_status(SourceStatus.ACTIVE,
                         str(self.path).replace(str(Path.home()), "~"))

    @property
    def label(self) -> str:
        return f"ADIF: {self.path.name}"

    def _ensure_header(self) -> None:
        """Create the file with an ADIF header if it doesn't exist yet."""
        try:
            if not self.path.exists() or self.path.stat().st_size == 0:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("w", encoding="utf-8") as fh:
                    fh.write(AdifWriter.header())
                log.info("Created ADIF output file: %s", self.path)
        except OSError as exc:
            log.error("ADIF output init error: %s", exc)
            self._set_error(str(exc))

    def handle(self, qso: QSO) -> None:
        """Append live and caught-up QSOs in auto mode."""
        if not (qso._live or qso._catchup):
            return
        if self._manual:
            # Manual mode — do nothing automatically; write_now() handles it.
            return
        record = AdifWriter.record(qso)
        try:
            with self._lock:
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(record)
                self._count += 1
            self._set_active(f"{self._count} QSO{'' if self._count == 1 else 's'}")
            log.debug("ADIF file: wrote %s", qso)
        except OSError as exc:
            log.error("ADIF file write error: %s", exc)
            self._set_error(str(exc))

    def write_now(self) -> None:
        """Write a complete snapshot of all hub QSOs to the file.

        Overwrites the file with a fresh ADIF header + all records from the
        store.  Works in both auto and manual mode and is safe to call at any
        time (e.g. from Ctrl+E or the ↓ button).
        """
        try:
            qsos = self._hub.store.get_all()
            with self._lock:
                count = AdifWriter.write_file(
                    self.path, qsos, program_id="ADIF Hub")
            self._count = count
            self._set_active(f"{count} QSOs")
            log.debug("ADIF file: snapshot %d QSOs → %s", count, self.path)
        except OSError as exc:
            log.error("ADIF file write error: %s", exc)
            self._set_error(str(exc))
