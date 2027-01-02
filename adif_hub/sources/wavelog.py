"""Wavelog source — fetches QSOs from a Wavelog instance via its REST API.

API endpoint: POST {base_url}/index.php/api/get_contacts_adif
Docs: https://docs.wavelog.org/developer/api/

Uses ``fetchfromid`` for incremental pagination.  The ``lastfetchedid``
from the previous response becomes the next ``fetchfromid``.  The last
seen ID is persisted so each poll only pulls new/updated records.

This is useful when Wavelog itself uploads QSOs to LoTW / eQSL / QRZ:
the exported ADIF includes the upload-status fields
(LOTW_QSL_SENT, EQSL_QSL_SENT, QRZCOM_QSO_UPLOAD_STATUS, …) that the
hub store will merge into the local QSOs via ``_ALWAYS_UPDATE``.
"""

from __future__ import annotations

import json
import logging
from functools import partial
import ssl
import threading
import time as _time
import urllib.error
import urllib.request
from pathlib import Path

from ..core.adif_parser import AdifParser
from ..core.hub import AdifHub, SourceStatus, _normalize_mode
from ..core.qso import QSO
from ..core.merge_rules import status_upgrades
from .base import BaseSource

log = logging.getLogger(__name__)

_STATE_DIR = Path.home() / ".local" / "share" / "adif_hub"
_MAX_PAGES = 200   # safety cap against runaway loops


def _poll_wait_seconds(poll_file: Path, poll_hours: float) -> float:
    """Return seconds to wait before the next poll. 0 if overdue."""
    try:
        ts = float(poll_file.read_text().strip())
        elapsed = _time.time() - ts
        remaining = poll_hours * 3600 - elapsed
        return max(0.0, remaining)
    except (OSError, ValueError):
        return 0.0


def _save_poll_time(poll_file: Path) -> None:
    """Persist current Unix time as the last-poll timestamp."""
    try:
        poll_file.parent.mkdir(parents=True, exist_ok=True)
        poll_file.write_text(str(_time.time()))
    except OSError:
        log.warning("Could not save poll time to %s", poll_file)


def _make_ssl_context(verify: bool) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if not verify:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


class WavelogSource(BaseSource):
    """Polls a Wavelog instance for new/updated QSOs and their upload status."""

    remote = True

    def __init__(self, hub: AdifHub,
                 base_url: str,
                 api_key: str,
                 station_id: int = 1,
                 verify_ssl: bool = True,
                 poll_hours: float = 6.0,
                 timeout: float = 30.0) -> None:
        super().__init__(hub, "wavelog")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.station_id = station_id
        self.verify_ssl = verify_ssl
        self.poll_hours = poll_hours
        self.timeout = timeout
        self._thread: threading.Thread | None = None
        self._state_path = _STATE_DIR / "wavelog_last_fetchid.txt"
        self._poll_file = _STATE_DIR / "wavelog_source_last_poll.txt"
        self._last_fetchid: int = 0

    @property
    def label(self) -> str:
        host = self.base_url.replace("https://", "").replace("http://", "")
        return f"Wavelog ({host})" if host else "Wavelog"

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def _start(self) -> None:
        self._load_state()
        self._thread = threading.Thread(
            target=self._run, name="wavelog-source", daemon=True
        )
        self._thread.start()

    def _stop(self) -> None:
        if self._thread:
            self._thread.join(timeout=2)

    # ------------------------------------------------------------------
    # State persistence
    # ------------------------------------------------------------------

    def _load_state(self) -> None:
        try:
            if self._state_path.exists():
                self._last_fetchid = int(self._state_path.read_text().strip())
                log.debug("Wavelog source: state loaded, last_fetchid=%d",
                          self._last_fetchid)
        except Exception:
            pass

    def _save_state(self, fetchid: int) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._state_path.write_text(str(fetchid))
        except Exception as exc:
            log.warning("Wavelog source: state save failed: %s", exc)

    # ------------------------------------------------------------------
    # Fetch
    # ------------------------------------------------------------------

    def _export(self, fetchfromid: int) -> tuple[int, int, str]:
        """Ask for one page. Returns (count, new_lastfetchedid, adif)."""
        url = f"{self.base_url}/index.php/api/get_contacts_adif"
        payload = json.dumps({
            "key": self.api_key,
            "station_id": str(self.station_id),
            "fetchfromid": fetchfromid,
        }).encode("utf-8")

        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json",
                     "Accept": "application/json"},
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

        if http_status in (401, 403):
            raise PermissionError(
                f"Wavelog: Authentifizierung fehlgeschlagen (HTTP {http_status})"
            )
        if http_status >= 400:
            raise RuntimeError(
                f"Wavelog HTTP {http_status}: {body[:200]}"
            )

        try:
            data = json.loads(body)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Wavelog: ungültige JSON-Antwort: {exc}") from exc

        exported = int(data.get("exported_qsos") or 0)
        new_last = int(data.get("lastfetchedid") or fetchfromid)
        adif_data = data.get("adif") or ""

        return exported, new_last, adif_data

    def _fetch_page(self, fetchfromid: int) -> tuple[int, int]:
        """Fetch one page. Returns (qso_count, new_lastfetchedid)."""
        exported, new_last, adif_data = self._export(fetchfromid)
        if exported == 0 or not adif_data:
            return 0, new_last

        count = 0
        for qso in AdifParser.stream_string(adif_data, source="Wavelog"):
            qso._live = False
            qso.wavelog_qso_upload_status = "Y"   # it came from there
            self.hub.post(qso)
            count += 1
        return count, new_last

    def _fetch_all_new(self) -> int:
        """Page through all new records; return total fetched."""
        total = 0
        cursor = self._last_fetchid
        for _ in range(_MAX_PAGES):
            if not self._active:
                break
            n, new_cursor = self._fetch_page(cursor)
            total += n
            if new_cursor > self._last_fetchid:
                self._last_fetchid = new_cursor
                self.hub.after_stored(partial(self._save_state, new_cursor))
            if n == 0 or new_cursor <= cursor:
                break   # nothing new / cursor didn't advance → done
            cursor = new_cursor
        return total

    # ------------------------------------------------------------------
    # Status of what was fetched earlier
    # ------------------------------------------------------------------

    def _refresh_status(self) -> int:
        """Take over "sent" and "confirmed" for contacts fetched earlier.

        Wavelog uploads to LoTW & Co. some time after a contact was logged,
        and fetchfromid never delivers that contact again: read the whole log.
        """
        known: dict[tuple, list[QSO]] = {}
        for q in self.hub.store.get_all():
            known.setdefault(self._contact_key(q), []).append(q)
        posted, cursor = 0, 0
        for _ in range(_MAX_PAGES):
            if not self._active:
                break
            exported, new_cursor, adif_data = self._export(cursor)
            if exported == 0 or not adif_data or new_cursor <= cursor:
                break
            for qso in AdifParser.stream_string(adif_data, source="Wavelog"):
                _normalize_mode(qso)
                # only what would change something goes to the hub
                near = [q for q in known.get(self._contact_key(qso), ())
                        if q.mode.upper() == qso.mode.upper()
                        and self._seconds_apart(q, qso) <= self.hub.store.time_window_s]
                if near and status_upgrades(
                        min(near, key=lambda q: self._seconds_apart(q, qso)), qso):
                    self.hub.post_status_upgrade(qso)
                    posted += 1
            cursor = new_cursor
        return posted

    @staticmethod
    def _seconds_apart(a: QSO, b: QSO) -> float:
        if not (a.time_on and b.time_on):
            return 0
        return abs((a.datetime_on - b.datetime_on).total_seconds())

    @staticmethod
    def _contact_key(qso: QSO) -> tuple:
        """Coarse match; the store decides which record it really is."""
        return (max(qso.call.upper().split("/"), key=len), qso.qso_date,
                qso.band.lower())

    # ------------------------------------------------------------------
    # Poll loop
    # ------------------------------------------------------------------

    def _run(self) -> None:
        if not self._wait_loading_complete():
            return
        wait_s = _poll_wait_seconds(self._poll_file, self.poll_hours)
        if wait_s > 0:
            mins = int(wait_s / 60)
            log.info("Wavelog source: nächster Abruf in %d Min. (Drosselung)",
                     mins)
            self._set_status(SourceStatus.THROTTLED,
                             f"Nächster Abruf in {mins} Min.")
            if self._interruptible_wait(wait_s):
                return
        self._set_status(SourceStatus.CONNECTING, "Verbinde mit Wavelog…")
        first_run = True
        while self._active:
            try:
                if first_run:
                    self._begin_loading()
                try:
                    total = self._fetch_all_new()
                finally:
                    if first_run:
                        self._end_loading()
                        first_run = False
                if total:
                    log.info("Wavelog source: %d QSO(s) abgerufen", total)
                updates = self._refresh_status()
                if updates:
                    log.info("Wavelog source: Status-Abgleich, %d QSO(s) "
                             "mit neuem Upload-/QSL-Status", updates)
                _save_poll_time(self._poll_file)
                self._set_status(SourceStatus.ACTIVE,
                                 f"Zuletzt: {total} QSO(s)")
            except PermissionError as exc:
                if first_run:
                    self._end_loading()
                    first_run = False
                self._set_error(str(exc))
                return          # no point retrying with wrong key
            except Exception as exc:
                log.exception("Wavelog source fetch error")
                self._set_error(str(exc))

            # Sleep until next poll (wakes immediately on stop() or fetch_now())
            self._interruptible_wait(self.poll_hours * 3600)