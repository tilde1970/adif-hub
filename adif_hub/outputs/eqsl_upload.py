"""Output: upload QSOs to eQSL.cc, one at a time.

Interface: https://www.eqsl.cc/qslcard/ImportADIF.txt
The answer is an HTML page with "Result: x out of y records added" and lines
starting with "Warning:" (record not imported) or "Error:" (nothing done).

Off by default: many logbooks (Wavelog, QLog) upload to eQSL themselves.

A rejected login stops all uploads until the settings are changed or the user
retries; other server errors pause them.  A rejected record stays in the
upload overview and is not sent again by itself.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import date

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from ..core.merge_rules import _source_tier
from .base import REJECTED, RETRY_INTERVAL_S, UploadOutput

log = logging.getLogger(__name__)

_API_URL = "https://www.eqsl.cc/qslcard/ImportADIF.cfm"
_USER_AGENT = "ADIF-Hub/0.1 (github.com/tilde1970/adif-hub)"
_HEADER = "<PROGRAMID:8>ADIF Hub<EOH>\n"
_DELAY_S = 1.0
# What eQSL imports; notes, address and e-mail are none of its business.
_FIELDS = ("call", "qso_date", "time_on", "band", "freq", "mode", "submode",
           "rst_sent", "prop_mode", "sat_name", "sat_mode", "qslmsg",
           "gridsquare", "my_gridsquare", "station_callsign")
_OPERATING = ("P", "M", "MM", "AM", "QRP")   # not a callsign of its own
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae",
                          "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def _ascii(text: str) -> str:
    return unicodedata.normalize(
        "NFKD", text.translate(_UMLAUTS)).encode("ascii", "ignore").decode()


def _account_call(call: str) -> str:
    parts = call.upper().split("/")
    while len(parts) > 1 and parts[-1] in _OPERATING:
        parts.pop()
    return "/".join(parts)


def _nickname(setting: str, grid: str) -> str | None:
    """The eQSL QTH nickname for a QSO made from *grid*.

    *setting* is one nickname for everything, or a list by own locator:
    "JO41=Zuhause, JO31=Portabel"; an entry without "=" is for all other
    places.  None: no entry fits.
    """
    if "=" not in setting:
        return setting.strip()
    fallback, found = None, ""
    names = {}
    for entry in setting.split(","):
        place, equals, name = entry.partition("=")
        if equals:
            names[place.strip().upper()] = name.strip()
        elif entry.strip():
            fallback = entry.strip()
    for place in names:
        if grid.upper().startswith(place) and len(place) > len(found):
            found = place
    return names[found] if found else fallback


class EqslUploadOutput(UploadOutput):
    """Posts each new QSO to eQSL.cc."""

    remote: bool = True

    def __init__(self, hub: AdifHub, username: str, password: str,
                 qth_nickname: str = "", timeout: float = 30.0) -> None:
        super().__init__(hub, "eqsl_upload")
        self.username = username
        self.password = password
        self.qth_nickname = qth_nickname
        self.timeout = timeout
        self._uploaded = 0
        self._locked = ""           # why nothing is sent any more
        self._paused_until = 0.0
        self._paused_for = ""
        self._set_status(SourceStatus.ACTIVE, "eQSL.cc")
        self._thread = threading.Thread(
            target=self._worker, name="eqsl-uploader", daemon=True
        )
        self._thread.start()

    @property
    def label(self) -> str:
        return "eQSL Upload"

    def handle(self, qso: QSO) -> None:
        # not what is there already, nor what only online services know
        if (qso.eqsl_qsl_sent.upper() in ("Y", "I")
                or _source_tier(qso._source or "") == 3):
            return
        super().handle(qso)

    def set_enabled(self, enabled: bool) -> None:
        if enabled:
            self._locked, self._paused_until = "", 0.0
        super().set_enabled(enabled)

    def retry(self, keys: set[str] | None = None) -> None:
        self._locked, self._paused_until = "", 0.0     # the user insists
        super().retry(keys)

    def _worker(self) -> None:
        def post(qso: QSO) -> bool:
            sent = not (self._locked or time.monotonic() < self._paused_until)
            done = self._post(qso)
            if sent:
                time.sleep(_DELAY_S)
            return done

        self._run_single(post)

    def _record(self, qso: QSO) -> str:
        plain = QSO(**{name: getattr(qso, name) for name in _FIELDS})
        plain.qslmsg = _ascii(plain.qslmsg)
        record = AdifWriter.record(plain).strip()
        name = _nickname(self.qth_nickname, qso.my_gridsquare)
        if name:
            nickname = f"<APP_EQSL_QTH_NICKNAME:{len(name)}>{name}"
            record = re.sub(r"(?i)<eor>", lambda m: nickname + m[0], record)
        return _HEADER + record

    def _post(self, qso: QSO) -> bool:
        """Returns True once nothing is left to do for *qso*."""
        if self._locked:
            self._set_error(self._locked)
            return False
        if time.monotonic() < self._paused_until:
            self._set_error(self._paused_for)
            return False
        own = qso.station_callsign
        if own and _account_call(own) != _account_call(self.username):
            self._set_error(f"{REJECTED}Stationsrufzeichen {own} gehört nicht "
                            f"zum eQSL-Konto {self.username}")
            return False
        if _nickname(self.qth_nickname, qso.my_gridsquare) is None:
            self._set_error(f"{REJECTED}Kein eQSL-QTH-Nickname für den Locator "
                            f"{qso.my_gridsquare or '(leer)'}")
            return False
        self._set_status(SourceStatus.CONNECTING, "Sende…")
        data = urllib.parse.urlencode({
            "ADIFData": self._record(qso),
            "EQSL_USER": self.username,
            "EQSL_PSWD": self.password,
        }, encoding="latin-1", errors="replace").encode()
        request = urllib.request.Request(
            _API_URL, data=data, method="POST",
            headers={"User-Agent": _USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                body = resp.read().decode("latin-1")
        except OSError as exc:
            log.error("eQSL upload error: %s", exc)
            self._pause(f"eQSL nicht erreichbar: {exc}")
            return False
        return self._handle_response(body, qso)

    def _handle_response(self, body: str, qso: QSO) -> bool:
        text = re.sub(r"<[^>]*>", "\n", body)
        added = re.search(r"Result:\s*(\d+)\s+out of\s+\d+\s+records? added", text)
        duplicate = re.search(r"Warning:.*Duplicate", text, re.IGNORECASE)
        if (added and int(added[1]) > 0) or duplicate:
            self._uploaded += 1
            log.info("eQSL: %s %s", "already there:" if duplicate else "logged", qso)
            self.hub.post_status(qso, {
                "eqsl_qsl_sent": "Y",
                "eqsl_qslsdate": date.today().strftime("%Y%m%d")})
            self._set_active(f"{self._uploaded} hochgeladen")
            if self._paused_for:        # the server is back: send the rest
                self._paused_for = ""
                self._requeue_pending()
            return True
        message = re.search(r"(Error|Warning):[^\r\n]*", text)
        reason = message[0].strip() if message else "Antwort nicht lesbar"
        log.error("eQSL: %s nicht angenommen: %s", qso.call, reason)
        # "… for date yyyymmdd" is about this record, not about the login
        per_record = message and (message[1] == "Warning"
                                  or "for date" in reason)
        if per_record:
            self._set_error(f"{REJECTED}{reason}"[:120])
        elif "eQSL_Pswd" in reason or "eQSL_User" in reason:
            self._locked = ("eQSL-Anmeldung abgelehnt – Benutzername und "
                            "Passwort prüfen")
            self._set_error(self._locked)
        else:
            self._pause(reason[:100])
        return False

    def _pause(self, reason: str) -> None:
        """One attempt per retry interval while the server has trouble."""
        self._paused_until = time.monotonic() + RETRY_INTERVAL_S - 1
        self._paused_for = reason
        self._set_error(reason)
