"""Abstract base class for all ADIF outputs."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..core.qso import QSO


class BaseOutput(ABC):
    """Outputs receive a QSO object and do something with it."""

    @abstractmethod
    def handle(self, qso: QSO) -> None:
        """Called for every incoming QSO. Must not block for long."""
