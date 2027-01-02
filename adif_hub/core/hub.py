"""Central ADIF Hub — receives QSOs from sources, dispatches to outputs.

Thread-safe: sources post QSOs via `post()` from any thread; the hub
processes them in a dedicated worker thread and calls registered outputs
on that same worker thread.
"""

from __future__ import annotations

import copy
import functools
import logging
import queue
import sqlite3
import threading
from enum import Enum, auto
from pathlib import Path
from typing import Callable

from . import mojibake
from .adif_modes import to_hub
from .adif_parser import AdifWriter
from .qso import QSO, upload_key
from .merge_rules import _GENERIC_MODES, _MODE_ALIASES

log = logging.getLogger(__name__)

# sqlite errors that pass: worth waiting for
_TEMPORARY_ERRORS = ("locked", "busy", "disk is full", "disk I/O")
_RETRY_FIRST_S = 1.0

def _normalize_mode(qso: QSO) -> None:
    """Normalise the MODE field before dedup.

    1. Promote MODE=DATA/MFSK + SUBMODE=FT8 → MODE=FT8 (LoTW style).
    2. Map known non-standard / program-specific synonyms to the canonical
       ADIF mode name so that records from different sources merge correctly.
    """
    if qso.mode.upper() in _GENERIC_MODES and qso.submode:
        qso.mode = qso.submode
        qso.submode = ""

    # One spelling per mode: DYNAMIC + VARA HF → VARA HF, USB → SSB + USB,
    # PSK31 → PSK + PSK31.
    qso.mode, qso.submode = to_hub(qso.mode, qso.submode)
    qso.band = qso.band.lower()      # services send "80M"
    # LoTW only confirms what was uploaded to it.
    if qso.lotw_qsl_rcvd.upper() in ("Y", "V"):
        qso.lotw_qsl_sent = "Y"

    canonical = _MODE_ALIASES.get(qso.mode.upper())
    if canonical:
        qso.mode = canonical

def _repair_encoding(qso: QSO) -> None:
    """Fix mis-decoded umlauts etc. in all text fields, before dedup/merge."""
    for name, value in vars(qso).items():
        if not name.startswith("_") and isinstance(value, str) and not value.isascii():
            setattr(qso, name, mojibake.repair(value))
    for key, value in qso.extra.items():
        if isinstance(value, str):
            qso.extra[key] = mojibake.repair(value)


_DEFAULT_DB = Path.home() / ".local" / "share" / "adif_hub" / "qsos.db"


class SourceStatus(Enum):
    INACTIVE = auto()    # not started / disabled
    CONNECTING = auto()  # trying to connect
    ACTIVE = auto()      # receiving data
    ERROR = auto()       # connection or parse error
    THROTTLED = auto()   # waiting out poll_hours before the next fetch


# Callback types
QsoCallback = Callable[[QSO], None]
StatusCallback = Callable[[str, SourceStatus, str], None]  # (source_id, status, detail)


class AdifHub:
    """Central broker between logging sources and outputs."""

    def __init__(self, db_path: str | Path | None = None,
                 time_window_s: int = 120) -> None:
        from .store import QsoStore
        db = Path(db_path) if db_path else _DEFAULT_DB
        self.store = QsoStore(db, time_window_s=time_window_s)
        self._queue: queue.Queue[QSO | None] = queue.Queue()
        self._outputs: list[QsoCallback] = []
        self._status_listeners: list[StatusCallback] = []
        self._received_listeners: list[Callable[[str], None]] = []
        self._output_status: dict[str, tuple[SourceStatus, str]] = {}
        self._output_status_listeners: list[StatusCallback] = []
        self._source_status: dict[str, tuple[SourceStatus, str]] = {}
        self._worker: threading.Thread | None = None
        self._running = False
        self._stopping = False
        self._wake = threading.Event()
        self._held: set[str] = set()     # upload keys, see hold()
        self._lock = threading.Lock()
        # Loading barrier — tracks sources that are still bulk-importing history.
        # Outputs can register a callback via on_loading_complete() to be notified
        # once the last source finishes its initial load.
        self._loading_sources: set[str] = set()
        self._loading_done_cbs: list[Callable[[], None]] = []
        self._loading_progress_cbs: list[Callable[[int, int], None]] = []
        self._loading_total: int = 0
        self._loading_done_count: int = 0
        # Per-tier tracking: each tier fires on_tier_complete() once all its
        # sources have called end_loading().  Tier 2 sources wait for tier 1
        # and tier 3 sources wait for all via on_loading_complete().
        self._lost = False      # a QSO could not be stored, see after_stored()
        # fills in name and QTH of new QSOs, see builder.build_outputs()
        self.completer: QsoCallback | None = None
        self._tier_loading: dict[int, set[str]] = {}
        self._tier_complete_cbs: dict[int, list[Callable[[], None]]] = {}

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
            self._stopping = False
            self._wake.clear()
            self._worker = threading.Thread(
                target=self._run, name="adif-hub-worker", daemon=True
            )
            self._worker.start()
        log.info("ADIF Hub started")

    def stop(self) -> None:
        with self._lock:
            if not self._running:
                return
            self._running = False
        self._stopping = True
        self._wake.set()       # do not sit out a retry delay
        self._queue.put(None)  # poison pill
        if self._worker:
            self._worker.join(timeout=5)
        log.info("ADIF Hub stopped")

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def add_output(self, callback: QsoCallback) -> None:
        """Register a function to be called for every new QSO."""
        self._outputs.append(callback)

    def remove_output(self, callback: QsoCallback) -> None:
        self._outputs.remove(callback)

    def add_status_listener(self, callback: StatusCallback) -> None:
        """Register a function to be called whenever a source status changes."""
        self._status_listeners.append(callback)

    def add_received_listener(self, callback: Callable[[str], None]) -> None:
        """Register a function told the sender of every live QSO, even of one
        that is already stored."""
        self._received_listeners.append(callback)

    def add_output_status_listener(self, callback: StatusCallback) -> None:
        """Register a function to be called whenever an output status changes."""
        self._output_status_listeners.append(callback)

    # ------------------------------------------------------------------
    # Public API used by sources
    # ------------------------------------------------------------------

    def post(self, qso: QSO) -> None:
        """Thread-safe: enqueue a QSO for dispatch to outputs."""
        self._queue.put(qso)

    def set_source_status(self, source_id: str, status: SourceStatus,
                          detail: str = "") -> None:
        """Called by sources to report their connection status."""
        changed = self._source_status.get(source_id) != (status, detail)
        self._source_status[source_id] = (status, detail)
        if changed:
            log.debug("Source %s → %s  %s", source_id, status.name, detail)
            for cb in self._status_listeners:
                try:
                    cb(source_id, status, detail)
                except Exception:
                    log.exception("Status listener error")

    def get_source_status(self, source_id: str) -> tuple[SourceStatus, str]:
        return self._source_status.get(source_id, (SourceStatus.INACTIVE, ""))

    def set_output_status(self, output_id: str, status: SourceStatus,
                          detail: str = "") -> None:
        changed = self._output_status.get(output_id) != (status, detail)
        self._output_status[output_id] = (status, detail)
        if changed:
            for cb in self._output_status_listeners:
                try:
                    cb(output_id, status, detail)
                except Exception:
                    log.exception("Output status listener error")

    def get_output_status(self, output_id: str) -> tuple[SourceStatus, str]:
        return self._output_status.get(output_id, (SourceStatus.INACTIVE, ""))

    # ------------------------------------------------------------------
    # Loading barrier
    # ------------------------------------------------------------------

    def begin_loading(self, source_id: str) -> None:
        """Called by a source before it starts bulk-importing historical data."""
        from .merge_rules import _source_tier
        tier = _source_tier(source_id)
        progress_cbs: list[Callable[[int, int], None]] = []
        with self._lock:
            if source_id in self._loading_sources:
                return   # already registered (e.g. synchronously by start())
            self._loading_sources.add(source_id)
            self._tier_loading.setdefault(tier, set()).add(source_id)
            self._loading_total += 1
            total = self._loading_total
            done = self._loading_done_count
            progress_cbs = list(self._loading_progress_cbs)
        log.debug("Loading started: %s tier=%d (%d active)",
                  source_id, tier, len(self._loading_sources))
        for cb in progress_cbs:
            try:
                cb(done, total)
            except Exception:
                log.exception("Loading progress callback error")

    def end_loading(self, source_id: str) -> None:
        """Called by a source once its initial bulk-import is complete.

        The source has only *queued* its QSOs at this point, so the barrier is
        released by the worker after it has stored everything queued before.
        """
        if self._running:
            self._queue.put(functools.partial(self._finish_loading, source_id))
        else:
            self._finish_loading(source_id)

    def _finish_loading(self, source_id: str) -> None:
        from .merge_rules import _source_tier
        tier = _source_tier(source_id)
        fire: list[Callable[[], None]] = []
        tier_fire: list[Callable[[], None]] = []
        progress_cbs: list[Callable[[int, int], None]] = []
        with self._lock:
            if source_id not in self._loading_sources:
                return
            self._loading_sources.discard(source_id)
            self._tier_loading.get(tier, set()).discard(source_id)
            self._loading_done_count += 1
            total = self._loading_total
            done = self._loading_done_count
            progress_cbs = list(self._loading_progress_cbs)
            log.debug("Loading done: %s tier=%d (%d remaining)",
                      source_id, tier, len(self._loading_sources))
            if not self._tier_loading.get(tier):
                tier_fire = list(self._tier_complete_cbs.pop(tier, []))
            if not self._loading_sources:
                fire = list(self._loading_done_cbs)
                self._loading_done_cbs.clear()
        for cb in progress_cbs:
            try:
                cb(done, total)
            except Exception:
                log.exception("Loading progress callback error")
        for cb in tier_fire:
            threading.Thread(target=cb, daemon=True,
                             name=f"tier-{tier}-complete-cb").start()
        for cb in fire:
            threading.Thread(target=cb, daemon=True,
                             name="loading-complete-cb").start()

    def on_tier_complete(self, tier: int, cb: Callable[[], None]) -> None:
        """Register *cb* to be called once all tier-*tier* sources finish loading.

        Fires immediately (in a daemon thread) when no tier-*tier* source has
        registered any loading activity — i.e. when the tier is already done or
        was never active.
        """
        with self._lock:
            if self._tier_loading.get(tier):
                self._tier_complete_cbs.setdefault(tier, []).append(cb)
                return
        threading.Thread(target=cb, daemon=True,
                         name=f"tier-{tier}-complete-cb").start()

    def on_loading_complete(self, cb: Callable[[], None]) -> None:
        """Register *cb* to be called (in a daemon thread) once all sources
        have finished their initial load.  If no loading is active right now,
        *cb* is called immediately in a daemon thread."""
        with self._lock:
            if self._loading_sources:
                self._loading_done_cbs.append(cb)
                return
        threading.Thread(target=cb, daemon=True,
                         name="loading-complete-cb").start()

    def on_loading_progress(self, cb: Callable[[int, int], None]) -> None:
        """Register *cb(done, total)* called on every begin/end_loading event."""
        with self._lock:
            self._loading_progress_cbs.append(cb)

    # ------------------------------------------------------------------
    # Worker
    # ------------------------------------------------------------------

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                break
            if self._stopping and self._can_skip(item):
                continue
            try:
                self._process(item)
            except Exception:
                if isinstance(item, QSO):
                    self._lost = True   # no read position may move past it
                log.exception("Hub worker: error processing %r", item)

    def _process(self, item) -> None:
        """Handle one queue item; waits while the database cannot be written.

        A QSO received by UDP exists nowhere else, so it is not dropped
        because another program holds the database for a moment.
        """
        delay = _RETRY_FIRST_S
        while True:
            try:
                if callable(item):
                    item()
                else:
                    self._dispatch(item)
                return
            except sqlite3.OperationalError as exc:
                if not any(text in str(exc) for text in _TEMPORARY_ERRORS):
                    raise
                if self._stopping:
                    if isinstance(item, QSO):
                        log.error("QSO nicht gespeichert: %s",
                                  AdifWriter.record(item).strip())
                    raise
                log.warning("Datenbank nicht beschreibbar (%s), neuer Versuch "
                            "in %g s", exc, delay)
                self._wake.wait(delay)
                delay = min(delay * 2, 30)

    def _store_correction(self, qso: QSO) -> tuple[QSO, str]:
        """Store a logbook edit and bring the waiting uploads up to date."""
        old = self.store.find_existing(qso._previous)
        if old is None:
            return self.store.insert_or_merge(qso)
        self.hold([old])        # not to be dropped as "deleted" meanwhile
        try:
            stored, action = self.store.insert_or_merge(qso)
        finally:
            self.release([old])
        if action == "merged":
            self._correct_uploads(old, stored)
        return stored, action

    def _correct_uploads(self, old: QSO, new: QSO) -> None:
        from ..outputs.base import PendingUploads
        new = copy.copy(new)
        new._live = False
        # also for outputs that are switched off at the moment
        PendingUploads(Path(self.store.db_path).parent
                       / "pending_uploads.db").correct(old, new)
        for output in list(self._outputs):
            corrected = getattr(getattr(output, "__self__", None), "corrected", None)
            if corrected is not None:
                try:
                    corrected(old, new)
                except Exception:
                    log.exception("Output error for %s", new)

    def post_status(self, qso: QSO, fields: dict[str, str],
                    source: str = "") -> None:
        """Thread-safe: set only *fields* on the stored record matching *qso*.

        Used for upload feedback: unlike post() it never re-applies the rest of
        a (possibly outdated) snapshot, can clear values and never inserts.
        *source* adds a label to the record's sources.
        """
        self._queue.put(functools.partial(self._apply_status, qso, fields, source))

    def post_status_upgrade(self, qso: QSO) -> None:
        """Thread-safe: take over "sent" and "confirmed" from another logbook.

        Like post_status() this never inserts, and it never takes anything back.
        """
        self._queue.put(functools.partial(self._apply_status_upgrade, qso))

    def _apply_status_upgrade(self, qso: QSO) -> None:
        _normalize_mode(qso)
        updated = self.store.upgrade_status(qso)
        if updated is not None:
            self._notify(updated)

    def hold(self, qsos: list[QSO]) -> None:
        """Do not upload *qsos* for now (they are about to be deleted)."""
        self._held = self._held | {upload_key(q) for q in qsos}

    def release(self, qsos: list[QSO]) -> None:
        self._held = self._held - {upload_key(q) for q in qsos}

    def upload_state(self, qso: QSO) -> str:
        """"ok", "held" or "deleted": outputs ask right before sending."""
        if upload_key(qso) in self._held:
            return "held"
        probe = copy.copy(qso)
        _normalize_mode(probe)
        return "deleted" if self.store.is_deleted(probe) else "ok"

    def after_stored(self, save: Callable[[], None]) -> None:
        """Run *save* once everything posted before it is in the database.

        For a source's read position: saved too early, a crash or a failed
        write would leave QSOs behind that are never fetched again.
        """
        def _save() -> None:
            if self._lost:
                log.warning("Lesestand nicht gespeichert, weil ein QSO nicht "
                            "gespeichert werden konnte")
            else:
                save()

        if self._running:
            self._queue.put(functools.partial(_save))
        elif not self._stopping:
            _save()

    def history_read(self, source: str) -> None:
        """A local log was read completely.

        Noted only after the QSOs queued before have been stored.
        """
        done = functools.partial(self.store.history_done, source)
        if self._running:
            self._queue.put(done)
        else:
            done()

    def post_qrz_confirmation(self, qso: QSO) -> None:
        """Thread-safe: mark the stored record matching *qso* as confirmed."""
        self._queue.put(functools.partial(self._apply_qrz_confirmation, qso))

    def _apply_qrz_confirmation(self, qso: QSO) -> None:
        _normalize_mode(qso)
        updated = self.store.confirm_qrz(qso)
        if updated is not None:
            self._notify(updated)

    def _apply_status(self, qso: QSO, fields: dict[str, str],
                      source: str = "") -> None:
        # a QSO read back from an upload queue is in ADIF spelling
        probe = copy.copy(qso)
        _normalize_mode(probe)
        updated = self.store.set_fields(probe, fields, source=source)
        if updated is not None:
            self._notify(updated)

    def _notify(self, updated: QSO) -> None:
        """Tell the outputs (and the table) that a stored record changed."""
        updated._live = False
        for output in list(self._outputs):
            try:
                output(updated)
            except Exception:
                log.exception("Output error for %s", updated)

    def _can_skip(self, item) -> bool:
        """What need not be done any more when the program is closing."""
        if isinstance(item, functools.partial):
            # releasing the barrier would start syncs on half-loaded data
            return item.func == self._finish_loading
        # history of a known local log: read again at the next start
        return item._catchup

    def _dispatch(self, qso: QSO) -> None:
        _normalize_mode(qso)
        _repair_encoding(qso)
        if qso._previous is not None:
            _normalize_mode(qso._previous)
            _repair_encoding(qso._previous)
        if qso._live:
            for listener in self._received_listeners:
                listener(qso._source)
        if (self.completer and qso._live and qso._previous is None
                and not self._stopping):
            # Before storing, so that every output gets the completed QSO.
            # Only newly logged ones: this waits for the network.
            self.completer(qso)
        if qso._previous is None:
            stored_qso, action = self.store.insert_or_merge(qso)
        else:
            stored_qso, action = self._store_correction(qso)

        if action == "skipped":
            return

        if action == "duplicate":
            log.debug("Duplicate skipped: call=%s date=%s time=%s band=%s mode=%s src=%s",
                      qso.call, qso.qso_date, qso.time_on, qso.band, qso.mode, qso._source)
            return  # already in store and GUI — don't forward

        if action == "merged":
            log.debug("Merged into existing record: call=%s date=%s time=%s band=%s mode=%s src=%s → eqsl_rcvd=%s",
                      stored_qso.call, stored_qso.qso_date, stored_qso.time_on,
                      stored_qso.band, stored_qso.mode, stored_qso._source,
                      stored_qso.eqsl_qsl_rcvd)
            # Mark as non-live so the GUI updates the existing row
            # instead of scrolling to / inserting a new one.
            stored_qso._live = False
            for output in list(self._outputs):
                try:
                    output(stored_qso)
                except Exception:
                    log.exception("Output error for %s", stored_qso)
            return

        # action == "inserted": genuinely new QSO — forward to all outputs
        log.debug("Inserted new QSO: %s", stored_qso)
        for output in list(self._outputs):
            try:
                output(stored_qso)
            except Exception:
                log.exception("Output error for %s", stored_qso)
