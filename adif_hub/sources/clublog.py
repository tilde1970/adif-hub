"""ClubLog source — fetch uploaded QSOs from Club Log to sync upload status.

Uses the Club Log *loadedsince* API endpoint which returns an ADIF file of
every QSO that was uploaded to Club Log on or after a given datetime.

For each returned QSO the source sets ``clublog_qso_upload_status = "Y"`` and
posts it to the hub so that the store can merge the flag into the matching
record.  The since-datetime advances after every successful fetch so that
only new uploads are checked on subsequent polls.
"""

from __future__ import annotations

import logging
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..core.adif_parser import AdifParser
from ..core.hub import AdifHub, SourceStatus
from .base import BaseSource

log = logging.getLogger(__name__)

_CLUBLOG_DL_URL = "https://clublog.org/loadedsince.php"
_STATE_DIR = Path.home() / ".local" / "share" / "adif_hub"
_USER_AGENT = "ADIF-Hub/0.1 (github.com/tilde1970/adif-hub)"


def _load_since(state_file: Path, fallback_days: int) -> str:
    """Return the saved since-datetime (YYYYMMDDHHMMSS) or a fallback."""
    try:
        text = state_file.read_text().strip()
        if text and len(text) >= 8:
            return text
    except OSError:
        pass
    dt = datetime.now(timezone.utc) - timedelta(days=fallback_days)
    return dt.strftime("%Y%m%d%H%M%S")


def _save_since(state_file: Path) -> None:
    """Persist current UTC datetime as the new since-datetime."""
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S"))
    except OSError:
        log.warning("Could not save state file %s", state_file)


def _poll_wait_seconds(poll_file: Path, poll_hours: float) -> float:
    """Return seconds to wait before the next poll. 0 if overdue."""
    try:
        ts = float(poll_file.read_text().strip())
        elapsed = time.time() - ts
        remaining = poll_hours * 3600 - elapsed
        return max(0.0, remaining)
    except (OSError, ValueError):
        return 0.0


def _save_poll_time(poll_file: Path) -> None:
    """Persist current Unix time as the last-poll timestamp."""
    try:
        poll_file.parent.mkdir(parents=True, exist_ok=True)
        poll_file.write_text(str(time.time()))
    except OSError:
        log.warning("Could not save poll time to %s", poll_file)


class ClublogSource(BaseSource):
    """Periodically fetches uploaded QSOs from Club Log.

    Sets ``clublog_qso_upload_status = 'Y'`` on matching store records so
    users can see which QSOs have been successfully uploaded.
    """

    remote = True

    def __init__(self, hub: AdifHub,
                 api_key: str,
                 email: str,
                 password: str,
                 callsign: str,
                 since_days: int = 30,
                 poll_hours: float = 6.0) -> None:
        super().__init__(hub, "clublog_source")
        self.api_key = api_key
        self.email = email
        self.password = password
        self.callsign = callsign.upper()
        self.since_days = since_days
        self.poll_hours = poll_hours
        self._state_file = _STATE_DIR / "clublog_since.txt"
        self._poll_file = _STATE_DIR / "clublog_last_poll.txt"
        self._thread: threading.Thread | None = None

    @property
    def label(self) -> str:
        cs = f" ({self.callsign})" if self.callsign else ""
        return f"Club Log{cs}"

    def _start(self) -> None:
        self._thread = threading.Thread(
            target=self._run, name="clublog-poller", daemon=True
        )
        self._thread.start()

    def _stop(self) -> None:
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self) -> None:
        if not self._wait_loading_complete():
            return
        wait_s = _poll_wait_seconds(self._poll_file, self.poll_hours)
        if wait_s > 0:
            mins = int(wait_s / 60)
            log.info("ClubLog: nächster Abruf in %d Min. (Drosselung)", mins)
            self._set_status(SourceStatus.INACTIVE,
                             f"Nächster Abruf in {mins} Min.")
            if self._stop_event.wait(wait_s):
                return
        while self._active:
            self._fetch()
            self._stop_event.wait(self.poll_hours * 3600)

    def _fetch(self) -> None:
        self._set_status(SourceStatus.CONNECTING, "Fetching…")
        since = _load_since(self._state_file, self.since_days)

        params = {
            "api":      self.api_key,
            "user":     self.email,
            "password": self.password,
            "call":     self.callsign,
            "date":     since,
        }
        url = _CLUBLOG_DL_URL + "?" + urllib.parse.urlencode(params)
        safe_url = _CLUBLOG_DL_URL + "?" + urllib.parse.urlencode(
            {**params, "password": "***"}
        )
        log.debug("ClubLog: GET %s", safe_url)

        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": _USER_AGENT}
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                http_status = getattr(resp, "status", "?")
                data = resp.read().decode("utf-8", errors="replace")
            log.debug("ClubLog: HTTP %s, %d chars", http_status, len(data))

            stripped = data.strip()
            if not stripped:
                log.info("ClubLog: keine QSOs seit %s", since)
                _save_since(self._state_file)
                self._set_active()
                return

            # Club Log returns a plain error line when credentials are wrong
            first_line = stripped.splitlines()[0].lower()
            if any(w in first_line for w in ("invalid", "error", "denied",
                                              "unauthori", "bad api")):
                log.warning("ClubLog: Fehlerantwort: %s", stripped[:200])
                self._set_error(stripped.splitlines()[0][:100])
                return

            count = 0
            for qso in AdifParser.stream_string(data, source="ClubLog"):
                if not qso.call:
                    log.debug("ClubLog: QSO ohne Rufzeichen übersprungen")
                    continue
                qso.clublog_qso_upload_status = "Y"
                # Don't let Club Log's export overwrite generic QSL fields
                qso.qsl_rcvd = ""
                qso.qsl_sent = ""
                self.hub.post(qso)
                count += 1

            log.info("ClubLog: %d QSOs synchronisiert (seit %s)", count, since)
            _save_since(self._state_file)
            _save_poll_time(self._poll_file)
            self._set_active()

        except Exception as exc:
            log.exception("ClubLog fetch error")
            self._set_error(str(exc))
