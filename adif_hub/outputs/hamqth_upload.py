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

Once the logs are loaded, every QSO without an upload status is looked up with
https://www.hamqth.com/api/v2/verify (one QSO per request, no login).  Found
ones are marked, missing ones go into the upload queue.  The results are kept
in hamqth_tracking.db next to the store, so a rebuild does not ask again.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.adif_modes import tracking_mode
from ..core.qso import QSO
from ..core.merge_rules import _source_tier
from .base import REJECTED, UploadOutput, own_contact

log = logging.getLogger(__name__)

_API_URL = "https://www.hamqth.com/qso_realtime.php"
_PRG_NAME = "ADIF-Hub"
_VERIFY_URL = "https://www.hamqth.com/api/v2/verify"
_DELAY_S = 1.0          # between two requests: the service is free
_MAX_ERRORS = 5         # consecutive lookup errors before giving up for now


def _track_key(qso: QSO) -> str:
    day = qso.qso_date.strftime("%Y%m%d") if qso.qso_date else ""
    at = qso.time_on.strftime("%H%M") if qso.time_on else ""
    return f"{qso.call}|{day}|{at}|{qso.band}|{tracking_mode(qso.mode)}".upper()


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
        self._track_lock = threading.Lock()
        self._track = sqlite3.connect(
            str(Path(hub.store.db_path).parent / "hamqth_tracking.db"),
            check_same_thread=False)
        with self._track_lock, self._track:
            self._track.execute("CREATE TABLE IF NOT EXISTS known "
                                "(key TEXT PRIMARY KEY, state TEXT, day TEXT)")
        self._sync_requested = False
        self._set_status(SourceStatus.ACTIVE, "HamQTH.com")
        self._thread = threading.Thread(
            target=self._worker, name="hamqth-uploader", daemon=True
        )
        self._thread.start()

    @property
    def label(self) -> str:
        cs = f" {self.callsign}" if self.callsign else ""
        return f"HamQTH{cs}"

    def set_enabled(self, enabled: bool) -> None:
        super().set_enabled(enabled)
        if enabled and not self._sync_requested:
            self._sync_requested = True
            self.hub.on_loading_complete(self._sync)

    def handle(self, qso: QSO) -> None:
        if own_contact(qso, self.callsign):
            super().handle(qso)

    def _worker(self) -> None:
        def post(qso: QSO) -> bool:
            if not own_contact(qso, self.callsign):     # queued earlier
                return True
            done = self._post(qso)
            time.sleep(_DELAY_S)
            return done

        self._run_single(post)

    # ------------------------------------------------------------------
    # What HamQTH already has
    # ------------------------------------------------------------------

    def _remember(self, qso: QSO, state: str) -> None:
        with self._track_lock, self._track:
            self._track.execute(
                "INSERT OR REPLACE INTO known VALUES (?,?,?)",
                (_track_key(qso), state, date.today().strftime("%Y%m%d")))

    def _known(self, qso: QSO) -> tuple[str, str] | None:
        with self._track_lock:
            return self._track.execute(
                "SELECT state, day FROM known WHERE key=?",
                (_track_key(qso),)).fetchone()

    def _set_uploaded(self, qso: QSO, day: str = "") -> None:
        """Set the status and the HamQTH source badge: HamQTH has this QSO."""
        fields = {"hamqth_qso_upload_status": "Y"}
        if day:
            fields["hamqth_qso_upload_date"] = day
        self.hub.post_status(qso, fields, source="HamQTH")

    def _mark_uploaded(self, qso: QSO) -> None:
        self._remember(qso, "uploaded")
        self._set_uploaded(qso, date.today().strftime("%Y%m%d"))

    def _verify(self, qso: QSO, with_mode: bool) -> dict:
        params = {"mycall": qso.call, "hiscall": self.callsign,
                  "date": qso.qso_date.isoformat(), "band": qso.band.upper()}
        if with_mode:
            params["mode"] = tracking_mode(qso.mode).upper()
        request = urllib.request.Request(
            _VERIFY_URL + "?" + urllib.parse.urlencode(params),
            headers={"User-Agent": _PRG_NAME})
        with urllib.request.urlopen(request, timeout=self.timeout) as resp:
            return json.load(resp)

    def _sync(self) -> None:
        """Mark what HamQTH has and queue the rest for upload."""
        try:
            if self.callsign:
                self._compare()
        except Exception:
            log.exception("HamQTH: Abgleich fehlgeschlagen")
        finally:
            self._sync_requested = False

    def _compare(self) -> None:
        qsos = [q for q in self.hub.store.get_all()
                if q.qso_date and q.band
                # other station callsigns have logs of their own
                and (q.station_callsign or self.callsign).upper() == self.callsign]
        same_day: dict[tuple, int] = {}
        for q in qsos:
            key = (q.call.upper(), q.qso_date, q.band.lower())
            same_day[key] = same_day.get(key, 0) + 1
        errors = 0
        for number, qso in enumerate(qsos, 1):
            if not self._enabled:
                return
            known = self._known(qso)
            marked = qso.hamqth_qso_upload_status == "Y"
            badged = "HamQTH" in (qso._source or "").split("+")
            if known:
                state, day = known
                if state != "rejected" and not (marked and badged):
                    self._set_uploaded(qso, "" if marked or state == "found" else day)
                continue
            if marked:
                if not badged:
                    self._set_uploaded(qso)
                continue
            # The mode only matters if there are several QSOs to tell apart;
            # logs do not all name it alike.
            several = same_day[(qso.call.upper(), qso.qso_date, qso.band.lower())] > 1
            try:
                answer = self._verify(qso, with_mode=several)
                errors = 0
            except (OSError, ValueError) as exc:
                errors += 1
                log.warning("HamQTH: Abfrage für %s fehlgeschlagen: %s", qso.call, exc)
                if errors >= _MAX_ERRORS:
                    self._set_error(f"Abgleich abgebrochen: {exc}"[:100])
                    return
                time.sleep(_DELAY_S * 10)
                continue
            if not answer.get("log"):
                self._set_error(f"Kein HamQTH-Log für {self.callsign}")
                return
            if answer.get("found"):
                self._remember(qso, "found")
                self._set_uploaded(qso)
            elif _source_tier(qso._source or "") == 3:
                # Only known to online services (band or call may be wrong):
                # not ours to copy.  Drop what an earlier version queued.
                self._pending.remove(self.output_id, qso)
            elif self.hub.upload_state(qso) != "deleted":
                self._pending.add(self.output_id, qso)
                self._enqueue(qso)
            if number % 25 == 0:
                self._set_active(f"Abgleich {number}/{len(qsos)}")
            time.sleep(_DELAY_S)
        self._set_active(f"Abgleich fertig, {self._uploaded} hochgeladen")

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
        done = False
        # HamQTH answers in plain text; a web page is from something else
        if http_status == 200 and body.startswith("<"):
            log.error("HamQTH: unerwartete Antwort: %s", body[:200])
            self._set_error("Unerwartete Antwort statt HamQTH")
        elif http_status == 200:
            done = True
            self._uploaded += 1
            log.info("HamQTH: logged %s", qso)
            self._mark_uploaded(qso)
            self._set_active(f"{self._uploaded} hochgeladen")
        elif http_status == 403:
            log.error("HamQTH: Authentifizierungsfehler: %s", body)
            self._set_error(f"Auth-Fehler: {body[:100]}")
        elif http_status == 400:
            if "duplicate" in body.lower() or "already exist" in body.lower():
                done = True
                log.debug("HamQTH: duplicate skipped: %s", qso)
                self._mark_uploaded(qso)
                self._set_active(f"{self._uploaded} hochgeladen")
            else:
                log.warning("HamQTH: QSO abgelehnt: %s", body)
                self._remember(qso, "rejected")
                self._set_error(f"{REJECTED}{body[:100]}")
        else:
            log.error("HamQTH upload failed (HTTP %d): %s", http_status, body)
            self._set_error(f"HTTP {http_status}: {body[:100]}")
        # A rejected record waits for the user, anything else is retried.
        return done
