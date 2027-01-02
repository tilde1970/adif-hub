"""Abstract base class for all ADIF outputs."""

from __future__ import annotations

import logging
import queue
import sqlite3
import threading
from abc import ABC, abstractmethod
from pathlib import Path

from ..core.adif_parser import AdifParser, AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.merge_rules import _base_call
from ..core.qso import QSO, upload_key

log = logging.getLogger(__name__)


class BaseOutput(ABC):
    """Outputs receive a QSO object and do something with it.

    Each output has a hub reference so it can report its own status
    (analogous to BaseSource).
    """

    #: True for outputs that send data over the internet (LoTW upload).
    remote: bool = False

    #: identifies a QSO in this output's queue
    _key = staticmethod(upload_key)

    def __init__(self, hub: AdifHub, output_id: str) -> None:
        self.hub = hub
        self.output_id = output_id
        self._enabled: bool = True
        # Failed uploads of this session: key → (qso, reason)
        self._errors: dict[str, tuple[QSO, str]] = {}

    @property
    @abstractmethod
    def label(self) -> str:
        """Human-readable name shown in the GUI."""

    @abstractmethod
    def handle(self, qso: QSO) -> None:
        """Called for every incoming QSO. Must not block for long."""

    # ------------------------------------------------------------------
    # Upload overview (GUI)
    # ------------------------------------------------------------------

    @property
    def enabled(self) -> bool:
        return self._enabled

    def waiting(self) -> list[tuple[QSO, str]]:
        """QSOs that still have to be uploaded, with the reason."""
        return list(self._errors.values())

    def retry(self, keys: set[str] | None = None) -> None:
        """Try the waiting QSOs again; *keys* limits it (see upload_key)."""
        if not self._enabled:
            return
        for key, (qso, _) in list(self._errors.items()):
            if keys is None or key in keys:
                del self._errors[key]
                self._enqueue(qso)

    def _note_failure(self, qso: QSO) -> None:
        self._errors[upload_key(qso)] = (qso, self.hub.get_output_status(self.output_id)[1])

    def _note_success(self, qso: QSO) -> None:
        self._errors.pop(upload_key(qso), None)

    def corrected(self, previous: QSO, qso: QSO) -> None:
        """The logbook corrected a contact: what still waits is outdated."""
        waiting = self._errors.pop(upload_key(previous), None)
        if not self._swap_queued(previous, qso) and waiting and self._enabled:
            self._enqueue(qso)

    def _swap_queued(self, previous: QSO, qso: QSO) -> bool:
        """Replace *previous* in the queue; False if it is not in it."""
        waiting = getattr(self, "_queue", None)
        if waiting is None:
            return False
        old, swapped = self._key(previous), False
        with waiting.mutex:
            for i, item in enumerate(waiting.queue):
                if self._key(item) == old:
                    waiting.queue[i] = qso
                    swapped = True
        queued = getattr(self, "_queued", None)
        if swapped and queued is not None:
            queued.discard(old)
            queued.add(self._key(qso))
        return swapped

    def _blocked(self, qso: QSO) -> bool:
        """True if *qso* must not be sent (now): check right before sending."""
        state = self.hub.upload_state(qso)
        if state == "deleted":
            self._note_success(qso)     # nothing left to do
        elif state == "held":
            self._note_failure(qso)     # waits until released
        return state != "ok"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def set_enabled(self, enabled: bool) -> None:
        """Called by the GUI toggle.

        Automatically drains ``self._queue`` (if present) when disabling so
        that worker threads stop uploading immediately.  Subclasses may
        override but should call ``super().set_enabled(enabled)``.
        """
        self._enabled = enabled
        if enabled:
            self._set_status(SourceStatus.ACTIVE, "Bereit")
        else:
            q = getattr(self, "_queue", None)
            if q is not None:
                drained = 0
                while True:
                    try:
                        q.get_nowait()
                        drained += 1
                    except Exception:
                        break
                if drained:
                    log.debug("%s: %d ausstehende QSO(s) verworfen (deaktiviert)",
                              self.output_id, drained)
            self._set_status(SourceStatus.INACTIVE, "Deaktiviert")

    def _set_status(self, status: SourceStatus, detail: str = "") -> None:
        self.hub.set_output_status(self.output_id, status, detail)

    def _set_active(self, detail: str = "") -> None:
        self._set_status(SourceStatus.ACTIVE, detail)

    def _set_error(self, detail: str = "") -> None:
        self._set_status(SourceStatus.ERROR, detail)


# Failed uploads are retried after this many seconds without new work.
RETRY_INTERVAL_S = 900
# Error texts starting like this wait for the user: sending again cannot help.
REJECTED = "Abgelehnt: "


class PendingUploads:
    """QSOs not yet accepted by a service — survives restarts."""

    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        with self._lock, self._conn:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS pending (output TEXT, key TEXT, "
                "adif TEXT, PRIMARY KEY (output, key))")
            columns = [r[1] for r in self._conn.execute("PRAGMA table_info(pending)")]
            if "error" not in columns:      # databases of older versions
                self._conn.execute("ALTER TABLE pending ADD COLUMN error TEXT")
            # keys of older versions could not be found again after a restart
            for output, key, adif in self._conn.execute(
                    "SELECT output, key, adif FROM pending").fetchall():
                for qso in AdifParser.stream_string(adif):
                    if upload_key(qso) != key:
                        self._conn.execute(
                            "UPDATE OR REPLACE pending SET key=? "
                            "WHERE output=? AND key=?", (upload_key(qso), output, key))

    def add(self, output: str, qso: QSO) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO pending (output, key, adif) VALUES (?,?,?)",
                               (output, upload_key(qso), AdifWriter.record(qso)))

    def remove(self, output: str, qso: QSO) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM pending WHERE output=? AND key=?",
                               (output, upload_key(qso)))

    def discard(self, qso: QSO) -> None:
        """Drop *qso* from the queues of all outputs."""
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM pending WHERE key=?", (upload_key(qso),))

    def correct(self, previous: QSO, qso: QSO) -> None:
        """Queue *qso* in place of *previous*, for every output that waits.

        A rejected one gets a new chance: the user has just changed it.
        """
        with self._lock, self._conn:
            outputs = [r[0] for r in self._conn.execute(
                "SELECT output FROM pending WHERE key=?", (upload_key(previous),))]
        for output in outputs:
            self.remove(output, previous)
            self.add(output, qso)

    def set_error(self, output: str, qso: QSO, error: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("UPDATE pending SET error=? WHERE output=? AND key=?",
                               (error, output, upload_key(qso)))

    def entries(self, output: str) -> list[tuple[QSO, str]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT adif, error FROM pending WHERE output=? ORDER BY rowid",
                (output,)).fetchall()
        return [(q, error or "") for adif, error in rows
                for q in AdifParser.stream_string(adif)]

    def load(self, output: str) -> list[QSO]:
        return [qso for qso, _ in self.entries(output)]


class UploadOutput(BaseOutput):
    """Base for online uploads with a persistent queue.

    Accepts live QSOs and QSOs added by the startup catch-up (logged while the
    Hub was closed).  A QSO stays pending until ``_done()`` is called.
    """

    remote = True

    def __init__(self, hub: AdifHub, output_id: str) -> None:
        super().__init__(hub, output_id)
        self._queue: queue.Queue[QSO] = queue.Queue()
        self._queued: set[str] = set()
        self._pending = PendingUploads(
            Path(hub.store.db_path).parent / "pending_uploads.db")

    def corrected(self, previous: QSO, qso: QSO) -> None:
        # the hub has rewritten the stored queue already
        if self._swap_queued(previous, qso) or not self._enabled:
            return
        key = upload_key(qso)
        if any(upload_key(q) == key for q in self._pending.load(self.output_id)):
            self._enqueue(qso)

    def handle(self, qso: QSO) -> None:
        if not (qso._live or qso._catchup):
            return
        self._pending.add(self.output_id, qso)
        self._enqueue(qso)

    def set_enabled(self, enabled: bool) -> None:
        super().set_enabled(enabled)   # disabling drains the queue
        if enabled:
            self._requeue_pending()
        else:
            self._queued.clear()

    def _enqueue(self, qso: QSO) -> None:
        key = upload_key(qso)
        if key not in self._queued:
            self._queued.add(key)
            self._queue.put(qso)

    def _requeue_pending(self) -> None:
        for qso, error in self._pending.entries(self.output_id):
            if not error.startswith(REJECTED):
                self._enqueue(qso)

    def waiting(self) -> list[tuple[QSO, str]]:
        return self._pending.entries(self.output_id)

    def retry(self, keys: set[str] | None = None) -> None:
        if not self._enabled:
            return
        for qso in self._pending.load(self.output_id):
            if keys is None or upload_key(qso) in keys:
                self._enqueue(qso)

    def _done(self, qso: QSO) -> None:
        self._pending.remove(self.output_id, qso)
        self._queued.discard(upload_key(qso))

    def _failed(self, qso: QSO) -> None:
        self._queued.discard(upload_key(qso))   # stays pending
        self._pending.set_error(
            self.output_id, qso, self.hub.get_output_status(self.output_id)[1])

    def _blocked(self, qso: QSO) -> bool:
        state = self.hub.upload_state(qso)
        if state == "deleted":
            self._done(qso)
        elif state == "held":
            self._queued.discard(upload_key(qso))   # stays pending
        return state != "ok"

    def _run_single(self, post) -> None:
        """Worker loop: *post(qso)* returns True once nothing is left to do."""
        while True:
            try:
                qso = self._queue.get(timeout=RETRY_INTERVAL_S)
            except queue.Empty:
                if self._enabled:
                    self._requeue_pending()
                continue
            if not self._enabled:
                continue
            if self._blocked(qso):
                continue
            try:
                done = post(qso)
            except Exception:
                log.exception("%s: upload error", self.output_id)
                done = False
            self._done(qso) if done else self._failed(qso)


def own_contact(qso: QSO, callsign: str) -> bool:
    """False for a contact made under a call that is not the account's.

    A logbook account belongs to one callsign; /P and the like are the same.
    A contact or an account without a callsign says nothing.
    """
    call = (qso.station_callsign or "").strip()
    return not call or not callsign or _base_call(call) == _base_call(callsign)
