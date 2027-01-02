"""FLdigi source — watches the FLdigi ADIF log file for new QSOs.

FLdigi appends records to ~/.fldigi/logs/logbook.adif (or a configured path).
We tail the file using inotify (via watchdog) and parse new ADIF records.
"""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path

from ..core.adif_parser import (AdifParser, complete_size,
                                read_new_records)
from ..core.hub import AdifHub, SourceStatus
from .base import BaseSource

log = logging.getLogger(__name__)

# FLdigi's own logbook; on Windows folder and suffix differ
_DEFAULT = ("~/fldigi.files/logs/logbook.adi" if sys.platform == "win32"
            else "~/.fldigi/logs/logbook.adif")
_OLD_DEFAULT = "~/.fldigi/logs/fldigi.adif"    # FLdigi never wrote this
_DEFAULT_LOG = Path(_DEFAULT).expanduser()


def log_path(configured: str | None) -> Path:
    """The configured log; an untouched old default means FLdigi's own."""
    path = Path(configured or _DEFAULT).expanduser()
    if configured == _OLD_DEFAULT and not path.exists():
        return _DEFAULT_LOG
    return path


class FldigiSource(BaseSource):
    """Watches the FLdigi ADIF log file and emits newly appended QSOs."""

    loads_history = True

    def __init__(self, hub: AdifHub,
                 log_path: str | Path = _DEFAULT_LOG,
                 poll_interval: float = 1.0) -> None:
        super().__init__(hub, "fldigi")
        self.log_path = Path(log_path)
        self.poll_interval = poll_interval
        self._thread: threading.Thread | None = None
        self._last_pos: int = 0

    @property
    def label(self) -> str:
        return f"FLdigi {self.log_path.name}"

    def _start(self) -> None:
        self._last_pos = 0
        self._thread = threading.Thread(
            target=self._watch, name="fldigi-watcher", daemon=True
        )
        self._thread.start()
        log.info("FLdigi watcher started: %s", self.log_path)

    def _stop(self) -> None:
        if self._thread:
            self._thread.join(timeout=3)

    def _watch(self) -> None:
        self._load_history()
        self._set_active()
        consecutive_errors = 0
        while self._active:
            try:
                if not self.log_path.exists():
                    if consecutive_errors == 0:
                        self._set_status(SourceStatus.CONNECTING,
                                         "Wartet auf die Logdatei…")
                    consecutive_errors += 1
                    self._stop_event.wait(self.poll_interval)
                    continue

                size = self.log_path.stat().st_size

                if size < self._last_pos:
                    # File was truncated / rotated
                    log.warning("FLdigi log truncated, resetting position")
                    self._last_pos = 0

                if size > self._last_pos:
                    chunk, self._last_pos = read_new_records(self.log_path,
                                                             self._last_pos)

                    self._parse_chunk(chunk)
                    if consecutive_errors:
                        self._set_active()
                    consecutive_errors = 0

                self._stop_event.wait(self.poll_interval)

            except Exception as exc:
                consecutive_errors += 1
                log.exception("FLdigi watcher error")
                self._set_error(str(exc))
                self._stop_event.wait(self.poll_interval * 2)

    def _load_history(self) -> None:
        """Import existing records, e.g. QSOs logged while the Hub was closed."""
        if not self.log_path.exists():
            self._end_loading()
            return
        known = self.hub.store.history_known("FLdigi")
        self._set_status(SourceStatus.CONNECTING, "Lade History…")
        self._begin_loading()
        try:
            # Size taken before reading, so later appends are tailed.
            self._last_pos = complete_size(self.log_path)
            for qso in AdifParser.stream_file(self.log_path, source="FLdigi",
                                              complete_only=True):
                if not self._active:
                    break
                qso._live = False
                qso._catchup = known
                self.hub.post(qso)
            if self._active:
                self.hub.history_read("FLdigi")
        except Exception:
            log.exception("FLdigi: History-Import fehlgeschlagen")
        finally:
            self._end_loading()

    def _parse_chunk(self, chunk: str) -> None:
        """Parse ADIF records from a newly-appended chunk of text."""
        # FLdigi writes complete <EOR>-terminated records, so we can parse directly.
        for qso in AdifParser.stream_string(chunk, source="FLdigi"):
            log.info("FLdigi QSO: %s", qso)
            self.hub.post(qso)
