"""Output: upload QSOs to HamLog.eu via the HamLog.eu API.

API endpoint: POST https://www.hamlog.eu/api/qso/upload/
Parameters (form-encoded):
  api_key  - HamLog.eu API key
  adif     - single ADIF record string

The API returns "OK" on success or an error message.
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

_API_URL = "https://www.hamlog.eu/api/qso/upload/"
_USER_AGENT = "ADIF-Hub/0.1 (github.com/tilde1970/adif-hub)"


class HamlogeuUploadOutput(BaseOutput):
    """Posts each live QSO to HamLog.eu via their upload API."""

    remote: bool = True

    def __init__(self,
                 hub: AdifHub,
                 api_key: str,
                 callsign: str = "",
                 timeout: float = 15.0) -> None:
        super().__init__(hub, "hamlogeu_upload")
        self.api_key = api_key
        self.callsign = callsign.upper()
        self.timeout = timeout
        self._uploaded = 0
        self._queue: queue.Queue[QSO] = queue.Queue()
        self._set_status(SourceStatus.ACTIVE, "HamLog.eu")
        self._thread = threading.Thread(
            target=self._worker, name="hamlogeu-uploader", daemon=True
        )
        self._thread.start()

    @property
    def label(self) -> str:
        cs = f" {self.callsign}" if self.callsign else ""
        return f"HamLog.eu{cs}"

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
            "api_key": self.api_key,
            "adif":    adif_record,
        })
        req = urllib.request.Request(
            _API_URL,
            data=params.encode(),
            method="POST",
            headers={"User-Agent": _USER_AGENT},
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace").strip()
                http_status = resp.status
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace").strip()
            http_status = exc.code
        except OSError as exc:
            log.error("HamLog.eu upload error: %s", exc)
            self._set_error(str(exc))
            return

        body_lower = body.lower()
        if http_status in (200, 201) and body_lower.startswith("ok"):
            self._uploaded += 1
            log.info("HamLog.eu: logged %s", qso)
            self._set_active(f"{self._uploaded} hochgeladen")
        elif http_status in (401, 403) or "invalid" in body_lower or \
                "api_key" in body_lower or "auth" in body_lower:
            log.error("HamLog.eu: Authentifizierungsfehler (HTTP %d): %s",
                      http_status, body[:200])
            self._set_error(f"Auth-Fehler: {body[:100]}")
        else:
            log.error("HamLog.eu upload failed (HTTP %d): %s", http_status, body[:200])
            self._set_error(f"HTTP {http_status}: {body[:100]}")
