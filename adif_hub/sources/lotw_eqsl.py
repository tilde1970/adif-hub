"""LoTW and eQSL API sources — fetch confirmed QSOs periodically.

LoTW:  HTTPS query to lotw.arrl.org/lotwuser/lotwreport.adi
eQSL:  HTTPS query to www.eqsl.cc/qslcard/DownloadInBox.cfm

The date of the last successful fetch is persisted so that each poll
only requests QSLs confirmed since the previous run.  Once a week, on the
first run and on request (↻) everything since 1970 is fetched, which closes
whatever gap an earlier fetch left.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Poll-time throttle helpers (shared by LoTW and eQSL)
# ---------------------------------------------------------------------------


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

from ..core.adif_parser import AdifParser
from ..core.qso import QSO
from ..core.hub import AdifHub, SourceStatus, _normalize_mode
from ..core.merge_rules import _base_call
from .base import CONFIRM_WINDOW_S, BaseSource

log = logging.getLogger(__name__)

_LOTW_URL = "https://lotw.arrl.org/lotwuser/lotwreport.adi"
_EQSL_URL = "https://www.eqsl.cc/qslcard/DownloadInBox.cfm"
_STATE_DIR = Path.home() / ".local" / "share" / "adif_hub"


_EQSL_BASE = "https://www.eqsl.cc"


def _extract_adi_link(html: str, base_url: str = _EQSL_URL) -> str | None:
    """Extract the .ADI download URL from an eQSL HTML index page.

    eQSL changed their API (Oct 2019 / Oct 2025): DownloadInBox.cfm now
    returns an HTML page listing links to the actual ADIF file instead of
    streaming it directly.  We pick the first href that ends with .adi or
    .ADI (case-insensitive) and resolve it relative to base_url.
    """
    for m in re.finditer(r'href=["\']([^"\']+\.adi)["\']', html, re.IGNORECASE):
        href = m.group(1)
        return urllib.parse.urljoin(base_url, href)
    return None


def _extract_eqsl_message(html: str) -> str | None:
    """Extract the human-readable status text eQSL puts in an <H3> tag.

    Used when no .ADI link is found, so the real reason (e.g. wrong
    credentials, no new QSLs) ends up in the log instead of a guess.
    """
    m = re.search(r"<H3>(.*?)</H3>", html, re.IGNORECASE | re.DOTALL)
    if not m:
        return None
    text = re.sub(r"<[^>]+>", " ", m.group(1))
    return re.sub(r"\s+", " ", text).strip() or None


_EPOCH_DATE = "1970-01-01"
_FULL_INTERVAL_H = 7 * 24
_ADIF_HEADER_END = re.compile(r"<eoh>", re.IGNORECASE)


def _load_since(state_file: Path) -> str:
    """Return the saved since-date, or the very beginning on first run."""
    try:
        return state_file.read_text().strip() or _EPOCH_DATE
    except OSError:
        return _EPOCH_DATE


def _save_since(state_file: Path, day: str) -> None:
    """Persist *day* (the UTC date of the fetch) as the new since-date."""
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(day)
    except OSError:
        log.warning("Could not save state file %s", state_file)


class _ConfirmationSource(BaseSource):
    """Decides between "only what is new" and "everything"."""

    remote = True
    _force_full = False
    _state_file: Path
    _full_file: Path        # Unix time of the last complete fetch

    def fetch_now(self) -> None:
        """↻: fetch everything, now."""
        if self._active:
            self._force_full = True
        super().fetch_now()

    def _begin_fetch(self) -> tuple[str, bool]:
        """(since-date, is it a complete fetch)"""
        full = (self._force_full
                or _poll_wait_seconds(self._full_file, _FULL_INTERVAL_H) == 0)
        self._force_full = False
        return (_EPOCH_DATE if full else _load_since(self._state_file)), full

    def _fetch_done(self, full: bool) -> None:
        """Remember the fetch once its QSOs are stored."""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        def save() -> None:
            _save_since(self._state_file, today)
            if full:
                _save_poll_time(self._full_file)
            _save_poll_time(self._poll_file)

        self.hub.after_stored(save)


class LotwSource(_ConfirmationSource):
    """Periodically fetches confirmed QSLs from LoTW."""

    def __init__(self, hub: AdifHub,
                 username: str,
                 password: str,
                 poll_hours: float = 6.0) -> None:
        super().__init__(hub, "lotw")
        self.username = username
        self.password = password
        self.poll_hours = poll_hours
        self._state_file = _STATE_DIR / "lotw_since.txt"
        self._full_file = _STATE_DIR / "lotw_last_full.txt"
        self._poll_file = _STATE_DIR / "lotw_last_poll.txt"
        self._thread: threading.Thread | None = None

    @property
    def label(self) -> str:
        return f"LoTW ({self.username})" if self.username else "LoTW"

    def _start(self) -> None:
        self._thread = threading.Thread(
            target=self._run, name="lotw-poller", daemon=True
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
            log.info("LoTW: nächster Abruf in %d Min. (Drosselung)", mins)
            self._set_status(SourceStatus.THROTTLED,
                             f"Nächster Abruf in {mins} Min.")
            if self._interruptible_wait(wait_s):
                return
        while self._active:
            self._fetch()
            self._interruptible_wait(self.poll_hours * 3600)

    def _align_own_call(self, qso: QSO) -> None:
        """Merge with the stored QSO although the log and LoTW differ in
        "/P" and the like: that is one contact, not two.

        Another base call (old callsign, club station) stays a contact of
        its own.
        """
        own = qso.station_callsign
        self._align_to_known(qso)
        _normalize_mode(qso)
        if not own or self.hub.store.find_existing(
                qso, window_s=CONFIRM_WINDOW_S) is not None:
            return
        qso.station_callsign = ""
        known = self.hub.store.find_existing(qso, window_s=CONFIRM_WINDOW_S)
        if known is not None and (
                _base_call(known.station_callsign) == _base_call(own)):
            qso.qso_date, qso.time_on = known.qso_date, known.time_on
        else:
            qso.station_callsign = own

    def _fetch(self) -> None:
        self._set_status(SourceStatus.CONNECTING, "Rufe ab…")
        since, full = self._begin_fetch()
        params = {
            "login": self.username,
            "password": self.password,
            "qso_query": "1",
            "qso_qsl": "yes",           # confirmations, not the uploads
            "qso_qslsince": since,
            "qso_withown": "yes",       # adds STATION_CALLSIGN
            "qso_mydetail": "yes",
            "qso_qsldetail": "yes",
        }
        url = _LOTW_URL + "?" + urllib.parse.urlencode(params)
        try:
            with urllib.request.urlopen(url, timeout=600 if full else 180) as resp:
                data = resp.read().decode("utf-8", errors="replace")
            # a wrong password or a disturbance is answered with an HTML page
            if not _ADIF_HEADER_END.search(data):
                log.warning("LoTW: keine ADIF-Antwort: %s",
                            data.strip()[:300].replace("\n", " "))
                self._set_error("LoTW liefert keine Daten – Benutzername und "
                                "Passwort prüfen")
                return
            count = 0
            for qso in AdifParser.stream_string(data, source="LoTW"):
                if not qso.call:
                    log.debug("LoTW: skipping record without callsign (malformed)")
                    continue
                qso.lotw_qsl_rcvd = "Y"
                # In LoTW's report QSLRDATE is the date of the LoTW confirmation.
                qso.lotw_qslrdate = qso.lotw_qslrdate or qso.qsl_rdate
                qso.qsl_rdate = qso.qsl_sdate = ""
                # LoTW ADIF often includes QSL_RCVD/QSL_SENT referring to the
                # LoTW confirmation itself, not a paper QSL.  Clear them so
                # they don't contaminate the generic paper-QSL fields in the store.
                qso.qsl_rcvd = ""
                qso.qsl_sent = ""
                qso._live = False   # history: nothing to upload
                self._align_own_call(qso)
                self.hub.post(qso)
                count += 1
            log.info("LoTW: %d QSLs abgerufen (seit %s)", count, since)
            self._fetch_done(full)
            self._set_active()
        except Exception as exc:
            log.exception("LoTW fetch error")
            self._set_error(str(exc))


def _eqsl_confirmation(qso: QSO, known: QSO) -> QSO:
    """Reduce an eQSL inbox record to what it says about *our* QSO.

    The record is written from the other station's side, so its reports and
    QSL fields must not be taken over as ours.
    """
    return QSO(
        _live=False,
        call=qso.call, band=qso.band, mode=qso.mode, submode=qso.submode,
        qso_date=known.qso_date, time_on=known.time_on,
        station_callsign=known.station_callsign,
        sat_name=known.sat_name, prop_mode=known.prop_mode,
        eqsl_qsl_rcvd="Y",
        eqsl_qslrdate=qso.eqsl_qslrdate or qso.qsl_rdate,
        eqsl_ag=qso.eqsl_ag,
        qslmsg_rcvd=qso.qslmsg_rcvd or qso.qslmsg,
        rst_rcvd="" if known.rst_rcvd else qso.rst_sent,
        _source=qso._source,
    )


class EqslSource(_ConfirmationSource):
    """Periodically fetches incoming QSLs from eQSL.cc."""

    def __init__(self, hub: AdifHub,
                 username: str,
                 password: str,
                 poll_hours: float = 6.0) -> None:
        super().__init__(hub, "eqsl")
        self.username = username
        self.password = password
        self.poll_hours = poll_hours
        self._state_file = _STATE_DIR / "eqsl_since.txt"
        self._full_file = _STATE_DIR / "eqsl_last_full.txt"
        self._poll_file = _STATE_DIR / "eqsl_last_poll.txt"
        self._thread: threading.Thread | None = None

    @property
    def label(self) -> str:
        return f"eQSL ({self.username})" if self.username else "eQSL"

    def _start(self) -> None:
        self._thread = threading.Thread(
            target=self._run, name="eqsl-poller", daemon=True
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
            log.info("eQSL: nächster Abruf in %d Min. (Drosselung)", mins)
            self._set_status(SourceStatus.THROTTLED,
                             f"Nächster Abruf in {mins} Min.")
            if self._interruptible_wait(wait_s):
                return
        while self._active:
            self._fetch()
            self._interruptible_wait(self.poll_hours * 3600)

    def _fetch(self) -> None:
        self._set_status(SourceStatus.CONNECTING, "Rufe ab…")
        since, full = self._begin_fetch()
        params = {
            "UserName": self.username,
            "Password": self.password,
            # eQSL's RcvdSince expects YYYYMMDD[HHMM] (no separators) — our
            # since-state is stored as ISO YYYY-MM-DD for readability/LoTW-compat.
            "RcvdSince": since.replace("-", ""),
        }
        url = _EQSL_URL + "?" + urllib.parse.urlencode(params)
        safe_url = _EQSL_URL + "?" + urllib.parse.urlencode({
            **params, "Password": "***"
        })
        log.debug("eQSL: GET %s", safe_url)
        try:
            with urllib.request.urlopen(url, timeout=180 if full else 30) as resp:
                data = resp.read().decode("utf-8", errors="replace")

            stripped = data.strip()
            first_line = stripped.splitlines()[0] if stripped else ""

            # eQSL changed their API: DownloadInBox.cfm now returns an HTML
            # page with a link to the actual .ADI file instead of raw ADIF.
            # Detect this and follow the link automatically.
            if "<html" in stripped[:200].lower() or "<title>" in stripped[:200].lower():
                adif_url = _extract_adi_link(stripped, base_url=url)
                if adif_url:
                    log.debug("eQSL: HTML index detected, following ADI link: %s", adif_url)
                    with urllib.request.urlopen(
                            adif_url, timeout=600 if full else 60) as resp2:
                        data = resp2.read().decode("utf-8", errors="replace")
                    stripped = data.strip()
                else:
                    reason = _extract_eqsl_message(stripped)
                    if reason:
                        log.warning("eQSL: kein .ADI-Link gefunden — Server sagt: %s", reason)
                        self._set_error(reason)
                    else:
                        log.warning(
                            "eQSL: HTML response but no .ADI link found — credentials prüfen. "
                            "Response snippet: %s", stripped[:300].replace("\n", " "))
                        self._set_error("Antwort ohne ADIF-Link – Benutzername und Passwort prüfen")
                    return

            # eQSL returns a plain-text error line when credentials are wrong
            # or no records exist, e.g. "Error - ..."
            if first_line.lower().startswith("error"):
                log.warning("eQSL: Server returned error: %s", first_line)
                self._set_error(first_line)
                return

            if not _ADIF_HEADER_END.search(data):
                log.warning("eQSL: keine ADIF-Antwort: %s",
                            stripped[:300].replace("\n", " "))
                self._set_error("eQSL liefert keine Daten")
                return

            count = 0
            skipped = 0
            for qso in AdifParser.stream_string(data, source="eQSL"):
                if not qso.call:
                    continue
                # Only accept eQSL confirmations for QSOs that already exist
                # from a local source.  eQSL sometimes confirms QSOs that were
                # never actually logged locally (busted calls, wrong band, etc.).
                _normalize_mode(qso)      # as stored: VARA HF, PSK31 …
                known = self.hub.store.find_existing(
                    qso, window_s=CONFIRM_WINDOW_S)
                if known is None:
                    log.debug("eQSL: kein lokales QSO gefunden, überspringe %s %s %s",
                              qso.call, qso.qso_date, qso.band)
                    skipped += 1
                    continue
                self.hub.post(_eqsl_confirmation(qso, known))
                count += 1

            log.info("eQSL: %d QSL(s) abgerufen, %d ohne lokales QSO übersprungen (seit %s)",
                     count, skipped, since)
            self._fetch_done(full)
            self._set_active()
        except Exception as exc:
            log.exception("eQSL fetch error")
            self._set_error(str(exc))
