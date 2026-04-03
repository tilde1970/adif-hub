"""Output: upload QSOs to a Wavelog instance via its REST API.

API endpoint: POST {base_url}/index.php/api/qso
Docs: https://docs.wavelog.org/
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import urllib.error
import urllib.request

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseOutput

log = logging.getLogger(__name__)


class WavelogOutput(BaseOutput):
    """Posts each incoming QSO to a Wavelog REST API."""

    remote: bool = True

    def __init__(self,
                 hub: AdifHub,
                 base_url: str,
                 api_key: str,
                 station_profile_id: int = 1,
                 timeout: float = 15.0) -> None:
        super().__init__(hub, "wavelog")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.station_profile_id = station_profile_id
        self.timeout = timeout
        self._queue: queue.Queue[QSO] = queue.Queue()
        self._uploaded = 0
        self._set_status(SourceStatus.INACTIVE,
                         self.base_url.replace("https://", "").replace("http://", ""))
        self._thread = threading.Thread(
            target=self._worker, name="wavelog-uploader", daemon=True
        )
        self._thread.start()

    @property
    def label(self) -> str:
        host = self.base_url.replace("https://", "").replace("http://", "")
        return f"Wavelog ({host})"

    def handle(self, qso: QSO) -> None:
        self._queue.put(qso)

    def _worker(self) -> None:
        while True:
            qso = self._queue.get()
            self._post(qso)

    def _post(self, qso: QSO) -> None:
        self._set_status(SourceStatus.CONNECTING, "Sende…")
        adif_string = AdifWriter.record(qso).strip()
        payload = json.dumps({
            "key": self.api_key,
            "station_profile_id": str(self.station_profile_id),
            "type": "adif",
            "string": adif_string,
        }).encode("utf-8")

        url = f"{self.base_url}/index.php/api/qso"
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                http_status = resp.status
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            http_status = exc.code

        self._handle_response(http_status, body, qso)

    def _handle_response(self, http_status: int, body: str, qso: QSO) -> None:
        # Wavelog returns 201 on success.  Try to parse the JSON body for
        # more detail; fall back to the HTTP status alone.
        try:
            data = json.loads(body)
            status_str = str(data.get("status", "")).lower()
        except (json.JSONDecodeError, AttributeError):
            data = {}
            status_str = ""

        if http_status in (200, 201) and status_str not in ("failed", "error"):
            if status_str == "duplicate":
                log.debug("Wavelog: duplicate skipped: %s", qso)
                self._uploaded += 1          # count as handled
            else:
                self._uploaded += 1
                log.debug("Wavelog: logged %s", qso)
            self._set_active(f"{self._uploaded} hochgeladen")
        else:
            reason = data.get("reason") or data.get("message") or body[:120]
            log.error("Wavelog upload failed (HTTP %d): %s", http_status, reason)
            self._set_error(f"HTTP {http_status}: {reason}")
