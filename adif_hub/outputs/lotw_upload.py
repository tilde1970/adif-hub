"""Output: upload QSOs to LoTW via tqsl command-line tool.

Queues QSOs and periodically signs+uploads them using tqsl.

Headless / passphrase notes
---------------------------
When tqsl runs without a GUI it may block waiting for a certificate
passphrase.  Two mitigations are used simultaneously:

1. ``stdin=subprocess.DEVNULL`` — tqsl sees EOF immediately on stdin so
   interactive password prompts fail fast instead of hanging.
2. Optional ``passphrase`` config key — passed via ``-p`` to tqsl so the
   certificate can be unlocked non-interactively.

Security: the passphrase is stored in plaintext in config.yaml.  This is
only acceptable when the config file has restrictive permissions (chmod 600)
and the machine is single-user.  Alternatively leave ``passphrase`` empty
and ensure the certificate has *no* passphrase set in tqsl.
"""

from __future__ import annotations

import logging
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from ..core.station import Site, describe, select_site
from .base import REJECTED, RETRY_INTERVAL_S, UploadOutput

log = logging.getLogger(__name__)


def _system_env() -> dict[str, str]:
    """Environment for system programs.

    The packaged build points LD_LIBRARY_PATH at its own libraries, which
    breaks tqsl ("GLIBCXX_... not found").  PyInstaller keeps the original.
    """
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        env.pop("LD_LIBRARY_PATH", None)
        if original:
            env["LD_LIBRARY_PATH"] = original
    return env


def _default_tqsl_path() -> str:
    """Return the platform-appropriate default tqsl executable path."""
    if sys.platform == "win32":
        # tQSL installs to Program Files (x86) by default on Windows
        candidates = [
            Path(r"C:\Program Files (x86)\ARRL\tQSL\tqsl.exe"),
            Path(r"C:\Program Files\ARRL\tQSL\tqsl.exe"),
        ]
        for p in candidates:
            if p.exists():
                return str(p)
        return "tqsl.exe"   # fallback: hope it's on PATH
    return "tqsl"           # Linux/macOS: expected on PATH


# tqsl says this only in its diagnostic file, and there never translated
_DUPLICATES = re.compile(r"^(?:(\d+) duplicate QSO records|Duplicate QSO record)\s*$",
                         re.MULTILINE)


def _duplicates(trace: str) -> int:
    return sum(int(m[1] or 1) for m in _DUPLICATES.finditer(trace))


def _refusal(stderr: str) -> str:
    """The line of tqsl's output that says why a record was not signed."""
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    for i, line in enumerate(lines):
        if line.startswith("<") and i:
            return lines[i - 1]         # tqsl prints the record below it
    return lines[0].split(": ", 1)[-1] if lines else "ohne Begründung"


def _station_data_path() -> Path:
    """The file in which TQSL keeps its station locations."""
    if os.environ.get("TQSLDIR"):
        return Path(os.environ["TQSLDIR"]) / "station_data"
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", "")) / "TrustedQSL" / "station_data"
    return Path.home() / ".tqsl" / "station_data"


def _station_locations(path: Path) -> list[Site] | None:
    """[] if there is no such file, None if it cannot be read at the moment."""
    try:
        root = ET.parse(path).getroot()
    except FileNotFoundError:
        return []
    except (OSError, ET.ParseError) as exc:
        log.warning("TQSL station locations not readable: %s", exc)
        return None
    sites = []
    for entry in root.iter("StationData"):
        call = (entry.findtext("CALL") or "").strip()
        sites.append(Site(entry.get("name", ""),
                          "" if call.upper() in ("NONE", "[NONE]") else call,
                          (entry.findtext("GRIDSQUARE") or "").strip()))
    return sites


# Hard upper-bound for a single tqsl run.  Most uploads finish in < 10 s;
# 120 s leaves ample headroom for slow LoTW servers without blocking forever.
_TQSL_TIMEOUT = 120


class LotwUploadOutput(UploadOutput):
    """Batches QSOs and uploads them to LoTW using tqsl."""

    remote: bool = True   # internet upload

    def __init__(self,
                 hub: AdifHub,
                 station_location: str,
                 tqsl_path: str = "",
                 batch_size: int = 1,
                 batch_timeout_s: float = 5.0,
                 passphrase: str = "") -> None:
        super().__init__(hub, "lotw_upload")
        self.station_location = station_location
        self.tqsl_path = tqsl_path or _default_tqsl_path()
        self.batch_size = batch_size
        self.batch_timeout = batch_timeout_s
        self._passphrase = passphrase
        self.station_data = _station_data_path()
        self._uploaded = 0
        # Sticky flag set when tqsl reports an unrecoverable config error
        # (e.g. station_location not defined).  Further QSOs are rejected
        # in handle() until the user re-enables the output after fixing
        # the config — retrying would just burn every QSO in the queue.
        self._config_error: str = ""
        # one tqsl process at a time (worker and manual upload)
        self._tqsl_lock = threading.Lock()
        self._set_status(SourceStatus.ACTIVE, station_location)
        self._thread = threading.Thread(
            target=self._worker, name="lotw-uploader", daemon=True
        )
        self._thread.start()

    @property
    def label(self) -> str:
        return f"LoTW Upload ({self.station_location})"

    def _enqueue(self, qso: QSO) -> None:
        if self._config_error:
            log.warning("LoTW upload: %s bleibt ausstehend — %s",
                        qso.call, self._config_error)
            return
        super()._enqueue(qso)

    def waiting(self) -> list[tuple[QSO, str]]:
        entries = super().waiting()
        if self._config_error:
            return [(qso, error or self._config_error) for qso, error in entries]
        return entries

    def retry(self, keys: set[str] | None = None) -> None:
        self._config_error = ""     # the user may have fixed the configuration
        super().retry(keys)

    def set_enabled(self, enabled: bool) -> None:
        # Re-enabling clears the sticky config-error block so the user can
        # toggle the output off/on after correcting station_location in
        # the config dialog.
        if enabled and self._config_error:
            log.info("LoTW upload: Config-Fehler zurückgesetzt (%s)",
                     self._config_error)
            self._config_error = ""
        super().set_enabled(enabled)

    def _worker(self) -> None:
        batch: list[QSO] = []
        idle_since = time.monotonic()
        while True:
            try:
                qso = self._queue.get(timeout=self.batch_timeout)
                idle_since = time.monotonic()
                if not self._enabled:
                    continue
                batch.append(qso)
                if len(batch) < self.batch_size:
                    continue
            except queue.Empty:
                if not batch:
                    if (self._enabled and
                            time.monotonic() - idle_since > RETRY_INTERVAL_S):
                        idle_since = time.monotonic()
                        self._requeue_pending()
                    continue
            batch = [item for item in batch if not self._blocked(item)]
            if self._enabled and batch:
                groups, unplaced = self._by_location(batch)
                for item, reason in unplaced:
                    self._set_error(reason)
                    self._failed(item)
                for location, items in groups.items():
                    ok, refused = self._upload(items, location)
                    reasons = {id(item): reason for item, reason in refused}
                    for item in items:
                        if not ok:
                            self._failed(item)
                        elif id(item) in reasons:
                            self._set_error(reasons[id(item)])
                            self._failed(item)
                        else:
                            self._done(item)
            batch = []

    def _by_location(self, qsos: list[QSO]):
        """({station location: QSOs}, [(QSO without a location, reason)])"""
        sites = _station_locations(self.station_data)   # may just have changed
        groups: dict[str, list[QSO]] = {}
        unplaced: list[tuple[QSO, str]] = []
        for qso in qsos:
            if sites is None and (qso.station_callsign or qso.my_gridsquare):
                unplaced.append((qso, "TQSL-Standorte nicht lesbar — wird "
                                      "später erneut versucht"))
                continue
            location = select_site(qso, sites or [], self.station_location,
                                   tqsl=True)
            if location is None:
                reason = (f"{REJECTED}Kein TQSL-Standort für {describe(qso)} — "
                          "in TQSL anlegen, dann erneut versuchen")
                log.warning("LoTW upload: %s — %s", qso.call, reason)
                unplaced.append((qso, reason))
            else:
                groups.setdefault(location, []).append(qso)
        return groups, unplaced

    def upload_now(self, qsos: list[QSO], on_done=None) -> None:
        """Upload *qsos* on request (GUI), all in one tqsl run.

        Works for any stored QSO, also history.  LoTW skips duplicates.
        *on_done(ok, message)* is called from the upload thread.
        """
        def _work() -> None:
            groups, unplaced = self._by_location(qsos)
            ok = True
            messages = []
            for location, items in groups.items():
                sent, refused = self._upload(items, location)
                if not sent:
                    ok = False
                else:
                    kept = {id(qso) for qso, _ in refused}
                    for qso in items:
                        if id(qso) not in kept:
                            self._pending.remove(self.output_id, qso)
                    unplaced += refused
                messages.append(self._last_message)
            for qso, reason in unplaced:    # show up under "Wartende Uploads"
                self._pending.add(self.output_id, qso)
                self._set_error(reason)
                self._pending.set_error(self.output_id, qso, reason)
            if unplaced:
                ok = False
                messages.append(f"{len(unplaced)} QSO(s) nicht übertragen. "
                                + unplaced[0][1].removeprefix(REJECTED))
            if on_done:
                on_done(ok, "\n".join(messages))

        threading.Thread(target=_work, name="lotw-manual", daemon=True).start()

    def _upload(self, qsos: list[QSO], location: str
                ) -> tuple[bool, list[tuple[QSO, str]]]:
        """Sign and upload *qsos*.

        (False, []) if tqsl failed and all have to be tried again.  Otherwise
        (True, refused): those with the reason tqsl would not sign them; all
        others are at LoTW.
        """
        with self._tqsl_lock:
            self._last_message = ""
            refused: list[tuple[QSO, str]] = []
            if not self._send(qsos, location, refused):
                self._last_message = self.hub.get_output_status(self.output_id)[1]
                return False, []
            if len(refused) < len(qsos):
                self._last_message = (
                    f"{len(qsos) - len(refused)} QSO(s) an LoTW übertragen "
                    "oder schon früher übertragen.")
            self._set_status(SourceStatus.ACTIVE, f"{self._uploaded} hochgeladen")
            return True, refused

    def _send(self, qsos: list[QSO], location: str,
              refused: list[tuple[QSO, str]]) -> bool:
        result = self._run_tqsl(qsos, location)
        if result is None:
            return False
        code, stderr, duplicates = result
        # 8 = nothing, 9 = only a part was uploaded: duplicates, or records
        # tqsl would not sign.  The exit code does not tell which.
        if code == 0 or duplicates >= len(qsos):
            if code == 0:
                self._uploaded += len(qsos)
            for qso in qsos:
                self.hub.post_status(qso, {"lotw_qsl_sent": "Y"})
            return True
        if len(qsos) == 1:
            reason = f"{REJECTED}tqsl: {_refusal(stderr)}"[:200]
            log.warning("LoTW upload: %s — %s", qsos[0].call, reason)
            refused.append((qsos[0], reason))
            return True
        half = len(qsos) // 2       # narrow down which ones it is
        return (self._send(qsos[:half], location, refused)
                and self._send(qsos[half:], location, refused))

    def _run_tqsl(self, qsos: list[QSO], location: str
                  ) -> tuple[int, str, int] | None:
        """One tqsl run: (exit code, stderr, duplicates), None if it failed."""
        log.info("LoTW upload: %d QSO(s)", len(qsos))
        self._set_status(SourceStatus.CONNECTING,
                         f"Lade {len(qsos)} QSO(s) hoch…")
        adif_text = AdifWriter.write_string(qsos, program_id="ADIF Hub")
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".adi", delete=False, encoding="utf-8"
        ) as tmp:
            tmp.write(adif_text)
            tmp_path = tmp.name
        # private file: tqsl also notes its command line there
        handle, trace_path = tempfile.mkstemp(suffix=".log")
        os.close(handle)

        proc = None
        try:
            cmd = [
                self.tqsl_path,
                "-x",           # batch / no GUI dialogs
                "-u",           # upload (without it tqsl only signs)
                "-a", "compliant",   # skip duplicates / out-of-range QSOs
                "-l", location,
                "-t", trace_path,
                "-d",
                tmp_path,
            ]
            if self._passphrase:
                cmd += ["-p", self._passphrase]

            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,   # no interactive prompts
                env=_system_env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                stdout, stderr = proc.communicate(timeout=_TQSL_TIMEOUT)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()          # drain pipes after kill
                self._set_status(SourceStatus.ERROR,
                                 f"Timeout nach {_TQSL_TIMEOUT}s — "
                                 "Zertifikat-Passphrase erforderlich?")
                log.error("LoTW upload timed out after %ds", _TQSL_TIMEOUT)
                return None

            # 0 = uploaded, 8 = nothing to upload (duplicates / date range),
            # 9 = uploaded partly, the rest were duplicates / out of range.
            if proc.returncode in (0, 8, 9):
                log.info("LoTW upload rc=%d: %s", proc.returncode,
                         stderr.strip() or stdout.strip() or "(no output)")
                trace = Path(trace_path).read_text(errors="replace")
                return proc.returncode, stderr, _duplicates(trace)
            msg = stderr.strip() or stdout.strip() or f"rc={proc.returncode}"
            self._set_status(SourceStatus.ERROR, msg)
            log.error("LoTW upload failed: %s", msg)

        except FileNotFoundError:
            self._set_status(SourceStatus.ERROR,
                             f"tqsl nicht gefunden: {self.tqsl_path}")
            log.error("tqsl not found at: %s", self.tqsl_path)
        except Exception as exc:
            self._set_status(SourceStatus.ERROR, str(exc))
            log.exception("LoTW upload error")
        finally:
            if proc is not None and proc.poll() is None:
                proc.kill()             # last-resort cleanup
            Path(tmp_path).unlink(missing_ok=True)
            Path(trace_path).unlink(missing_ok=True)
        return None
