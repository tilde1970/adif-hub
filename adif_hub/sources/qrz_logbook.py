"""QRZ.com Logbook source — fetches QSOs via the QRZ Logbook API.

API docs: https://www.qrz.com/docs/logbook/QRZLogbookAPI.html

Uses ACTION=FETCH with AFTERLOGID for incremental pagination.
Requires a QRZ.com logbook API key (QRZ.com account → Logbook → API Key).
"""

from __future__ import annotations

import html
import logging
from functools import partial
import re
import threading
import time as _time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ..core.adif_parser import AdifParser
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseSource

log = logging.getLogger(__name__)

_API_URL = "https://logbook.qrz.com/api"
_USER_AGENT = "ADIF-Hub/0.1 (github.com/tilde1970/adif-hub)"
_MAX_PER_PAGE = 250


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


def _parse_response(body: str) -> dict[str, str]:
    """Parse QRZ API response (name=value pairs joined by "&").

    ADIF arrives with "&lt;"/"&gt;" instead of angle brackets, so only an "&"
    in front of the next upper-case name separates two pairs.  The ADIF is not
    URL-encoded: decoding it would turn a report like "+03" into " 03".
    """
    result: dict[str, str] = {}
    for part in re.split(r"&(?=[A-Z_]+=)", body.strip()):
        if "=" in part:
            k, _, v = part.partition("=")
            k = k.strip()
            v = html.unescape(v) if k == "ADIF" else urllib.parse.unquote_plus(v)
            result[k] = v.strip()
    return result


class QrzLogbookSource(BaseSource):
    """Polls the QRZ.com logbook API for new/confirmed QSOs.

    On first run all QSOs are imported as history (``_live=False``).
    Subsequent polls only fetch records behind the highest LOGID seen.
    """

    remote = True

    def __init__(self, hub: AdifHub,
                 api_key: str,
                 callsign: str = "",
                 poll_hours: float = 6.0) -> None:
        super().__init__(hub, "qrz_logbook")
        self.api_key = api_key
        self.callsign = callsign.upper()
        self.poll_hours = poll_hours
        self._thread: threading.Thread | None = None
        self._state_path = (
            Path.home() / ".local" / "share" / "adif_hub" / "qrz_last_logid.txt"
        )
        self._poll_file = (
            Path.home() / ".local" / "share" / "adif_hub" / "qrz_logbook_last_poll.txt"
        )
        self._last_logid: int = 0

    @property
    def label(self) -> str:
        lbl = f"QRZ.com {self.callsign}" if self.callsign else "QRZ.com Logbook"
        return lbl

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def _start(self) -> None:
        self._load_state()
        self._thread = threading.Thread(
            target=self._run, name="qrz-logbook", daemon=True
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
                self._last_logid = int(self._state_path.read_text().strip())
                log.debug("QRZ.com: state loaded, last_logid=%d", self._last_logid)
        except Exception:
            pass

    def _save_state(self, logid: int) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._state_path.write_text(str(logid))
        except Exception as exc:
            log.warning("QRZ.com: state save failed: %s", exc)

    # ------------------------------------------------------------------
    # Fetch
    # ------------------------------------------------------------------

    def _request_page(self, after_logid: int, extra_option: str = ""
                      ) -> tuple[list[QSO], int]:
        """Fetch one page. Returns (QSOs, cursor for the next page)."""
        option = (f"TYPE:ADIF,MAX:{_MAX_PER_PAGE},AFTERLOGID:{after_logid}"
                  f"{extra_option}")
        params = urllib.parse.urlencode({
            "KEY": self.api_key,
            "ACTION": "FETCH",
            "OPTION": option,
        })
        req = urllib.request.Request(
            _API_URL,
            data=params.encode(),
            method="POST",
            headers={"User-Agent": _USER_AGENT},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
        try:
            body = raw.decode("utf-8")
        except UnicodeDecodeError:
            body = raw.decode("latin-1")

        result = _parse_response(body)
        status = result.get("RESULT", "").upper()

        if status == "AUTH":
            raise PermissionError("QRZ.com: Ungültiger API-Key")

        if status == "FAIL":
            reason = result.get("REASON", "")
            # "no records found" is a normal end-of-pages indicator
            if reason and not ("no record" in reason.lower()
                               or "no match" in reason.lower()):
                raise RuntimeError(f"QRZ.com: {reason}")
            return [], after_logid

        qsos, logids = [], []
        for qso in AdifParser.stream_string(result.get("ADIF", ""),
                                            source="QRZ.com"):
            logid = qso.extra.get("app_qrzlog_logid", "")
            if logid.isdigit():
                logids.append(int(logid))
            qsos.append(qso)

        if not qsos and result.get("COUNT", "0") not in ("", "0"):
            raise RuntimeError("QRZ.com: Antwort nicht lesbar")

        # AFTERLOGID includes the given ID, so continue behind the highest one.
        return qsos, max(logids) + 1 if logids else after_logid

    def _fetch_page(self, after_logid: int) -> tuple[int, int]:
        """Fetch and post one page. Returns (qso_count, next cursor)."""
        qsos, cursor = self._request_page(after_logid)
        for qso in qsos:
            qso._live = False
            self._align_to_known(qso)
            self.hub.post(qso)
        return len(qsos), cursor

    def _fetch_confirmations(self) -> int:
        """Ask for all confirmed records: old ones get confirmed, too, and
        the incremental fetch never sees them again.
        """
        total, cursor = 0, 0
        while self._active:
            qsos, new_cursor = self._request_page(cursor, ",STATUS:CONFIRMED")
            for qso in qsos:
                if qso.qrz_qsl_rcvd == "Y":
                    self._align_to_known(qso)    # times may differ a bit
                    self.hub.post_qrz_confirmation(qso)
                    total += 1
            if len(qsos) < _MAX_PER_PAGE or new_cursor <= cursor:
                break
            cursor = new_cursor
        return total

    def _fetch_all_new(self) -> int:
        """Page through all new records; return total fetched."""
        total = 0
        cursor = self._last_logid
        while self._active:
            n, new_cursor = self._fetch_page(cursor)
            total += n
            if new_cursor > self._last_logid:
                self._last_logid = new_cursor
                self.hub.after_stored(partial(self._save_state, new_cursor))
            if n < _MAX_PER_PAGE:
                break   # last page
            if new_cursor <= cursor:
                break   # no IDs to continue from
            cursor = new_cursor
        return total

    # ------------------------------------------------------------------
    # Poll loop
    # ------------------------------------------------------------------

    def _run(self) -> None:
        if not self._wait_loading_complete():
            return
        # Throttle: skip network fetch if we polled recently
        wait_s = _poll_wait_seconds(self._poll_file, self.poll_hours)
        if wait_s > 0:
            mins = int(wait_s / 60)
            log.info("QRZ.com: nächster Abruf in %d Min. (Drosselung)", mins)
            self._set_status(SourceStatus.THROTTLED,
                             f"Nächster Abruf in {mins} Min.")
            if self._interruptible_wait(wait_s):
                return
        self._set_status(SourceStatus.CONNECTING, "Verbinde mit QRZ.com…")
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
                    log.info("QRZ.com: %d QSO(s) abgerufen", total)
                confirmed = self._fetch_confirmations()
                log.info("QRZ.com: %d bestätigte QSO(s)", confirmed)
                _save_poll_time(self._poll_file)
                self._set_status(SourceStatus.ACTIVE, f"Zuletzt: {total} QSO(s)")
            except PermissionError as exc:
                if first_run:
                    self._end_loading()
                    first_run = False
                self._set_error(str(exc))
                return          # no point retrying with wrong key
            except Exception as exc:
                log.exception("QRZ.com fetch error")
                self._set_error(str(exc))

            # Sleep until next poll (wakes immediately on stop() or fetch_now())
            self._interruptible_wait(self.poll_hours * 3600)
