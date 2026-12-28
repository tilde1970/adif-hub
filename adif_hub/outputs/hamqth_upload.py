"""Output: upload QSOs to HamQTH.com Logbook via the HamQTH real-time API.

API endpoint: POST https://www.hamqth.com/qso_realtime.php

Parameters:
  u       - HamQTH username
  p       - HamQTH password
  c       - station callsign
  prg     - program name
  cmd     - command: insert, update, or delete
  adif    - ADIF record string

The result is signalled via the HTTP status code with a plain-text message
in the body (not XML/JSON): 200 = saved, 400 = rejected (e.g. duplicate),
403 = auth failure, 500 = server/ADIF error.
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
from .base import UploadOutput

log = logging.getLogger(__name__)

_API_URL = "https://www.hamqth.com/qso_realtime.php"
_PRG_NAME = "ADIF-Hub"


class HamqthUploadOutput(UploadOutput):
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
        self._set_status(SourceStatus.ACTIVE, "HamQTH.com")
        self._thread = threading.Thread(
            target=self._worker, name="hamqth-uploader", daemon=True
        )
        self._thread.start()

    @property
    def label(self) -> str:
        cs = f" {self.callsign}" if self.callsign else ""
        return f"HamQTH{cs}"

    def _worker(self) -> None:
        self._run_single(self._post)

    def _mark_uploaded(self, qso: QSO) -> None:
        self.hub.post_status(qso, {
            "hamqth_qso_upload_status": "Y",
            "hamqth_qso_upload_date": date.today().strftime("%Y%m%d"),
        })

    def _post(self, qso: QSO) -> bool:
        self._set_status(SourceStatus.CONNECTING, "Sende…")
        adif_record = AdifWriter.record(qso).strip()

        params = urllib.parse.urlencode({
            "u": self.username,
            "p": self.password,
            "c": self.callsign,
            "prg": _PRG_NAME,
            "cmd": "insert",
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
            return False

        # HamQTH signals the result via the HTTP status code with a
        # plain-text message in the body — not XML/JSON.
        if http_status == 200:
            self._uploaded += 1
            log.info("HamQTH: logged %s", qso)
            self._mark_uploaded(qso)
            self._set_active(f"{self._uploaded} hochgeladen")
        elif http_status == 403:
            log.error("HamQTH: Authentifizierungsfehler: %s", body)
            self._set_error(f"Auth-Fehler: {body[:100]}")
        elif http_status == 400:
            if "duplicate" in body.lower() or "already exist" in body.lower():
                log.debug("HamQTH: duplicate skipped: %s", qso)
                self._mark_uploaded(qso)
                self._set_active(f"{self._uploaded} hochgeladen")
            else:
                log.warning("HamQTH: QSO abgelehnt: %s", body)
                self._set_error(f"Abgelehnt: {body[:100]}")
        else:
            log.error("HamQTH upload failed (HTTP %d): %s", http_status, body)
            self._set_error(f"HTTP {http_status}: {body[:100]}")
        # 200 = saved, 400 = rejected for good; anything else is retried.
        return http_status in (200, 400)
