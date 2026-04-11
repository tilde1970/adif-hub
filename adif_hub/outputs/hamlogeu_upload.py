"""Output: upload QSOs to HamLog.eu via the HamLog.eu API.

API endpoint: POST https://www.hamlog.eu/api/qso/upload/
Parameters (form-encoded):
  api_key  - HamLog.eu API key
  adif     - single ADIF record string

The API returns "OK" on success or an error message.

Initial-sync strategy
---------------------
A local SQLite tracking DB (~/.local/share/adif_hub/hamlogeu_uploaded.db)
records every QSO key successfully acknowledged by HamLog.eu.

On startup, once all sources finish loading, the tracking DB is first seeded
from QSOs that already carry ``hamlogeu_qso_upload_status='Y'`` in the hub
store (e.g. imported from a logger that already uploaded them).  Then only
the remaining QSOs are uploaded.
"""

from __future__ import annotations

import logging
import queue
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseOutput

log = logging.getLogger(__name__)

_API_URL    = "https://www.hamlog.eu/api/qso/upload/"
_USER_AGENT = "ADIF-Hub/0.1 (github.com/tilde1970/adif-hub)"

_STATE_DIR = Path.home() / ".local" / "share" / "adif_hub"

_DEFAULT_UPLOAD_DELAY   = 1.5   # seconds, bulk only; live QSOs are not delayed
_TIMEOUT_RETRIES        = 2     # extra attempts on network error (3 total)
_TIMEOUT_WAIT           = 10    # seconds between retries for same QSO
_MAX_CONSECUTIVE_ERRORS = 3     # pause worker after this many consecutive failures
_PAUSE_ON_ERRORS        = 120   # seconds

# Extra-dict fields to strip before sending (same rules as Wavelog / HRDLog).
_BLOCKED_SUFFIXES: tuple[str, ...] = (
    "_qso_upload_status",
    "_intl",
)
_BLOCKED_FIELDS: frozenset[str] = frozenset({
    "my_darc_dok",
    "swl",
    "qso_complete",
    "a_index",
    "sfi",
})


def _qso_key(qso: QSO) -> str:
    call = str(qso.call or "").upper().strip()

    date_val = qso.qso_date or ""
    if hasattr(date_val, "strftime"):
        date_str = date_val.strftime("%Y%m%d")
    else:
        date_str = str(date_val).replace("-", "")[:8].strip()

    time_val = qso.time_on or ""
    if hasattr(time_val, "strftime"):
        time_str = time_val.strftime("%H%M")
    else:
        time_str = str(time_val).replace(":", "")[:4].strip()

    band = str(qso.band or "").lower().strip()
    mode = str(qso.mode or "").upper().strip()
    return "|".join([call, date_str, time_str, band, mode])


class HamlogeuUploadOutput(BaseOutput):
    """Posts QSOs to HamLog.eu with deduplication via a local tracking DB."""

    remote: bool = True

    def __init__(self,
                 hub: AdifHub,
                 api_key: str,
                 callsign: str = "",
                 upload_delay: float = _DEFAULT_UPLOAD_DELAY,
                 timeout: float = 15.0) -> None:
        super().__init__(hub, "hamlogeu_upload")
        self.api_key      = api_key
        self.callsign     = callsign.upper()
        self.upload_delay = upload_delay
        self.timeout      = timeout
        self._uploaded    = 0

        self._queue: queue.Queue[QSO] = queue.Queue()
        self._track_lock = threading.Lock()
        self._track_conn = self._open_tracking_db()
        self._sync_scheduled = False

        self._set_status(SourceStatus.ACTIVE, "HamLog.eu")
        self._thread = threading.Thread(
            target=self._worker, name="hamlogeu-uploader", daemon=True
        )
        self._thread.start()

    # ------------------------------------------------------------------
    # Tracking DB
    # ------------------------------------------------------------------

    def _open_tracking_db(self) -> sqlite3.Connection:
        _STATE_DIR.mkdir(parents=True, exist_ok=True)
        db_path = _STATE_DIR / "hamlogeu_uploaded.db"
        conn = sqlite3.connect(str(db_path), check_same_thread=False)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS uploaded (key TEXT PRIMARY KEY)"
        )
        conn.commit()
        return conn

    def _is_uploaded(self, qso: QSO) -> bool:
        key = _qso_key(qso)
        with self._track_lock:
            row = self._track_conn.execute(
                "SELECT 1 FROM uploaded WHERE key = ?", (key,)
            ).fetchone()
        return row is not None

    def _mark_uploaded(self, qso: QSO) -> None:
        key = _qso_key(qso)
        with self._track_lock:
            self._track_conn.execute(
                "INSERT OR IGNORE INTO uploaded (key) VALUES (?)", (key,)
            )
            self._track_conn.commit()
        from copy import copy as _copy
        status_qso = _copy(qso)
        status_qso.hamlogeu_qso_upload_status = "Y"
        status_qso._live = False
        status_qso._from_update = True
        self.hub.post(status_qso)

    # ------------------------------------------------------------------
    # Baseline / seeding
    # ------------------------------------------------------------------

    def _seed_tracking_db_from_store(self) -> int:
        """Pre-populate the tracking DB from QSOs already marked as uploaded."""
        keys = [
            _qso_key(q) for q in self.hub.store.get_all()
            if getattr(q, "hamlogeu_qso_upload_status", "").upper() == "Y"
        ]
        if not keys:
            return 0
        with self._track_lock:
            self._track_conn.executemany(
                "INSERT OR IGNORE INTO uploaded (key) VALUES (?)",
                [(k,) for k in keys],
            )
            self._track_conn.commit()
            new_count = self._track_conn.execute("SELECT changes()").fetchone()[0]
        if new_count:
            log.info(
                "HamLog.eu: %d QSO(s) aus Store-Status vormarkiert "
                "(hamlogeu_qso_upload_status=Y)",
                new_count,
            )
        return new_count

    def import_adif_baseline(self, file_path) -> int:
        """Mark every QSO in a HamLog.eu ADIF export as already uploaded."""
        from ..core.adif_parser import AdifParser
        from pathlib import Path as _Path

        keys = [_qso_key(q) for q in AdifParser.stream_file(_Path(file_path))
                if q.call]
        if keys:
            with self._track_lock:
                self._track_conn.execute("DELETE FROM uploaded")
                self._track_conn.executemany(
                    "INSERT OR IGNORE INTO uploaded (key) VALUES (?)",
                    [(k,) for k in keys],
                )
                self._track_conn.commit()

        count = len(keys)
        log.info("HamLog.eu baseline: %d QSOs aus %s markiert", count, file_path)

        if keys:
            key_set = set(keys)
            from copy import copy as _copy
            for qso in self.hub.store.get_all():
                if _qso_key(qso) in key_set:
                    status_qso = _copy(qso)
                    status_qso.hamlogeu_qso_upload_status = "Y"
                    status_qso._live = False
                    status_qso._from_update = True
                    self.hub.post(status_qso)

        threading.Thread(
            target=self._schedule_initial_sync,
            name="hamlogeu-baseline-sync",
            daemon=True,
        ).start()
        return count

    # ------------------------------------------------------------------
    # Enable / disable
    # ------------------------------------------------------------------

    def set_enabled(self, enabled: bool) -> None:
        super().set_enabled(enabled)
        if enabled:
            self._set_active(f"{self._uploaded} hochgeladen")
            if not self._sync_scheduled:
                self._sync_scheduled = True
                self.hub.on_loading_complete(self._schedule_initial_sync)

    @property
    def label(self) -> str:
        cs = f" {self.callsign}" if self.callsign else ""
        return f"HamLog.eu{cs}"

    # ------------------------------------------------------------------
    # Initial diff-sync
    # ------------------------------------------------------------------

    def _schedule_initial_sync(self) -> None:
        try:
            if not self._enabled:
                return
            self._seed_tracking_db_from_store()
            all_qsos = self.hub.store.get_all()
            pending  = [q for q in all_qsos if not self._is_uploaded(q)]
            if not pending:
                log.info("HamLog.eu initial sync: alle QSOs bereits hochgeladen")
                self._set_active(f"{self._uploaded} hochgeladen")
                return
            log.info("HamLog.eu initial sync: %d QSO(s) werden hochgeladen",
                     len(pending))
            self._set_status(SourceStatus.CONNECTING,
                             f"Sync: {len(pending)} QSO(s) ausstehend…")
            for qso in pending:
                self._queue.put(qso)
        except Exception:
            log.exception("HamLog.eu initial sync error")

    def sync_pending(self) -> int:
        """Enqueue all untracked QSOs. Returns the number enqueued."""
        all_qsos = self.hub.store.get_all()
        pending  = [q for q in all_qsos if not self._is_uploaded(q)]
        for qso in pending:
            self._queue.put(qso)
        if pending:
            log.info("HamLog.eu: %d QSO(s) zur Warteschlange hinzugefügt",
                     len(pending))
            self._set_status(SourceStatus.CONNECTING,
                             f"Sync: {len(pending)} QSO(s) ausstehend…")
        return len(pending)

    def reset_tracking_db(self) -> None:
        """Clear the tracking DB and trigger a full re-upload."""
        with self._track_lock:
            self._track_conn.execute("DELETE FROM uploaded")
            self._track_conn.commit()
        self._uploaded = 0
        log.info("HamLog.eu: Tracking-DB zurückgesetzt")
        from copy import copy as _copy
        for qso in self.hub.store.get_all():
            if getattr(qso, "hamlogeu_qso_upload_status", "") == "Y":
                cleared = _copy(qso)
                cleared.hamlogeu_qso_upload_status = ""
                cleared._live = False
                cleared._from_update = True
                self.hub.post(cleared)
        if self._enabled:
            threading.Thread(
                target=self._schedule_initial_sync,
                name="hamlogeu-reset-sync",
                daemon=True,
            ).start()

    # ------------------------------------------------------------------
    # Handle (live QSOs from hub)
    # ------------------------------------------------------------------

    def handle(self, qso: QSO) -> None:
        if not qso._live:
            return
        if self._is_uploaded(qso):
            log.debug("HamLog.eu: already uploaded, skipping: %s", qso)
            return
        self._queue.put(qso)

    # ------------------------------------------------------------------
    # Worker
    # ------------------------------------------------------------------

    def _worker(self) -> None:
        consecutive_errors = 0
        while True:
            qso = self._queue.get()
            if not self._enabled:
                continue

            result = "timeout"
            for attempt in range(_TIMEOUT_RETRIES + 1):
                result = self._post(qso)
                if result != "timeout":
                    break
                if attempt < _TIMEOUT_RETRIES:
                    log.warning(
                        "HamLog.eu: Timeout für %s — Retry %d/%d in %d s…",
                        qso.call, attempt + 1, _TIMEOUT_RETRIES, _TIMEOUT_WAIT,
                    )
                    self._set_status(SourceStatus.CONNECTING,
                                     f"Timeout — Retry {attempt + 1}/{_TIMEOUT_RETRIES}…")
                    time.sleep(_TIMEOUT_WAIT)

            if result in ("ok", "duplicate"):
                consecutive_errors = 0
            else:
                consecutive_errors += 1
                if result == "timeout":
                    log.warning(
                        "HamLog.eu: %s nach %d Versuchen übersprungen (bleibt ausstehend)",
                        qso.call, _TIMEOUT_RETRIES + 1,
                    )
                if consecutive_errors >= _MAX_CONSECUTIVE_ERRORS:
                    log.error(
                        "HamLog.eu: %d aufeinanderfolgende Fehler — "
                        "Pause %d s vor nächstem Versuch…",
                        consecutive_errors, _PAUSE_ON_ERRORS,
                    )
                    self._set_status(
                        SourceStatus.CONNECTING,
                        f"Pause {_PAUSE_ON_ERRORS} s nach {consecutive_errors} Fehlern…",
                    )
                    time.sleep(_PAUSE_ON_ERRORS)
                    consecutive_errors = 0

            if not qso._live and result in ("ok", "duplicate"):
                time.sleep(self.upload_delay)

    def _post(self, qso: QSO) -> str:
        """Returns 'ok', 'duplicate', 'timeout', 'auth_error', or 'error'."""
        self._set_status(SourceStatus.CONNECTING, "Sende…")

        from copy import copy as _copy
        send_qso = _copy(qso)
        send_qso.extra = {
            k: v for k, v in (qso.extra or {}).items()
            if not any(k.lower().endswith(s) for s in _BLOCKED_SUFFIXES)
            and k.lower() not in _BLOCKED_FIELDS
        }
        adif_record = AdifWriter.record(send_qso).strip()

        params = urllib.parse.urlencode({
            "api_key": self.api_key,
            "adif":    adif_record,
        })
        req = urllib.request.Request(
            _API_URL,
            data=params.encode(),
            method="POST",
            headers={"User-Agent": _USER_AGENT},
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body        = resp.read().decode("utf-8", errors="replace").strip()
                http_status = resp.status
        except urllib.error.HTTPError as exc:
            body        = exc.read().decode("utf-8", errors="replace").strip()
            http_status = exc.code
        except OSError as exc:
            log.warning("HamLog.eu network error für %s: %s", qso.call, exc)
            self._set_status(SourceStatus.CONNECTING, f"Netzwerkfehler: {exc}")
            return "timeout"

        return self._handle_response(http_status, body, qso)

    def _handle_response(self, http_status: int, body: str, qso: QSO) -> str:
        body_lower = body.lower()

        if http_status in (200, 201) and body_lower.startswith("ok"):
            log.info("HamLog.eu: logged %s", qso)
            self._uploaded += 1
            self._set_active(f"{self._uploaded} hochgeladen")
            self._mark_uploaded(qso)
            return "ok"

        if http_status in (200, 201) and "duplicate" in body_lower:
            log.debug("HamLog.eu: duplicate skipped: %s", qso)
            self._uploaded += 1
            self._set_active(f"{self._uploaded} hochgeladen")
            self._mark_uploaded(qso)
            return "duplicate"

        if http_status in (401, 403) or "invalid" in body_lower or \
                "api_key" in body_lower or "auth" in body_lower:
            log.error("HamLog.eu: Authentifizierungsfehler (HTTP %d): %s",
                      http_status, body[:200])
            self._set_error(f"Auth-Fehler: {body[:100]}")
            return "auth_error"

        log.error("HamLog.eu upload failed (HTTP %d) für %s: %s",
                  http_status, qso.call, body[:200])
        self._set_error(f"HTTP {http_status}: {body[:100]}")
        return "error"
