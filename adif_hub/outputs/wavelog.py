"""Output: upload QSOs to a Wavelog instance via its REST API.

API endpoint: POST {base_url}/index.php/api/qso
Docs: https://docs.wavelog.org/

Initial-sync strategy
---------------------
Wavelog provides no public GET endpoint to list uploaded QSOs.  To avoid
re-uploading the entire log on every restart we maintain a local SQLite
tracking DB (~/.local/share/adif_hub/wavelog_uploaded.db) that records a
key for every QSO successfully acknowledged by Wavelog.

On startup, once all sources have finished their initial bulk-import, we
compute the diff between the hub store and the tracking DB and enqueue only
the missing QSOs.  Live QSOs arriving afterwards go straight into the queue
(and are skipped if the key is already tracked).
"""

from __future__ import annotations

import copy
import json
import logging
import queue
import re
import sqlite3
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.adif_modes import tracking_mode
from ..core.qso import QSO
from ..core.merge_rules import _source_tier
from ..core.station import Site, describe, select_site
from .base import REJECTED, BaseOutput

log = logging.getLogger(__name__)

# Fallback wait time if a 429 response contains no parsable "Try again in N"
_DEFAULT_RATE_LIMIT_WAIT = 60  # seconds

# Adaptive throttle: on 500 errors the delay is multiplied by this factor
# (up to _MAX_UPLOAD_DELAY), then halved again after each successful upload.
_THROTTLE_FACTOR   = 3.0
_MAX_UPLOAD_DELAY  = 10.0  # seconds

# Extra-dict field filters: Wavelog's PHP crashes (HTTP 500) on fields it
# doesn't know.  QLog (and other loggers) write non-standard fields into the
# ADIF that ADIF Hub stores in qso.extra and would otherwise forward verbatim.
#
# Rule 1: drop any field whose lowercased name ends with one of these suffixes.
_WL_BLOCKED_SUFFIXES: tuple[str, ...] = (
    "_qso_upload_status",   # CLUBLOG_, HRDLOG_, QRZCOM_, … → internal only
    "_intl",                # ADDRESS_INTL, NAME_INTL, MY_CITY_INTL, …
)
# Rule 2: drop these exact field names (lowercased).
_WL_BLOCKED_FIELDS: frozenset[str] = frozenset({
    "dcl_qsl_sent",
    "dcl_qsl_rcvd",
    "my_darc_dok",
    "swl",
    "qso_complete",
    "a_index",
    "sfi",
})

_STATE_DIR = Path.home() / ".local" / "share" / "adif_hub"


def _make_ssl_context(verify: bool) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if not verify:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _parse_retry_after(text: str) -> int:
    """Extract seconds from a '…Try again in N seconds…' message."""
    m = re.search(r"(\d+)\s+second", text, re.IGNORECASE)
    return int(m.group(1)) if m else _DEFAULT_RATE_LIMIT_WAIT


def _qso_key(qso: QSO) -> str:
    """Stable string key identifying a QSO for deduplication.

    Normalises time/date regardless of whether they are stored as Python
    date/time objects (store QSOs) or plain strings (ADIF-parsed QSOs).
    """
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
    mode = tracking_mode(str(qso.mode or "").strip()).upper()
    return "|".join([call, date_str, time_str, band, mode])


class _SitesUnreadable(Exception):
    pass


class WavelogOutput(BaseOutput):
    """Posts each incoming QSO to a Wavelog REST API."""

    remote: bool = True

    def __init__(self,
                 hub: AdifHub,
                 base_url: str,
                 api_key: str,
                 station_profile_id: int = 1,
                 verify_ssl: bool = True,
                 timeout: float = 15.0,
                 upload_delay: float = 1.0) -> None:
        super().__init__(hub, "wavelog")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.station_profile_id = station_profile_id
        self.verify_ssl = verify_ssl
        self.timeout = timeout
        self._upload_delay = upload_delay   # base delay; adapts on 500 errors

        self._queue: queue.Queue[QSO] = queue.Queue()
        self._uploaded = 0
        self._track_lock = threading.Lock()
        self._track_conn = self._open_tracking_db()
        self._queued: set[str] = set()
        self._sites: list[Site] = []   # station profiles of the account
        self._sync_scheduled = False   # becomes True once on_loading_complete is registered

        self._set_status(SourceStatus.ACTIVE,
                         self.base_url.replace("https://", "").replace("http://", ""))

        self._thread = threading.Thread(
            target=self._worker, name="wavelog-uploader", daemon=True
        )
        self._thread.start()

        # Initial diff-sync is deliberately NOT registered here.
        # It is registered by set_enabled(True) — called by the GUI after it has
        # applied the saved enabled/disabled state — so a user-disabled Wavelog
        # output never starts syncing in the background.
        # In headless mode main.py calls set_enabled(True) explicitly.

    # ------------------------------------------------------------------
    # Tracking DB
    # ------------------------------------------------------------------

    def _open_tracking_db(self) -> sqlite3.Connection:
        _STATE_DIR.mkdir(parents=True, exist_ok=True)
        db_path = _STATE_DIR / "wavelog_uploaded.db"
        conn = sqlite3.connect(str(db_path), check_same_thread=False)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS uploaded (key TEXT PRIMARY KEY)"
        )
        had_meta = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone()
        conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY)")
        # Tracking DBs from older versions with entries count as baselined.
        if not had_meta and conn.execute(
                "SELECT 1 FROM uploaded LIMIT 1").fetchone():
            conn.execute("INSERT OR IGNORE INTO meta VALUES ('baseline')")
        conn.commit()
        return conn

    _key = staticmethod(_qso_key)

    def _enqueue(self, qso: QSO) -> None:
        """Queue once — catch-up and initial sync may both report a QSO."""
        key = _qso_key(qso)
        if key not in self._queued:
            self._queued.add(key)
            self._queue.put(qso)

    def _is_uploaded(self, qso: QSO) -> bool:
        keys = [_qso_key(qso)]
        if qso.submode:
            # tracked by an older version, which kept e.g. PSK31 as the mode
            old = copy.copy(qso)
            old.mode = qso.submode
            keys.append(_qso_key(old))
        with self._track_lock:
            return any(self._track_conn.execute(
                "SELECT 1 FROM uploaded WHERE key = ?", (key,)
            ).fetchone() for key in keys)

    def _mark_uploaded(self, qso: QSO) -> None:
        key = _qso_key(qso)
        with self._track_lock:
            self._track_conn.execute(
                "INSERT OR IGNORE INTO uploaded (key) VALUES (?)", (key,)
            )
            self._track_conn.commit()
        # Feed upload status back into the store so the table column turns green.
        self.hub.post_status(qso, {"wavelog_qso_upload_status": "Y"})

    def _has_baseline(self) -> bool:
        """True once the user established what Wavelog already contains.

        Entries from single live uploads deliberately do not count.
        """
        with self._track_lock:
            return self._track_conn.execute(
                "SELECT 1 FROM meta WHERE key='baseline'").fetchone() is not None

    def _set_baseline(self) -> None:
        with self._track_lock:
            self._track_conn.execute(
                "INSERT OR IGNORE INTO meta VALUES ('baseline')")
            self._track_conn.commit()

    # ------------------------------------------------------------------
    # Station profiles
    # ------------------------------------------------------------------

    def _fetch_sites(self) -> list[Site] | None:
        """The profiles, [] if Wavelog offers none, None if not readable now."""
        url = f"{self.base_url}/index.php/api/station_info/{self.api_key}"
        try:
            with urllib.request.urlopen(
                    url, timeout=self.timeout,
                    context=_make_ssl_context(self.verify_ssl)) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return [Site(str(p["station_id"]),
                         p.get("station_callsign") or "",
                         p.get("station_gridsquare") or "") for p in data]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            log.warning("Wavelog station profiles not readable: %s",
                        str(exc).replace(self.api_key or "\0", "***"))
            # an old Wavelog without this function
            if getattr(exc, "code", None) == 404:
                return []
            return None

    def _station_for(self, qso: QSO) -> str | None:
        """Station profile for *qso*, None if the account has no fitting one.

        Raises _SitesUnreadable if that cannot be told at the moment.
        """
        configured = str(self.station_profile_id)
        fetched = not self._sites
        if fetched:
            self._sites = self._fetch_sites()
        station = (None if self._sites is None
                   else select_site(qso, self._sites, configured))
        if station is None and not fetched:
            self._sites = self._fetch_sites()     # a profile may be new
            station = (None if self._sites is None
                       else select_site(qso, self._sites, configured))
        if self._sites is None:
            self._sites = []
            if qso.station_callsign or qso.my_gridsquare:
                raise _SitesUnreadable
            return configured           # nothing that could differ
        return station

    def retry(self, keys: set[str] | None = None) -> None:
        self._sites = []            # the user may have edited the profiles
        super().retry(keys)

    # ------------------------------------------------------------------
    # Properties / label
    # ------------------------------------------------------------------

    def set_enabled(self, enabled: bool) -> None:
        super().set_enabled(enabled)  # drains queue + sets INACTIVE status
        if not enabled:
            self._queued.clear()
        if enabled:
            self._set_active(f"{self._uploaded} hochgeladen")
            if not self._sync_scheduled:
                self._sync_scheduled = True
                # Register the diff-sync callback now that we know the output is
                # actually active.  If sources are already loading the callback
                # waits; if none are loading it fires on the next end_loading or,
                # when no sources ever call begin_loading, immediately.
                self.hub.on_loading_complete(self._schedule_initial_sync)

    @property
    def label(self) -> str:
        host = self.base_url.replace("https://", "").replace("http://", "")
        return f"Wavelog ({host})"

    # ------------------------------------------------------------------
    # Initial diff-sync
    # ------------------------------------------------------------------

    def _schedule_initial_sync(self, force: bool = False) -> None:
        """Run after all sources have finished loading.

        If the tracking DB is empty (first run / DB deleted), we cannot
        know what is already in Wavelog.  A full upload would create
        thousands of duplicates.  Instead we pause and ask the user to
        import a Wavelog ADIF export via Tools → Wavelog ADIF-Baseline.

        Once the tracking DB has entries we compute the diff and upload
        only the QSOs that are missing.

        Pass ``force=True`` to skip the empty-DB safety guard (used after
        an intentional reset via Tools → Wavelog Tracking-DB zurücksetzen).
        """
        try:
            if not self._enabled:
                return
            if not self._has_baseline() and not force:
                store_count = self.hub.store.count()
                if store_count > 0:
                    log.warning(
                        "Wavelog: Tracking-DB leer und %d QSO(s) im Store. "
                        "Bitte ADIF-Export aus Wavelog einspielen "
                        "(Tools → Wavelog ADIF-Baseline einspielen…).",
                        store_count,
                    )
                    self._set_status(
                        SourceStatus.ERROR,
                        "Baseline fehlt — bitte Wavelog ADIF einspielen (Tools-Menü)",
                    )
                    return
                # Store is also empty — nothing to sync yet
                log.info("Wavelog: Store leer, kein Sync nötig")
                self._set_active("Bereit")
                return

            all_qsos = self.hub.store.get_all()
            pending = []
            for qso in all_qsos:
                if not self._is_uploaded(qso):
                    # Contacts known only from online services are not ours
                    # to copy; an explicit reset still uploads everything.
                    if force or _source_tier(qso._source or "") < 3:
                        pending.append(qso)
                elif qso.wavelog_qso_upload_status != "Y":
                    # Known to be in Wavelog, but the store does not say so yet.
                    self.hub.post_status(qso, {"wavelog_qso_upload_status": "Y"})
            if not pending:
                log.info("Wavelog initial sync: alle QSOs bereits hochgeladen")
                self._set_active(f"{self._uploaded} hochgeladen")
                return
            log.info("Wavelog initial sync: %d QSO(s) werden hochgeladen", len(pending))
            self._set_status(SourceStatus.CONNECTING,
                             f"Sync: {len(pending)} QSO(s) ausstehend…")
            for qso in pending:
                self._enqueue(qso)
        except Exception:
            log.exception("Wavelog initial sync error")

    def import_adif_baseline(self, file_path: str | Path) -> int:
        """Mark every QSO in *file_path* (a Wavelog ADIF export) as already
        uploaded.  Returns the number of QSOs marked.

        Call this once from the GUI when the user imports a Wavelog ADIF
        export on first run.  Afterwards ``_schedule_initial_sync`` will
        compute the diff and only upload genuinely missing QSOs.
        """
        from ..core.adif_parser import AdifParser
        from pathlib import Path as _Path
        count = 0
        keys: list[str] = []
        for qso in AdifParser.stream_file(_Path(file_path)):
            if qso.call:
                keys.append(_qso_key(qso))
                count += 1
        if keys:
            with self._track_lock:
                # Clear first so stale keys from previous format don't linger.
                self._track_conn.execute("DELETE FROM uploaded")
                self._track_conn.executemany(
                    "INSERT OR IGNORE INTO uploaded (key) VALUES (?)",
                    [(k,) for k in keys],
                )
                self._track_conn.commit()
            self._set_baseline()
        log.info("Wavelog baseline: %d QSOs aus %s markiert", count, file_path)
        # Update wavelog_qso_upload_status = "Y" in the hub store for every
        # QSO whose key is in the baseline so the table column turns green.
        if keys:
            key_set = set(keys)
            for qso in self.hub.store.get_all():
                if _qso_key(qso) in key_set:
                    self.hub.post_status(qso, {"wavelog_qso_upload_status": "Y"})
        # Trigger diff-sync (uploads only QSOs missing from the baseline).
        threading.Thread(
            target=self._schedule_initial_sync,
            name="wavelog-initial-sync",
            daemon=True,
        ).start()
        return count

    def reset_tracking_db(self) -> None:
        """Clear the upload tracking DB so that all QSOs are re-uploaded.

        Call this after manually deleting all QSOs in the Wavelog web UI.
        Triggers a full re-upload immediately if the output is currently enabled.
        """
        with self._track_lock:
            self._track_conn.execute("DELETE FROM uploaded")
            self._track_conn.commit()
        self._uploaded = 0
        self._set_baseline()   # an explicit reset means: upload everything
        log.info("Wavelog: Tracking-DB zurückgesetzt — vollständiger Re-Upload ausgelöst")
        # Reset wavelog_qso_upload_status for all QSOs in the store to blank
        # so the table columns no longer show green for "already uploaded".
        for qso in self.hub.store.get_all():
            if qso.wavelog_qso_upload_status == "Y":
                self.hub.post_status(qso, {"wavelog_qso_upload_status": ""})
        if self._enabled:
            threading.Thread(
                target=self._schedule_initial_sync,
                args=(True,),   # force=True: skip the empty-DB safety guard
                name="wavelog-reset-sync",
                daemon=True,
            ).start()

    # ------------------------------------------------------------------
    # Public handle (called by hub for every dispatched QSO)
    # ------------------------------------------------------------------

    def handle(self, qso: QSO) -> None:
        if not (qso._live or qso._catchup):
            return
        if self._is_uploaded(qso):
            log.debug("Wavelog: already uploaded, skipping: %s", qso)
            return
        self._enqueue(qso)

    # ------------------------------------------------------------------
    # Upload worker
    # ------------------------------------------------------------------

    def _worker(self) -> None:
        current_delay = self._upload_delay
        while True:
            qso = self._queue.get()
            self._queued.discard(_qso_key(qso))
            if not self._enabled:
                continue   # dropped — queue was drained but race; discard
            if self._blocked(qso):
                continue
            try:
                station = self._station_for(qso)
            except _SitesUnreadable:
                self._set_error("Wavelog-Stationsprofile nicht abrufbar — "
                                "nicht gesendet, bitte erneut versuchen")
                self._note_failure(qso)
                time.sleep(current_delay)
                continue
            if station is None:
                reason = (f"{REJECTED}Kein Wavelog-Stationsprofil für "
                          f"{describe(qso)} — in Wavelog anlegen, dann erneut "
                          "versuchen")
                log.warning("Wavelog: %s — %s", qso.call, reason)
                self._set_error(reason)
                self._note_failure(qso)
                continue
            retries = 0
            while True:
                result = self._post(qso, station)
                if result == "rate_limited":
                    # _post already slept; retry the same QSO
                    continue
                if result == "server_error" and retries < 3:
                    retries += 1
                    wait = (5, 15, 30)[retries - 1]
                    log.warning(
                        "Wavelog: HTTP 500 für %s — Retry %d/3 in %d s…",
                        qso.call, retries, wait,
                    )
                    time.sleep(wait)
                    continue
                if result in ("ok", "duplicate"):
                    self._note_success(qso)
                    self._mark_uploaded(qso)
                    # Gradually recover toward the base delay after successes
                    current_delay = max(self._upload_delay,
                                        current_delay / _THROTTLE_FACTOR)
                elif result == "server_error":
                    # Still failing after retries → slow down for next QSOs
                    current_delay = min(current_delay * _THROTTLE_FACTOR,
                                        _MAX_UPLOAD_DELAY)
                    log.error(
                        "Wavelog: %s nach 3 Versuchen übersprungen — "
                        "Upload-Delay auf %.1f s erhöht",
                        qso.call, current_delay,
                    )
                if result not in ("ok", "duplicate"):
                    self._note_failure(qso)
                time.sleep(current_delay)
                break

    def _post(self, qso: QSO, station: str) -> str:
        """Try to upload one QSO.  Returns 'ok', 'duplicate', 'rate_limited', or 'error'."""
        self._set_status(SourceStatus.CONNECTING, "Sende…")
        # Strip internal tracking fields and non-standard extras before
        # sending — Wavelog's PHP crashes (HTTP 500) on unknown ADIF fields.
        from copy import copy as _copy
        send_qso = _copy(qso)
        send_qso.wavelog_qso_upload_status = ""
        # Filter extra fields by suffix and exact-name blocklists.
        send_qso.extra = {
            k: v for k, v in (qso.extra or {}).items()
            if not any(k.lower().endswith(s) for s in _WL_BLOCKED_SUFFIXES)
            and k.lower() not in _WL_BLOCKED_FIELDS
        }
        adif_string = AdifWriter.record(send_qso).strip()
        log.debug("Wavelog ADIF für %s: %s", qso.call, adif_string)
        self._last_adif = adif_string   # kept for error reporting
        payload = json.dumps({
            "key": self.api_key,
            "station_profile_id": station,
            "type": "adif",
            "string": adif_string,
        }).encode("utf-8")

        url = f"{self.base_url}/index.php/api/qso"
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        ctx = _make_ssl_context(self.verify_ssl)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout,
                                        context=ctx) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                http_status = resp.status
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            http_status = exc.code
        except ssl.SSLError as exc:
            log.error("Wavelog SSL error: %s", exc)
            self._set_error(f"SSL: {exc}")
            return "error"
        except OSError as exc:
            log.error("Wavelog connection error: %s", exc)
            self._set_error(str(exc))
            return "error"

        return self._handle_response(http_status, body, qso)

    def _handle_response(self, http_status: int, body: str, qso: QSO) -> str:
        try:
            data = json.loads(body)
            status_str = str(data.get("status", "")).lower()
        except (json.JSONDecodeError, AttributeError):
            data = {}
            status_str = ""

        # ── 429 Rate limit ────────────────────────────────────────────────────
        if http_status == 429:
            wait = _parse_retry_after(body)
            log.warning("Wavelog rate-limited — waiting %d s before retry", wait)
            self._set_status(SourceStatus.CONNECTING,
                             f"Dienst bremst, warte {wait} s…")
            time.sleep(wait)
            return "rate_limited"

        # ── 200/201 success ───────────────────────────────────────────────────
        # Wavelog always names a status; without one something else answered
        # (a login page, a proxy) and nothing was logged
        if http_status in (200, 201) and not status_str:
            log.error("Wavelog: unerwartete Antwort für %s: %s", qso.call, body[:200])
            self._set_error("Antwort ist nicht von Wavelog — Adresse prüfen")
            return "error"
        if http_status in (200, 201) and status_str not in ("failed", "error", "abort"):
            self._uploaded += 1
            if status_str == "duplicate":
                log.debug("Wavelog: duplicate skipped: %s", qso)
            else:
                log.info("Wavelog: logged %s", qso)
            self._set_active(f"{self._uploaded} hochgeladen")
            return "ok"

        # ── 400 / 500 / other errors ──────────────────────────────────────────
        messages = data.get("messages", [])
        reason = (
            data.get("reason")
            or data.get("message")
            or "; ".join(m for m in messages if m)
            or body[:200]
            or "(leere Antwort)"
        )

        # Wavelog returns 400 for duplicates in some versions — mark as done
        if http_status == 400 and "duplicate" in reason.lower():
            log.debug("Wavelog: duplicate skipped (HTTP 400): %s", reason.strip())
            self._set_active(f"{self._uploaded} hochgeladen")
            return "duplicate"

        # 500 = transient server error → worker will retry
        if http_status == 500:
            log.warning("Wavelog HTTP 500 für %s: %s\n  ADIF: %s",
                        qso.call, reason,
                        getattr(self, "_last_adif", "?"))
            self._set_status(SourceStatus.CONNECTING, "HTTP 500 — neuer Versuch…")
            return "server_error"

        log.error("Wavelog upload failed (HTTP %d) für %s: %s",
                  http_status, qso.call, reason)
        self._set_error(f"HTTP {http_status}: {reason[:100]}")
        return "error"
