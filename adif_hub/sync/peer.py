"""Peer-to-peer sync between two ADIF Hub instances over HTTP.

Each instance runs a small HTTP server.  Sync is initiated manually
(button in GUI or on startup) by the client side:

  1. Client sends ALL its QSOs as ADIF + HMAC signature.
  2. Server verifies HMAC, ingests QSOs, responds with ALL its own QSOs.
  3. Client ingests the response.

Authentication uses HMAC-SHA256 with a shared secret key.  The key is
auto-generated on first start and stored in
``~/.config/adif_hub/sync_key.txt``.  Two instances must share the same
key — copy the file (or paste the hex string) to the partner machine.

No default key is used, so instances with different keys cannot
accidentally sync in a shared LAN.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING
import urllib.error
import urllib.request

from ..core.adif_parser import AdifParser, AdifWriter

if TYPE_CHECKING:
    from ..core.hub import AdifHub

log = logging.getLogger(__name__)

_KEY_FILE = Path.home() / ".config" / "adif_hub" / "sync_key.txt"
_SYNC_PATH = "/api/sync"
_MAX_BODY = 64 * 1024 * 1024   # bytes; read before the HMAC can be checked
_SOCKET_TIMEOUT = 30           # seconds


# ---------------------------------------------------------------------------
# Key management
# ---------------------------------------------------------------------------

def load_or_create_key() -> str:
    """Return the persisted sync key, generating a new one if needed."""
    try:
        if _KEY_FILE.exists():
            key = _KEY_FILE.read_text().strip()
            if len(key) == 64:          # 32-byte hex
                return key
    except OSError:
        pass

    key = secrets.token_hex(32)
    try:
        _KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        _KEY_FILE.write_text(key)
        log.info("Peer sync: neuer Schlüssel generiert → %s", _KEY_FILE)
    except OSError as exc:
        log.warning("Peer sync: Schlüssel konnte nicht gespeichert werden: %s", exc)
    return key


def key_file_path() -> Path:
    return _KEY_FILE


# ---------------------------------------------------------------------------
# HMAC helpers
# ---------------------------------------------------------------------------

def _sign(key: str, body: bytes) -> str:
    return hmac.new(key.encode(), body, hashlib.sha256).hexdigest()


def _verify(key: str, body: bytes, signature: str) -> bool:
    return hmac.compare_digest(_sign(key, body), signature)


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------

class PeerSyncServer:
    """Listens for incoming sync requests from peer instances."""

    def __init__(self, hub: "AdifHub", key: str, port: int = 7373) -> None:
        self.hub = hub
        self.key = key
        self.port = port
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        handler_class = self._make_handler()
        try:
            self._server = ThreadingHTTPServer(("0.0.0.0", self.port),
                                               handler_class)
            # A stalled client must not block stop().
            self._server.daemon_threads = True
            self._server.block_on_close = False
        except OSError as exc:
            log.error("Peer sync: Server konnte nicht gestartet werden (Port %d): %s",
                      self.port, exc)
            return
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="peer-sync-server",
            daemon=True,
        )
        self._thread.start()
        log.info("Peer sync: Server lauscht auf Port %d", self.port)

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()    # stop serve_forever() loop
            self._server.server_close()  # close the listening socket
            self._server = None

    def _make_handler(self):
        hub = self.hub
        key = self.key

        class _Handler(BaseHTTPRequestHandler):
            timeout = _SOCKET_TIMEOUT

            def do_POST(self):
                if self.path != _SYNC_PATH:
                    self.send_error(404)
                    return

                try:
                    length = int(self.headers.get("Content-Length", 0))
                except ValueError:
                    length = -1
                if not 0 <= length <= _MAX_BODY:
                    self.send_error(413)
                    return
                body = self.rfile.read(length)
                sig = self.headers.get("X-ADIF-Hub-HMAC", "")

                if not _verify(key, body, sig):
                    log.warning("Peer sync: Anfrage abgelehnt — ungültiger HMAC von %s",
                                self.client_address[0])
                    self.send_error(403, "Invalid HMAC")
                    return

                try:
                    payload = json.loads(body)
                    adif_in = payload.get("qsos", "")
                    count_in = 0
                    for qso in AdifParser.stream_string(adif_in, source="peer_sync"):
                        if qso.call:
                            qso._live = False
                            hub.post(qso)
                            count_in += 1
                    log.info("Peer sync: %d QSOs von %s empfangen",
                             count_in, self.client_address[0])

                    # Respond with our full store
                    all_qsos = hub.store.get_all()
                    adif_out = AdifWriter.write_string(
                        all_qsos, program_id="ADIF Hub Peer Sync"
                    )
                    response = json.dumps({"qsos": adif_out}).encode()
                    sig_out = _sign(key, response)

                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(response)))
                    self.send_header("X-ADIF-Hub-HMAC", sig_out)
                    self.end_headers()
                    self.wfile.write(response)
                    log.info("Peer sync: %d QSOs an %s gesendet",
                             len(all_qsos), self.client_address[0])

                except Exception:
                    log.exception("Peer sync: Serverfehler")
                    self.send_error(500)

            def log_message(self, fmt, *args):   # suppress default stderr output
                log.debug("Peer sync HTTP: " + fmt, *args)

        return _Handler


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

class PeerSyncClient:
    """Initiates a sync with a remote peer instance."""

    def __init__(self, hub: "AdifHub", key: str, timeout: float = 30.0) -> None:
        self.hub = hub
        self.key = key
        self.timeout = timeout

    def sync(self, host: str, port: int = 7373) -> tuple[int, int]:
        """Sync with peer at *host:port*.

        Returns ``(sent, received)`` QSO counts.
        Raises ``RuntimeError`` on authentication or network failure.
        """
        url = f"http://{host}:{port}{_SYNC_PATH}"

        all_qsos = self.hub.store.get_all()
        adif_out = AdifWriter.write_string(all_qsos, program_id="ADIF Hub Peer Sync")
        payload = json.dumps({"qsos": adif_out}).encode()
        sig = _sign(self.key, payload)

        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(len(payload)),
                "X-ADIF-Hub-HMAC": sig,
            },
        )
        log.info("Peer sync: sende %d QSOs an %s:%d …", len(all_qsos), host, port)

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                resp_body = resp.read()
                resp_sig = resp.headers.get("X-ADIF-Hub-HMAC", "")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"HTTP {exc.code}: {body}") from exc
        except OSError as exc:
            raise RuntimeError(str(exc)) from exc

        if not _verify(self.key, resp_body, resp_sig):
            raise RuntimeError("Ungültiger HMAC in Peer-Antwort")

        response = json.loads(resp_body)
        adif_in = response.get("qsos", "")
        count_in = 0
        for qso in AdifParser.stream_string(adif_in, source="peer_sync"):
            if qso.call:
                qso._live = False
                self.hub.post(qso)
                count_in += 1

        log.info("Peer sync: gesendet=%d empfangen=%d", len(all_qsos), count_in)
        return len(all_qsos), count_in
