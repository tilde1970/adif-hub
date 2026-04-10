"""Output: upload QSOs to Club Log via the Club Log real-time API.

API docs: https://clublog.org/docs.php

POST to https://clublog.org/realtime.php with:
  email, password, callsign, api (key), adif (one ADIF record)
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

_API_URL = "https://clublog.org/realtime.php"
_USER_AGENT = "ADIF-Hub/0.1 (github.com/tilde1970/adif-hub)"


class ClublogUploadOutput(BaseOutput):
    """Posts each live QSO to Club Log's real-time upload endpoint."""

    remote: bool = True

    def __init__(self,
                 hub: AdifHub,
                 api_key: str,
                 email: str,
                 password: str,
                 callsign: str,
                 timeout: float = 15.0) -> None:
        super().__init__(hub, "clublog_upload")
        self.api_key = api_key
        self.email = email
        self.password = password
        self.callsign = callsign.upper()
        self.timeout = timeout
        self._uploaded = 0
        self._queue: queue.Queue[QSO] = queue.Queue()
        self._set_status(SourceStatus.ACTIVE, "Club Log")
        self._thread = threading.Thread(
            target=self._worker, name="clublog-uploader", daemon=True
        )
        self._thread.start()

    @property
    def label(self) -> str:
        cs = f" {self.callsign}" if self.callsign else ""
        return f"Club Log{cs}"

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
            "email": self.email,
            "password": self.password,
            "callsign": self.callsign,
            "api": self.api_key,
            "adif": adif_record,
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
            log.error("Club Log upload error: %s", exc)
            self._set_error(str(exc))
            return

        # Club Log returns "OK" on success, or an error message
        if http_status in (200, 201) and body.upper().startswith("OK"):
            self._uploaded += 1
            log.info("Club Log: logged %s", qso)
            self._set_active(f"{self._uploaded} hochgeladen")
            # Feed upload status back to the store so the column turns green
            from copy import copy as _copy
            status_qso = _copy(qso)
            status_qso.clublog_qso_upload_status = "Y"
            status_qso._live = False
            self.hub.post(status_qso)
        elif http_status == 401 or "invalid" in body.lower() or "auth" in body.lower():
            log.error("Club Log: Authentifizierungsfehler: %s", body)
            self._set_error(f"Auth-Fehler: {body[:100]}")
        else:
            log.error("Club Log upload failed (HTTP %d): %s", http_status, body)
            self._set_error(f"HTTP {http_status}: {body[:100]}")
