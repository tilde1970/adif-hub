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
                 min_sources: int = 0, manual: bool = False) -> None:
        super().__init__(hub, "uaac")
        self.path = Path(path)
        self.min_sources = min_sources
        self._manual = manual
        self._lock = threading.Lock()
        self._write_timer: threading.Timer | None = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Keyed by _db_id so that merge-updates overwrite instead of duplicate.
        # QSOs without a db_id (shouldn't happen in practice) are keyed by object id.
        self._qsos: dict[int, QSO] = {}
        self._set_status(SourceStatus.CONNECTING, "Lade initialen Bestand…")
        # Seeding from the store (full table read + ADIF write) can take
        # a second or more on large logs — done off the constructor so it
        # never blocks app startup (builder.py constructs outputs on the
        # main thread before the window exists).
        threading.Thread(target=self._seed_initial, daemon=True,
                         name="uaac-seed").start()

    def _seed_initial(self) -> None:
        initial = self.hub.store.get_all(min_sources=self.min_sources)
        initial_map = {
            (q._db_id if q._db_id is not None else id(q)): q
            for q in initial
        }
        with self._lock:
            # A live QSO may have arrived via handle() while this was still
            # reading the store — it takes precedence over the older snapshot.
            self._qsos = {**initial_map, **self._qsos}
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
        with self._lock:
            self._qsos[key] = qso
            if not self._manual:
                self._schedule_write()
        self._set_active(f"{len(self._qsos)} QSOs")

    def write_now(self) -> None:
        """Write the file immediately — for use as a manual export trigger."""
        try:
            with self._lock:
                if self._write_timer is not None:
                    self._write_timer.cancel()
                    self._write_timer = None
                self._write()
            self._set_active(f"{len(self._qsos)} QSOs")
        except Exception as exc:
            log.error("UAAC write error: %s", exc)
            self._set_error(str(exc))

    def set_enabled(self, enabled: bool) -> None:
        if not enabled:
            with self._lock:
                if self._write_timer is not None:
                    self._write_timer.cancel()
                    self._write_timer = None
        super().set_enabled(enabled)

    def _schedule_write(self) -> None:
        """Debounce: cancel any pending write and schedule a fresh one.

        Called under self._lock.  Waits 1 s after the last QSO before
        writing so that rapid bursts (initial DB load, bulk imports) produce
        only a single file write instead of one per QSO.
        """
        if self._write_timer is not None:
            self._write_timer.cancel()
        t = threading.Timer(1.0, self._deferred_write)
        t.daemon = True
        t.start()
        self._write_timer = t

    def _deferred_write(self) -> None:
        """Write the file after the debounce delay (called from timer thread)."""
        try:
            with self._lock:
                self._write_timer = None
                self._write()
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
