"""ADIF file source — imports an ADIF file once or watches it for changes.

Two modes:
  - one_shot=True  : parse the file once at startup (bulk import)
  - one_shot=False : watch the file like FLdigi source (tail new appends)
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from ..core.adif_parser import (AdifParser, complete_size,
                                read_new_records)
from ..core.hub import AdifHub, SourceStatus
from .base import BaseSource

log = logging.getLogger(__name__)


class AdifFileSource(BaseSource):
    """Reads QSOs from an ADIF file."""

    loads_history = True

    def __init__(self, hub: AdifHub,
                 file_path: str | Path,
                 one_shot: bool = True,
                 poll_interval: float = 2.0,
                 source_id: str | None = None,
                 label: str | None = None) -> None:
        sid = source_id or f"adif:{Path(file_path).name}"
        super().__init__(hub, sid)
        self.file_path = Path(file_path)
        self.one_shot = one_shot
        self.poll_interval = poll_interval
        self._label = label
        self._thread: threading.Thread | None = None
        self._last_pos: int = 0

    @property
    def label(self) -> str:
        if self._label:
            return self._label
        mode = "import" if self.one_shot else "watch"
        return f"ADIF {mode}: {self.file_path.name}"

    def _start(self) -> None:
        target = self._import if self.one_shot else self._watch
        self._thread = threading.Thread(
            target=target,
            name=f"adif-file-{self.file_path.name}",
            daemon=True,
        )
        self._thread.start()

    def _stop(self) -> None:
        if self._thread:
            self._thread.join(timeout=2)

    # ------------------------------------------------------------------

    def _import(self) -> None:
        self._set_active()
        self._begin_loading()
        source_name = self._label or self.file_path.name
        try:
            count = 0
            for qso in AdifParser.stream_file(self.file_path,
                                              source=source_name):
                if not self._active:
                    break
                qso._live = False  # bulk import — suppress tray notifications
                self.hub.post(qso)
                count += 1
            log.info("ADIF import: %d QSOs from %s", count, self.file_path)
            self._set_status(SourceStatus.INACTIVE,
                             f"Importiert: {count} QSOs")
        except Exception as exc:
            log.exception("ADIF import error")
            self._set_error(str(exc))
        finally:
            self._end_loading()

    def _watch(self) -> None:
        source_name = self._label or self.file_path.name
        # Always read the existing content: the file may be new, or QSOs may have
        # been logged while the Hub was not running.
        if self.file_path.exists():
            known = self.hub.store.history_known(source_name)
            self._set_status(SourceStatus.CONNECTING, "Lade History...")
            self._begin_loading()
            try:
                # Size taken before reading, so later appends are tailed.
                self._last_pos = complete_size(self.file_path)
                count = 0
                for qso in AdifParser.stream_file(self.file_path,
                                                  source=source_name,
                                                  complete_only=True):
                    if not self._active:
                        break
                    qso._live = False
                    qso._catchup = known
                    self.hub.post(qso)
                    count += 1
                if self._active:
                    self.hub.history_read(source_name)
                log.info("ADIF watch: %d historische QSOs aus %s gelesen",
                         count, self.file_path)
            except Exception:
                log.exception("ADIF watch: History-Import fehlgeschlagen")
            finally:
                self._end_loading()
        else:
            self._end_loading()

        self._set_active()
        missing = False
        while self._active:
            try:
                if not self.file_path.exists():
                    if not missing:
                        missing = True
                        self._set_error(f"Datei nicht gefunden: {self.file_path}")
                    self._stop_event.wait(self.poll_interval)
                    continue
                if missing:
                    missing = False
                    self._set_active()
                size = self.file_path.stat().st_size
                if size < self._last_pos:
                    self._last_pos = 0
                if size > self._last_pos:
                    chunk, self._last_pos = read_new_records(self.file_path,
                                                             self._last_pos)
                    for qso in AdifParser.stream_string(
                            chunk, source=source_name):
                        self.hub.post(qso)
            except Exception as exc:
                log.exception("ADIF watch error")
                self._set_error(str(exc))
            self._stop_event.wait(self.poll_interval)
