"""Output: upload QSOs to HRDLog.net via the HRDLog real-time API.

API endpoint: POST https://robot.hrdlog.net/NewEntry.aspx

Parameters (form URL-encoded):
  Callsign  - operator callsign (your callsign)
  Code      - upload code from HRDLog.net profile ("Resend my code")
  App       - application identifier
  ADIFData  - single ADIF record string

Response (XML):
  Success:   <NewEntry><insert>N</insert></NewEntry>   (N > 0)
  Duplicate: <NewEntry><insert>0</insert></NewEntry>
  Error:     <NewEntry><error>message</error></NewEntry>

Initial-sync strategy
---------------------
A local SQLite tracking DB (~/.local/share/adif_hub/hrdlog_uploaded.db) records
every QSO key that has been acknowledged by HRDLog.net.

On startup, once all sources finish loading, we diff the hub store against the
tracking DB and enqueue only the missing QSOs.  Because HRDLog.net deduplicates
server-side (returns <insert>0</insert>) there is no baseline mechanism: on the
first run the full store is uploaded and duplicates are silently skipped.

Source: https://github.com/iw1qlh/HRDLOG-net-library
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

_API_URL    = "https://robot.hrdlog.net/NewEntry.aspx"
_APP_NAME   = "ADIF-Hub"
_USER_AGENT = "ADIF-Hub/0.1 (github.com/tilde1970/adif-hub)"

_STATE_DIR = Path.home() / ".local" / "share" / "adif_hub"

# Default pause between bulk-upload items (seconds).
# Applied only to non-live QSOs (initial sync / on-demand sync).
# Live QSOs are sent immediately without delay.
# HRDLog.net is a community server — 1.5 s gives it comfortable breathing room.
_DEFAULT_UPLOAD_DELAY = 1.5

# Per-QSO retry on timeout: how many extra attempts and wait between them.
_TIMEOUT_RETRIES  = 2    # up to 2 retries → 3 total attempts
_TIMEOUT_WAIT     = 10   # seconds between retries for the same QSO

# Circuit-breaker: after this many consecutive QSO failures pause the worker.
_MAX_CONSECUTIVE_ERRORS = 3
_PAUSE_ON_ERRORS        = 120   # seconds

# Extra-dict fields that HRDLog may not handle — strip before sending.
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
    """Stable deduplication key (mirrors the Wavelog implementation)."""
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


class HrdlogUploadOutput(BaseOutput):
    """Posts QSOs to HRDLog.net with deduplication via a local tracking DB."""

    remote: bool = True

    def __init__(self,
                 hub: AdifHub,
                 callsign: str,
                 upload_code: str,
                 upload_delay: float = _DEFAULT_UPLOAD_DELAY,
                 timeout: float = 15.0) -> None:
        super().__init__(hub, "hrdlog_upload")
        self.callsign     = callsign.upper()
        self.upload_code  = upload_code
        self.upload_delay = upload_delay   # only applied to bulk QSOs
        self.timeout      = timeout
        self._uploaded    = 0

        self._queue: queue.Queue[QSO] = queue.Queue()
        self._track_lock = threading.Lock()
        self._track_conn = self._open_tracking_db()
        self._sync_scheduled = False

        self._set_status(SourceStatus.ACTIVE,
                         f"HRDLog.net ({self.callsign})" if self.callsign
                         else "HRDLog.net")

        self._thread = threading.Thread(
            target=self._worker, name="hrdlog-uploader", daemon=True
        )
        self._thread.start()

    # ------------------------------------------------------------------
    # Tracking DB
    # ------------------------------------------------------------------

    def _open_tracking_db(self) -> sqlite3.Connection:
        _STATE_DIR.mkdir(parents=True, exist_ok=True)
        db_path = _STATE_DIR / "hrdlog_uploaded.db"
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
        # Feed upload status back to the store so the table column turns green.
        from copy import copy as _copy
        status_qso = _copy(qso)
        status_qso.hrdlog_qso_upload_status = "Y"
        status_qso._live = False
        status_qso._from_update = True
        self.hub.post(status_qso)

    # ------------------------------------------------------------------
    # Baseline import
    # ------------------------------------------------------------------

    def import_adif_baseline(self, file_path) -> int:
        """Mark every QSO in *file_path* (a HRDLog.net ADIF export) as already
        uploaded.  Returns the number of QSOs marked.

        Call this once when the user imports an ADIF export from their
        HRDLog.net logbook.  Afterwards ``_schedule_initial_sync`` will
        compute the diff and only upload genuinely missing QSOs.
        """
        from ..core.adif_parser import AdifParser
        from pathlib import Path as _Path

        keys: list[str] = []
        for qso in AdifParser.stream_file(_Path(file_path)):
            if qso.call:
                keys.append(_qso_key(qso))

        if keys:
            with self._track_lock:
                self._track_conn.execute("DELETE FROM uploaded")
                self._track_conn.executemany(
                    "INSERT OR IGNORE INTO uploaded (key) VALUES (?)",
                    [(k,) for k in keys],
                )
                self._track_conn.commit()

        count = len(keys)
        log.info("HRDLog.net baseline: %d QSOs aus %s markiert", count, file_path)

        # Update hrdlog_qso_upload_status = "Y" for all matched store QSOs.
        if keys:
            key_set = set(keys)
            from copy import copy as _copy
            for qso in self.hub.store.get_all():
                if _qso_key(qso) in key_set:
                    status_qso = _copy(qso)
                    status_qso.hrdlog_qso_upload_status = "Y"
                    status_qso._live = False
                    status_qso._from_update = True
                    self.hub.post(status_qso)

        # Trigger diff-sync — uploads only QSOs missing from the baseline.
        threading.Thread(
            target=self._schedule_initial_sync,
            name="hrdlog-baseline-sync",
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
        return f"HRDLog.net{cs}"

    # ------------------------------------------------------------------
    # Initial diff-sync
    # ------------------------------------------------------------------

    def _seed_tracking_db_from_store(self) -> int:
        """Pre-populate the tracking DB from QSOs that already carry
        ``hrdlog_qso_upload_status = 'Y'`` in the hub store (e.g. imported
        from QLog which records the upload status itself).

        Returns the number of newly inserted keys.
        """
        all_qsos = self.hub.store.get_all()
        keys = [
            _qso_key(q) for q in all_qsos
            if getattr(q, "hrdlog_qso_upload_status", "").upper() == "Y"
        ]
        if not keys:
            return 0
        with self._track_lock:
            self._track_conn.executemany(
                "INSERT OR IGNORE INTO uploaded (key) VALUES (?)",
                [(k,) for k in keys],
            )
            self._track_conn.commit()
            # Count how many were actually new (not already tracked).
            new_count = self._track_conn.execute(
                "SELECT changes()"
            ).fetchone()[0]
        if new_count:
            log.info(
                "HRDLog.net: %d QSO(s) aus Store-Status vormarkiert "
                "(hrdlog_qso_upload_status=Y)",
                new_count,
            )
        return new_count

    def _schedule_initial_sync(self) -> None:
        """Upload all QSOs not yet in the tracking DB.

        Before computing the diff, seeds the tracking DB from QSOs that
        already have hrdlog_qso_upload_status='Y' in the hub store — so
        QSOs imported from QLog (or another logger that already uploaded
        them) are never sent again.
        """
        try:
            if not self._enabled:
                return
            self._seed_tracking_db_from_store()
            all_qsos = self.hub.store.get_all()
            pending  = [q for q in all_qsos if not self._is_uploaded(q)]
            if not pending:
                log.info("HRDLog.net initial sync: alle QSOs bereits hochgeladen")
                self._set_active(f"{self._uploaded} hochgeladen")
                return
            log.info("HRDLog.net initial sync: %d QSO(s) werden hochgeladen",
                     len(pending))
            self._set_status(SourceStatus.CONNECTING,
                             f"Sync: {len(pending)} QSO(s) ausstehend…")
            for qso in pending:
                self._queue.put(qso)
        except Exception:
            log.exception("HRDLog.net initial sync error")

    def sync_pending(self) -> int:
        """Enqueue all QSOs not yet uploaded.  Returns the number enqueued.

        Safe to call at any time (e.g. from the GUI Tools menu).
        """
        all_qsos = self.hub.store.get_all()
        pending  = [q for q in all_qsos if not self._is_uploaded(q)]
        for qso in pending:
            self._queue.put(qso)
        if pending:
            log.info("HRDLog.net: %d QSO(s) zur Warteschlange hinzugefügt",
                     len(pending))
            self._set_status(SourceStatus.CONNECTING,
                             f"Sync: {len(pending)} QSO(s) ausstehend…")
        return len(pending)

    def reset_tracking_db(self) -> None:
        """Clear the tracking DB and trigger a full re-upload.

        Use after manually deleting QSOs from the HRDLog.net logbook.
        """
        with self._track_lock:
            self._track_conn.execute("DELETE FROM uploaded")
            self._track_conn.commit()
        self._uploaded = 0
        log.info("HRDLog.net: Tracking-DB zurückgesetzt")
        # Clear green status flags in store
        from copy import copy as _copy
        for qso in self.hub.store.get_all():
            if getattr(qso, "hrdlog_qso_upload_status", "") == "Y":
                cleared = _copy(qso)
                cleared.hrdlog_qso_upload_status = ""
                cleared._live = False
                cleared._from_update = True
                self.hub.post(cleared)
        if self._enabled:
            threading.Thread(
                target=self._schedule_initial_sync,
                name="hrdlog-reset-sync",
                daemon=True,
            ).start()

    # ------------------------------------------------------------------
    # Handle (live QSOs from hub)
    # ------------------------------------------------------------------

    def handle(self, qso: QSO) -> None:
        if not qso._live:
            return
        if self._is_uploaded(qso):
            log.debug("HRDLog.net: already uploaded, skipping: %s", qso)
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

            # Per-QSO retry loop for transient network errors.
            result = "timeout"
            for attempt in range(_TIMEOUT_RETRIES + 1):
                result = self._post(qso)
                if result != "timeout":
                    break
                if attempt < _TIMEOUT_RETRIES:
                    log.warning(
                        "HRDLog.net: Timeout für %s — Retry %d/%d in %d s…",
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
                        "HRDLog.net: %s nach %d Versuchen übersprungen (bleibt ausstehend)",
                        qso.call, _TIMEOUT_RETRIES + 1,
                    )
                # Circuit-breaker: pause after too many consecutive failures.
                if consecutive_errors >= _MAX_CONSECUTIVE_ERRORS:
                    log.error(
                        "HRDLog.net: %d aufeinanderfolgende Fehler — "
                        "Pause %d s vor nächstem Versuch…",
                        consecutive_errors, _PAUSE_ON_ERRORS,
                    )
                    self._set_status(
                        SourceStatus.CONNECTING,
                        f"Pause {_PAUSE_ON_ERRORS} s nach {consecutive_errors} Fehlern…",
                    )
                    time.sleep(_PAUSE_ON_ERRORS)
                    consecutive_errors = 0

            # Only throttle bulk/sync QSOs (_live=False); live QSOs go immediately.
            if not qso._live and result in ("ok", "duplicate"):
                time.sleep(self.upload_delay)

    def _post(self, qso: QSO) -> str:
        """Try to upload one QSO.

        Returns one of: ``'ok'``, ``'duplicate'``, ``'timeout'``,
        ``'auth_error'``, ``'error'``.
        """
        self._set_status(SourceStatus.CONNECTING, "Sende…")

        # Strip non-standard extra fields to avoid server errors.
        from copy import copy as _copy
        send_qso = _copy(qso)
        send_qso.extra = {
            k: v for k, v in (qso.extra or {}).items()
            if not any(k.lower().endswith(s) for s in _BLOCKED_SUFFIXES)
            and k.lower() not in _BLOCKED_FIELDS
        }
        adif_record = AdifWriter.record(send_qso).strip()

        params = urllib.parse.urlencode({
            "Callsign": self.callsign,
            "Code":     self.upload_code,
            "App":      _APP_NAME,
            "ADIFData": adif_record,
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
            # Covers timeouts, connection refused, DNS failures, …
            log.warning("HRDLog.net network error für %s: %s", qso.call, exc)
            self._set_status(SourceStatus.CONNECTING, f"Netzwerkfehler: {exc}")
            return "timeout"

        return self._handle_response(http_status, body, qso)

    def _handle_response(self, http_status: int, body: str, qso: QSO) -> str:
        body_lower = body.lower()

        if http_status not in (200, 201):
            log.error("HRDLog.net upload failed (HTTP %d) für %s: %s",
                      http_status, qso.call, body[:200])
            self._set_error(f"HTTP {http_status}: {body[:100]}")
            return "error"

        if "<error>" in body_lower:
            start  = body_lower.find("<error>")  + 7
            end    = body_lower.find("</error>")
            reason = body[start:end].strip() if end > start else body[:200]
            if "unknown" in reason.lower():
                log.error(
                    "HRDLog.net: Authentifizierungsfehler (unbekannter Nutzer): %s",
                    reason)
                self._set_error(f"Auth-Fehler: {reason[:100]}")
                return "auth_error"
            log.error("HRDLog.net upload failed für %s: %s", qso.call, reason)
            self._set_error(reason[:100])
            return "error"

        # Parse record number
        record_num = 0
        if "<insert>" in body_lower:
            start = body_lower.find("<insert>") + 8
            end   = body_lower.find("</insert>")
            try:
                record_num = int(body[start:end].strip())
            except (ValueError, IndexError):
                record_num = 0

        if record_num == 0:
            log.debug("HRDLog.net: duplicate skipped: %s", qso)
            self._uploaded += 1
            self._set_active(f"{self._uploaded} hochgeladen")
            self._mark_uploaded(qso)
            return "duplicate"

        log.info("HRDLog.net: logged %s (record #%d)", qso, record_num)
        self._uploaded += 1
        self._set_active(f"{self._uploaded} hochgeladen")
        self._mark_uploaded(qso)
        return "ok"
