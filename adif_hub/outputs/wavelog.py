"""Output: upload QSOs to a Wavelog instance via its REST API.

API endpoint: POST {base_url}/index.php/api/qso
Docs: https://docs.wavelog.org/
"""

from __future__ import annotations

import json
import logging
import queue
import re
import ssl
import threading
import time
import urllib.error
import urllib.request

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseOutput

log = logging.getLogger(__name__)

# How long to wait between successful uploads to avoid triggering rate limits.
_INTER_UPLOAD_DELAY = 0.3   # seconds

# Fallback wait time if a 429 response contains no parsable "Try again in N"
_DEFAULT_RATE_LIMIT_WAIT = 60  # seconds


def _make_ssl_context(verify: bool) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if not verify:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _parse_retry_after(text: str) -> int:
    """Extract seconds from a '…Try again in N seconds…' message."""
    m = re.search(r"(\d+)\s+second", text, re.IGNORECASE)
    return int(m.group(1)) if m else _DEFAULT_RATE_LIMIT_WAIT


class WavelogOutput(BaseOutput):
    """Posts each incoming QSO to a Wavelog REST API."""

    remote: bool = True

    def __init__(self,
                 hub: AdifHub,
                 base_url: str,
                 api_key: str,
                 station_profile_id: int = 1,
                 verify_ssl: bool = True,
                 timeout: float = 15.0) -> None:
        super().__init__(hub, "wavelog")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.station_profile_id = station_profile_id
        self.verify_ssl = verify_ssl
        self.timeout = timeout
        self._queue: queue.Queue[QSO] = queue.Queue()
        self._uploaded = 0
        self._set_status(SourceStatus.ACTIVE,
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
        # Don't re-upload QSOs that were already uploaded (merged updates,
        # history loads).  Only genuinely new live QSOs go to Wavelog.
        if not qso._live:
            return
        self._queue.put(qso)

    def _worker(self) -> None:
        while True:
            qso = self._queue.get()
            while True:
                result = self._post(qso)
                if result == "retry_later":
                    # Queue was empty when rate-limited; wait already done in _post.
                    break
                if result == "rate_limited":
                    # _post already slept; retry the same QSO
                    continue
                # success or duplicate or permanent error — move on
                time.sleep(_INTER_UPLOAD_DELAY)
                break

    def _post(self, qso: QSO) -> str:
        """Try to upload one QSO.  Returns 'ok', 'duplicate', 'rate_limited', or 'error'."""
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
        ctx = _make_ssl_context(self.verify_ssl)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout,
                                        context=ctx) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                http_status = resp.status
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            http_status = exc.code
        except ssl.SSLError as exc:
            log.error("Wavelog SSL error: %s", exc)
            self._set_error(f"SSL: {exc}")
            return "error"
        except OSError as exc:
            log.error("Wavelog connection error: %s", exc)
            self._set_error(str(exc))
            return "error"

        return self._handle_response(http_status, body, qso)

    def _handle_response(self, http_status: int, body: str, qso: QSO) -> str:
        try:
            data = json.loads(body)
            status_str = str(data.get("status", "")).lower()
        except (json.JSONDecodeError, AttributeError):
            data = {}
            status_str = ""

        # ── 429 Rate limit ────────────────────────────────────────────────────
        if http_status == 429:
            wait = _parse_retry_after(body)
            log.warning("Wavelog rate-limited — waiting %d s before retry", wait)
            self._set_status(SourceStatus.CONNECTING,
                             f"Rate-limit, warte {wait} s…")
            time.sleep(wait)
            return "rate_limited"

        # ── 200/201 success ───────────────────────────────────────────────────
        if http_status in (200, 201) and status_str not in ("failed", "error", "abort"):
            self._uploaded += 1
            if status_str == "duplicate":
                log.debug("Wavelog: duplicate skipped: %s", qso)
            else:
                log.info("Wavelog: logged %s", qso)
            self._set_active(f"{self._uploaded} hochgeladen")
            return "ok"

        # ── 400 / other errors ────────────────────────────────────────────────
        messages = data.get("messages", [])
        reason = (
            data.get("reason")
            or data.get("message")
            or "; ".join(m for m in messages if m)
            or body[:200]
        )

        # Wavelog returns 400 for duplicates in some versions
        if http_status == 400 and "duplicate" in reason.lower():
            log.debug("Wavelog: duplicate skipped (HTTP 400): %s", reason.strip())
            self._set_active(f"{self._uploaded} hochgeladen")
            return "duplicate"

        log.error("Wavelog upload failed (HTTP %d): %s", http_status, reason)
        self._set_error(f"HTTP {http_status}: {reason[:100]}")
        return "error"
