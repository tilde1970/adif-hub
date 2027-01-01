"""Abstract base class for all ADIF sources."""

from __future__ import annotations

import errno
import logging
import threading
import time
from abc import ABC, abstractmethod

from ..core.hub import AdifHub, SourceStatus, _normalize_mode
from ..core.qso import QSO

log = logging.getLogger(__name__)

# Online logs often hold the time the other station logged, which can be well
# off ours; LoTW itself allows 30 minutes.
CONFIRM_WINDOW_S = 30 * 60


class BaseSource(ABC):
    """All sources must inherit from this class.

    Each source runs in its own thread (or async task) and posts
    QSOs to the hub via `self.hub.post(qso)`.
    """

    #: True for internet/cloud services (LoTW, eQSL);
    #: False for local logging software (WSJT-X, FLdigi, …)
    remote: bool = False

    #: True for sources that bulk-import a local log on start.  They take part
    #: in the loading barrier from start() on and must call _end_loading() on
    #: every path, also when there is nothing to read.
    loads_history: bool = False

    def _align_to_known(self, qso: QSO) -> None:
        """Give an online record the time of the stored QSO it belongs to,
        so that the store merges both instead of adding a second entry."""
        _normalize_mode(qso)
        known = self.hub.store.find_existing(qso, window_s=CONFIRM_WINDOW_S)
        if known is not None:
            qso.qso_date, qso.time_on = known.qso_date, known.time_on

    def __init__(self, hub: AdifHub, source_id: str) -> None:
        self.hub = hub
        self.source_id = source_id
        self._active = False
        #: Set by stop() so that polling loops using _stop_event.wait()
        #: wake up immediately instead of sleeping until the next poll cycle.
        self._stop_event = threading.Event()
        #: Set by fetch_now() so that _interruptible_wait() wakes up early
        #: and the next poll fires immediately, bypassing throttling.
        self._force_event = threading.Event()

    # ------------------------------------------------------------------
    # Lifecycle — called by the GUI or main controller
    # ------------------------------------------------------------------

    def start(self) -> None:
        if self._active:
            return
        self._stop_event.clear()
        self._active = True
        self._set_status(SourceStatus.CONNECTING)
        if self.loads_history:
            # Synchronously, so the barrier cannot be released before the
            # source thread got going.
            self.hub.begin_loading(self.source_id)
        try:
            self._start()
        except Exception as exc:
            if self.loads_history:
                self._end_loading()
            detail = str(exc)
            if isinstance(exc, OSError) and exc.errno == errno.EADDRINUSE:
                detail = ("Port ist belegt. Läuft ein anderes Programm darauf "
                          "(z. B. GridTracker oder JTAlert)?")
            self._set_status(SourceStatus.ERROR, detail)
            log.exception("Failed to start source %s", self.source_id)

    def stop(self) -> None:
        if not self._active:
            return
        self._active = False
        self._stop_event.set()
        try:
            self._stop()
        except Exception:
            log.exception("Error stopping source %s", self.source_id)
        if self.loads_history:
            self._end_loading()
        self._set_status(SourceStatus.INACTIVE)

    def fetch_now(self) -> None:
        """Interrupt any throttle wait and trigger an immediate poll.

        No-op if the source isn't running. Subclasses using
        ``_interruptible_wait()`` for their throttle/poll sleep pick this
        up automatically — no per-source wiring needed.
        """
        if self._active:
            self._force_event.set()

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

    def _begin_loading(self) -> None:
        """Reserve a loading slot and wait for lower-priority tiers.

        Registers this source with the hub's loading barrier first (so that
        tier 3 / on_loading_complete cannot fire prematurely), then blocks
        until every source whose tier is lower than ours has called
        end_loading().  Tier 1 sources return immediately without waiting.
        """
        from ..core.merge_rules import _source_tier
        self.hub.begin_loading(self.source_id)   # reserve slot before waiting
        my_tier = _source_tier(self.source_id)
        for tier in range(1, my_tier):
            ready = threading.Event()
            self.hub.on_tier_complete(tier, ready.set)
            if not ready.is_set():
                log.debug("%s (tier %d): waiting for tier %d to finish loading",
                          self.source_id, my_tier, tier)
            while not ready.wait(timeout=1.0):
                if not self._active:
                    return   # source was stopped; _end_loading() called by finally

    def _interruptible_wait(self, seconds: float) -> bool:
        """Wait up to *seconds*, waking early on stop() or fetch_now().

        Returns True if the source should stop (stop() was called),
        False otherwise — including when woken early by fetch_now(),
        in which case the caller should proceed as if the wait timed out.
        """
        deadline = time.monotonic() + seconds
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            if self._stop_event.wait(min(remaining, 0.5)):
                return True
            if self._force_event.is_set():
                self._force_event.clear()
                return False

    def _end_loading(self) -> None:
        """Signal the hub that this source has finished its initial bulk import."""
        self.hub.end_loading(self.source_id)

    def _wait_loading_complete(self) -> bool:
        """Block until all local sources have finished their initial load.

        Returns True when ready to proceed, False when the source should
        abort (stop() was called, or the store is still empty after all
        local sources finished — in that case there is nothing to enrich).
        """
        ready = threading.Event()
        self.hub.on_loading_complete(ready.set)
        # Poll so that stop() / _stop_event can interrupt the wait.
        while not ready.wait(timeout=1.0):
            if not self._active:
                return False
        if not self._active:
            return False
        if self.hub.store.count() == 0:
            log.info(
                "%s: store is empty after local load — skipping online fetch",
                self.source_id,
            )
            self._set_status(SourceStatus.INACTIVE, "Keine lokalen QSOs – übersprungen")
            return False
        return True
