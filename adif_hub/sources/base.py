"""Abstract base class for all ADIF sources."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from ..core.hub import AdifHub, SourceStatus

log = logging.getLogger(__name__)


class BaseSource(ABC):
    """All sources must inherit from this class.

    Each source runs in its own thread (or async task) and posts
    QSOs to the hub via `self.hub.post(qso)`.
    """

    #: True for internet/cloud services (LoTW, eQSL);
    #: False for local logging software (WSJT-X, FLdigi, …)
    remote: bool = False

    def __init__(self, hub: AdifHub, source_id: str) -> None:
        self.hub = hub
        self.source_id = source_id
        self._active = False

    # ------------------------------------------------------------------
    # Lifecycle — called by the GUI or main controller
    # ------------------------------------------------------------------

    def start(self) -> None:
        if self._active:
            return
        self._active = True
        self._set_status(SourceStatus.CONNECTING)
        try:
            self._start()
        except Exception as exc:
            self._set_status(SourceStatus.ERROR, str(exc))
            log.exception("Failed to start source %s", self.source_id)

    def stop(self) -> None:
        if not self._active:
            return
        self._active = False
        try:
            self._stop()
        except Exception:
            log.exception("Error stopping source %s", self.source_id)
        self._set_status(SourceStatus.INACTIVE)

    # ------------------------------------------------------------------
    # Subclass interface
    # ------------------------------------------------------------------

    @abstractmethod
    def _start(self) -> None:
        """Start the source (spawn thread, open file handle, etc.)."""

    @abstractmethod
    def _stop(self) -> None:
        """Stop the source cleanly."""

    @property
    @abstractmethod
    def label(self) -> str:
        """Human-readable name shown in the GUI."""

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _set_status(self, status: SourceStatus, detail: str = "") -> None:
        self.hub.set_source_status(self.source_id, status, detail)

    def _set_active(self) -> None:
        self._set_status(SourceStatus.ACTIVE)

    def _set_error(self, detail: str = "") -> None:
        self._set_status(SourceStatus.ERROR, detail)
