"""Output: upload QSOs to QRZ.com Logbook via the QRZ Logbook API.

API docs: https://www.qrz.com/docs/logbook/QRZLogbookAPI.html

Uses ACTION=INSERT to add one QSO at a time.
Requires a QRZ.com logbook API key (QRZ.com account → Logbook → API Key).

A rejected record stays in the upload overview and is not sent again by
itself.  Trouble with the key or the server is retried.
"""

from __future__ import annotations

import logging
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import REJECTED, UploadOutput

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


class QrzUploadOutput(UploadOutput):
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
        self._set_status(SourceStatus.ACTIVE, "QRZ.com Logbook")
        self._thread = threading.Thread(
            target=self._worker, name="qrz-uploader", daemon=True
        )
        self._thread.start()

    @property
    def label(self) -> str:
        return "QRZ.com Upload"

    def _worker(self) -> None:
        self._run_single(self._post)

    def _post(self, qso: QSO) -> bool:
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
            return False

        return self._handle_response(body, qso)

    def _handle_response(self, body: str, qso: QSO) -> bool:
        result = _parse_response(body)
        status = result.get("RESULT", "").upper()
        reason = result.get("REASON", "") or body[:200]
        duplicate = status == "FAIL" and "duplicate" in reason.lower()

        if status == "OK" or duplicate:
            if duplicate:
                log.debug("QRZ.com: already there: %s", qso)
            else:
                self._uploaded += 1
                log.info("QRZ.com: logged %s (LOGID=%s)",
                         qso, result.get("LOGID", "?"))
            self.hub.post_status(qso, {
                "qrzcom_qso_upload_status": "Y",
                "qrzcom_qso_upload_date": date.today().strftime("%Y%m%d")})
            self._set_active(f"{self._uploaded} hochgeladen")
            return True
        if status == "AUTH":
            log.error("QRZ.com: Ungültiger API-Key")
            self._set_error("Ungültiger API-Key")
        elif status == "FAIL":
            log.error("QRZ.com upload of %s failed: %s", qso.call, reason)
            # a problem with the key is not the fault of this record
            if "api key" in reason.lower() or "auth" in reason.lower():
                self._set_error(reason[:100])
            else:
                self._set_error(f"{REJECTED}{reason}"[:120])
        else:
            log.warning("QRZ.com: unexpected response: %s", body[:200])
            self._set_error(body[:100])
        return False
