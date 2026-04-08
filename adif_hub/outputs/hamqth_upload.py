"""Output: upload QSOs to HamQTH.com Logbook via the HamQTH real-time API.

API endpoint: POST https://www.hamqth.com/qso_realtime.php

Parameters:
  u       - HamQTH username
  p       - HamQTH password
  c       - station callsign
  prg     - program name
  cmd     - command (logqso)
  adif    - ADIF record string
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

_API_URL = "https://www.hamqth.com/qso_realtime.php"
_PRG_NAME = "ADIF-Hub"


class HamqthUploadOutput(BaseOutput):
    """Posts each live QSO to HamQTH.com's real-time logbook endpoint."""

    remote: bool = True

    def __init__(self,
                 hub: AdifHub,
                 username: str,
                 password: str,
                 callsign: str,
                 timeout: float = 15.0) -> None:
        super().__init__(hub, "hamqth_upload")
        self.username = username
        self.password = password
        self.callsign = callsign.upper()
        self.timeout = timeout
        self._uploaded = 0
        self._queue: queue.Queue[QSO] = queue.Queue()
        self._set_status(SourceStatus.ACTIVE, "HamQTH.com")
        self._thread = threading.Thread(
            target=self._worker, name="hamqth-uploader", daemon=True
        )
        self._thread.start()

    @property
    def label(self) -> str:
        cs = f" {self.callsign}" if self.callsign else ""
        return f"HamQTH{cs}"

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
            "u": self.username,
            "p": self.password,
            "c": self.callsign,
            "prg": _PRG_NAME,
            "cmd": "logqso",
            "adif": adif_record,
        })
        req = urllib.request.Request(
            _API_URL,
            data=params.encode(),
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace").strip()
                http_status = resp.status
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace").strip()
            http_status = exc.code
        except OSError as exc:
            log.error("HamQTH upload error: %s", exc)
            self._set_error(str(exc))
            return

        # HamQTH returns XML; check for <result>OK</result> vs <error>...</error>
        body_lower = body.lower()
        if http_status in (200, 201) and "<result>ok</result>" in body_lower:
            self._uploaded += 1
            log.info("HamQTH: logged %s", qso)
            self._set_active(f"{self._uploaded} hochgeladen")
        elif "<error>" in body_lower:
            # Extract error message from XML
            start = body_lower.find("<error>") + 7
            end = body_lower.find("</error>")
            reason = body[start:end].strip() if end > start else body[:200]
            if "wrong" in body_lower or "invalid" in body_lower or \
               "password" in body_lower or "user" in body_lower:
                log.error("HamQTH: Authentifizierungsfehler: %s", reason)
                self._set_error(f"Auth-Fehler: {reason[:100]}")
            else:
                log.error("HamQTH upload failed: %s", reason)
                self._set_error(reason[:100])
        else:
            log.warning("HamQTH: unexpected response (HTTP %d): %s",
                        http_status, body[:200])
            self._set_error(f"HTTP {http_status}: {body[:100]}")
