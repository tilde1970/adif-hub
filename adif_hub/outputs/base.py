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
        """Called by the GUI toggle.

        Automatically drains ``self._queue`` (if present) when disabling so
        that worker threads stop uploading immediately.  Subclasses may
        override but should call ``super().set_enabled(enabled)``.
        """
        self._enabled = enabled
        if not enabled:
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


def upload_key(qso: QSO) -> str:
    return "|".join(str(v or "").upper() for v in (
        qso.call, qso.qso_date, qso.time_on, qso.band, qso.mode))


class PendingUploads:
    """QSOs not yet accepted by a service — survives restarts."""

    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        with self._lock, self._conn:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS pending (output TEXT, key TEXT, "
                "adif TEXT, PRIMARY KEY (output, key))")

    def add(self, output: str, qso: QSO) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO pending VALUES (?,?,?)",
                               (output, upload_key(qso), AdifWriter.record(qso)))

    def remove(self, output: str, qso: QSO) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM pending WHERE output=? AND key=?",
                               (output, upload_key(qso)))

    def load(self, output: str) -> list[QSO]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT adif FROM pending WHERE output=? ORDER BY rowid",
                (output,)).fetchall()
        return [q for (adif,) in rows for q in AdifParser.stream_string(adif)]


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
        for qso in self._pending.load(self.output_id):
            self._enqueue(qso)

    def _done(self, qso: QSO) -> None:
        self._pending.remove(self.output_id, qso)
        self._queued.discard(upload_key(qso))

    def _failed(self, qso: QSO) -> None:
        self._queued.discard(upload_key(qso))   # stays pending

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
            try:
                done = post(qso)
            except Exception:
                log.exception("%s: upload error", self.output_id)
                done = False
            self._done(qso) if done else self._failed(qso)
