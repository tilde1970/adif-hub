"""Output: upload QSOs to HRDLog.net via the HRDLog real-time API.

API endpoint: POST https://robot.hrdlog.net/NewEntry.aspx

Parameters (form URL-encoded):
  Callsign  - operator callsign (your callsign)
  Code      - upload code from HRDLog.net profile ("Resend my code")
  App       - application identifier
  ADIFData  - single ADIF record string

Response (XML):
  Success:   <NewEntry><insert>N</insert></NewEntry>   (N > 0)
  Duplicate: <NewEntry><insert>0</insert></NewEntry>
  Error:     <NewEntry><error>message</error></NewEntry>

Source: https://github.com/iw1qlh/HRDLOG-net-library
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

_API_URL   = "https://robot.hrdlog.net/NewEntry.aspx"
_APP_NAME  = "ADIF-Hub"
_USER_AGENT = "ADIF-Hub/0.1 (github.com/tilde1970/adif-hub)"

# Extra-dict fields that HRDLog may not handle — strip before sending.
# (Same blocklist logic as the Wavelog output.)
_BLOCKED_SUFFIXES: tuple[str, ...] = (
    "_qso_upload_status",
    "_intl",
)
_BLOCKED_FIELDS: frozenset[str] = frozenset({
    "my_darc_dok",
    "swl",
    "qso_complete",
    "a_index",
    "sfi",
})


class HrdlogUploadOutput(BaseOutput):
    """Posts each live QSO to HRDLog.net's real-time upload endpoint."""

    remote: bool = True

    def __init__(self,
                 hub: AdifHub,
                 callsign: str,
                 upload_code: str,
                 timeout: float = 15.0) -> None:
        super().__init__(hub, "hrdlog_upload")
        self.callsign    = callsign.upper()
        self.upload_code = upload_code
        self.timeout     = timeout
        self._uploaded   = 0
        self._queue: queue.Queue[QSO] = queue.Queue()
        self._set_status(SourceStatus.ACTIVE, "HRDLog.net")
        self._thread = threading.Thread(
            target=self._worker, name="hrdlog-uploader", daemon=True
        )
        self._thread.start()

    @property
    def label(self) -> str:
        cs = f" {self.callsign}" if self.callsign else ""
        return f"HRDLog.net{cs}"

    def handle(self, qso: QSO) -> None:
        if not qso._live:
            return
        if getattr(qso, "hrdlog_qso_upload_status", "") == "Y":
            log.debug("HRDLog.net: already uploaded, skipping: %s", qso)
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

        # Strip non-standard extra fields to avoid server errors.
        from copy import copy as _copy
        send_qso = _copy(qso)
        send_qso.extra = {
            k: v for k, v in (qso.extra or {}).items()
            if not any(k.lower().endswith(s) for s in _BLOCKED_SUFFIXES)
            and k.lower() not in _BLOCKED_FIELDS
        }
        adif_record = AdifWriter.record(send_qso).strip()

        params = urllib.parse.urlencode({
            "Callsign": self.callsign,
            "Code":     self.upload_code,
            "App":      _APP_NAME,
            "ADIFData": adif_record,
        })
        req = urllib.request.Request(
            _API_URL,
            data=params.encode(),
            method="POST",
            headers={"User-Agent": _USER_AGENT},
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body        = resp.read().decode("utf-8", errors="replace").strip()
                http_status = resp.status
        except urllib.error.HTTPError as exc:
            body        = exc.read().decode("utf-8", errors="replace").strip()
            http_status = exc.code
        except OSError as exc:
            log.error("HRDLog.net upload error: %s", exc)
            self._set_error(str(exc))
            return

        self._handle_response(http_status, body, qso)

    def _handle_response(self, http_status: int, body: str, qso: QSO) -> None:
        body_lower = body.lower()

        if http_status not in (200, 201):
            log.error("HRDLog.net upload failed (HTTP %d) für %s: %s",
                      http_status, qso.call, body[:200])
            self._set_error(f"HTTP {http_status}: {body[:100]}")
            return

        # Parse XML response
        if "<error>" in body_lower:
            start  = body_lower.find("<error>")  + 7
            end    = body_lower.find("</error>")
            reason = body[start:end].strip() if end > start else body[:200]
            if "unknown" in reason.lower():
                log.error("HRDLog.net: Authentifizierungsfehler (unbekannter Nutzer): %s",
                          reason)
                self._set_error(f"Auth-Fehler: {reason[:100]}")
            else:
                log.error("HRDLog.net upload failed für %s: %s", qso.call, reason)
                self._set_error(reason[:100])
            return

        # Extract record number from <insert>N</insert>
        record_num = 0
        if "<insert>" in body_lower:
            start = body_lower.find("<insert>")  + 8
            end   = body_lower.find("</insert>")
            try:
                record_num = int(body[start:end].strip())
            except (ValueError, IndexError):
                record_num = 0

        if record_num == 0:
            # Duplicate — count as success so the status column turns green
            log.debug("HRDLog.net: duplicate skipped: %s", qso)
        else:
            log.info("HRDLog.net: logged %s (record #%d)", qso, record_num)

        self._uploaded += 1
        self._set_active(f"{self._uploaded} hochgeladen")

        # Feed upload status back to the store so the column turns green.
        from copy import copy as _copy
        status_qso = _copy(qso)
        status_qso.hrdlog_qso_upload_status = "Y"
        status_qso._live = False
        self.hub.post(status_qso)
