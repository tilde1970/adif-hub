"""Abstract base class for all ADIF outputs."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO

log = logging.getLogger(__name__)


class BaseOutput(ABC):
    """Outputs receive a QSO object and do something with it.

    Each output has a hub reference so it can report its own status
    (analogous to BaseSource).
    """

    #: True for outputs that send data over the internet (LoTW upload).
    remote: bool = False

    def __init__(self, hub: AdifHub, output_id: str) -> None:
        self.hub = hub
        self.output_id = output_id
        self._enabled: bool = True

    @property
    @abstractmethod
    def label(self) -> str:
        """Human-readable name shown in the GUI."""

    @abstractmethod
    def handle(self, qso: QSO) -> None:
        """Called for every incoming QSO. Must not block for long."""

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def set_enabled(self, enabled: bool) -> None:
        """Called by the GUI toggle.  Subclasses may override to drain queues."""
        self._enabled = enabled
        if not enabled:
            self._set_status(SourceStatus.INACTIVE, "Deaktiviert")

    def _set_status(self, status: SourceStatus, detail: str = "") -> None:
        self.hub.set_output_status(self.output_id, status, detail)

    def _set_active(self, detail: str = "") -> None:
        self._set_status(SourceStatus.ACTIVE, detail)

    def _set_error(self, detail: str = "") -> None:
        self._set_status(SourceStatus.ERROR, detail)
