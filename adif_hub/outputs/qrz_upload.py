"""Output: upload QSOs to QRZ.com Logbook via the QRZ Logbook API.

API docs: https://www.qrz.com/docs/logbook/QRZLogbookAPI.html

Uses ACTION=INSERT to add one QSO at a time.
Requires a QRZ.com logbook API key (QRZ.com account → Logbook → API Key).
"""

from __future__ import annotations

import logging
import queue
import threading
import urllib.error
import urllib.parse
import urllib.request

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseOutput

log = logging.getLogger(__name__)

_API_URL = "https://logbook.qrz.com/api"
_USER_AGENT = "ADIF-Hub/0.1 (github.com/tilde1970/adif-hub)"


def _parse_response(body: str) -> dict[str, str]:
    """Parse QRZ API response (URL-encoded name=value pairs)."""
    result: dict[str, str] = {}
    for part in body.strip().split("&"):
        if "=" in part:
            k, _, v = part.partition("=")
            result[urllib.parse.unquote_plus(k).strip()] = \
                urllib.parse.unquote_plus(v).strip()
    return result


class QrzUploadOutput(BaseOutput):
    """Posts each live QSO to the QRZ.com Logbook API."""

    remote: bool = True

    def __init__(self,
                 hub: AdifHub,
                 api_key: str,
                 timeout: float = 15.0) -> None:
        super().__init__(hub, "qrz_upload")
        self.api_key = api_key
        self.timeout = timeout
        self._uploaded = 0
        self._queue: queue.Queue[QSO] = queue.Queue()
        self._set_status(SourceStatus.ACTIVE, "QRZ.com Logbook")
        self._thread = threading.Thread(
            target=self._worker, name="qrz-uploader", daemon=True
        )
        self._thread.start()

    @property
    def label(self) -> str:
        return "QRZ.com Upload"

    def handle(self, qso: QSO) -> None:
        if not qso._live:
            return
        self._queue.put(qso)

    def _worker(self) -> None:
        while True:
            qso = self._queue.get()
            if not self._enabled:
                continue
            self._post(qso)

    def _post(self, qso: QSO) -> None:
        self._set_status(SourceStatus.CONNECTING, "Sende…")
        adif_record = AdifWriter.record(qso).strip()

        params = urllib.parse.urlencode({
            "KEY": self.api_key,
            "ACTION": "INSERT",
            "ADIF": adif_record,
        })
        req = urllib.request.Request(
            _API_URL,
            data=params.encode(),
            method="POST",
            headers={"User-Agent": _USER_AGENT},
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                charset = resp.headers.get_content_charset() or "latin-1"
                body = raw.decode(charset, errors="replace")
        except OSError as exc:
            log.error("QRZ.com upload error: %s", exc)
            self._set_error(str(exc))
            return

        result = _parse_response(body)
        status = result.get("RESULT", "").upper()

        if status == "OK":
            self._uploaded += 1
            log.info("QRZ.com: logged %s (LOGID=%s)", qso, result.get("LOGID", "?"))
            self._set_active(f"{self._uploaded} hochgeladen")
        elif status == "AUTH":
            log.error("QRZ.com: Ungültiger API-Key")
            self._set_error("Ungültiger API-Key")
        elif status == "FAIL":
            reason = result.get("REASON", body[:200])
            if "duplicate" in reason.lower():
                log.debug("QRZ.com: duplicate skipped: %s", qso)
                self._set_active(f"{self._uploaded} hochgeladen")
            else:
                log.error("QRZ.com upload failed: %s", reason)
                self._set_error(reason[:100])
        else:
            log.warning("QRZ.com: unexpected response: %s", body[:200])
            self._set_error(body[:100])
