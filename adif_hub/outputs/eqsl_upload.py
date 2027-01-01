"""Output: upload QSOs to eQSL.cc, one at a time.

Interface: https://www.eqsl.cc/qslcard/ImportADIF.txt
The answer is an HTML page with "Result: x out of y records added" and lines
starting with "Warning:" (record not imported) or "Error:" (nothing done).

Off by default: many logbooks (Wavelog, QLog) upload to eQSL themselves.
"""

from __future__ import annotations

import logging
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import date

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from ..core.store import _source_tier
from .base import UploadOutput

log = logging.getLogger(__name__)

_API_URL = "https://www.eqsl.cc/qslcard/ImportADIF.cfm"
_USER_AGENT = "ADIF-Hub/0.1 (github.com/tilde1970/adif-hub)"
_HEADER = "<PROGRAMID:8>ADIF Hub<EOH>\n"
_DELAY_S = 1.0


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
        if (qso.eqsl_qsl_sent.upper() == "Y"
                or _source_tier(qso._source or "") == 3):
            return
        super().handle(qso)

    def _worker(self) -> None:
        def post(qso: QSO) -> bool:
            done = self._post(qso)
            time.sleep(_DELAY_S)
            return done

        self._run_single(post)

    def _record(self, qso: QSO) -> str:
        record = AdifWriter.record(qso).strip()
        if self.qth_nickname:
            nickname = (f"<APP_EQSL_QTH_NICKNAME:{len(self.qth_nickname)}>"
                        f"{self.qth_nickname}")
            record = re.sub(r"(?i)<eor>", lambda m: nickname + m[0], record)
        return _HEADER + record

    def _post(self, qso: QSO) -> bool:
        """Returns True once nothing is left to do for *qso*."""
        self._set_status(SourceStatus.CONNECTING, "Sende…")
        data = urllib.parse.urlencode({
            "ADIFData": self._record(qso),
            "EQSL_USER": self.username,
            "EQSL_PSWD": self.password,
        }).encode()
        request = urllib.request.Request(
            _API_URL, data=data, method="POST",
            headers={"User-Agent": _USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                body = resp.read().decode("latin-1")
        except OSError as exc:
            log.error("eQSL upload error: %s", exc)
            self._set_error(str(exc))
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
            return True
        message = re.search(r"(Error|Warning):[^\r\n]*", text)
        reason = message[0].strip() if message else "Antwort nicht lesbar"
        log.error("eQSL: %s nicht angenommen: %s", qso.call, reason)
        self._set_error(reason[:100])
        # A warning rejects the record for good; errors (login, maintenance)
        # are tried again.
        return bool(message and message[1] == "Warning")
