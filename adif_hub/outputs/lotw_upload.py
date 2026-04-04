"""Output: upload QSOs to LoTW via tqsl command-line tool.

Queues QSOs and periodically signs+uploads them using tqsl.
"""

from __future__ import annotations

import logging
import queue
import subprocess
import tempfile
import threading
from pathlib import Path

from ..core.adif_parser import AdifWriter
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseOutput

log = logging.getLogger(__name__)


class LotwUploadOutput(BaseOutput):
    """Batches QSOs and uploads them to LoTW using tqsl."""

    remote: bool = True   # internet upload

    def __init__(self,
                 hub: AdifHub,
                 station_location: str,
                 tqsl_path: str = "tqsl",
                 batch_size: int = 1,
                 batch_timeout_s: float = 5.0) -> None:
        super().__init__(hub, "lotw_upload")
        self.station_location = station_location
        self.tqsl_path = tqsl_path
        self.batch_size = batch_size
        self.batch_timeout = batch_timeout_s
        self._queue: queue.Queue[QSO] = queue.Queue()
        self._uploaded = 0
        self._set_status(SourceStatus.ACTIVE, station_location)
        self._thread = threading.Thread(
            target=self._worker, name="lotw-uploader", daemon=True
        )
        self._thread.start()

    @property
    def label(self) -> str:
        return f"LoTW Upload ({self.station_location})"

    def handle(self, qso: QSO) -> None:
        # Only upload genuinely new QSOs, not merged updates or history loads.
        if not qso._live:
            return
        self._queue.put(qso)

    def _worker(self) -> None:
        batch: list[QSO] = []
        while True:
            try:
                qso = self._queue.get(timeout=self.batch_timeout)
                batch.append(qso)
                if len(batch) >= self.batch_size:
                    self._upload(batch)
                    batch = []
            except queue.Empty:
                if batch:
                    self._upload(batch)
                    batch = []

    def _upload(self, qsos: list[QSO]) -> None:
        log.info("LoTW upload: %d QSO(s)", len(qsos))
        self._set_status(SourceStatus.CONNECTING,
                         f"Lade {len(qsos)} QSO(s) hoch…")
        adif_text = AdifWriter.write_string(qsos, program_id="ADIF Hub")
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".adi", delete=False, encoding="utf-8"
        ) as tmp:
            tmp.write(adif_text)
            tmp_path = tmp.name
        try:
            cmd = [
                self.tqsl_path,
                "-x",
                "-l", self.station_location,
                "-d",
                tmp_path,
            ]
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=60,
            )
            if result.returncode == 0:
                self._uploaded += len(qsos)
                self._set_active(f"{self._uploaded} hochgeladen")
                log.info("LoTW upload OK: %s", result.stdout.strip())
            else:
                msg = result.stderr.strip() or f"rc={result.returncode}"
                self._set_error(msg)
                log.error("LoTW upload failed (%s)", msg)
        except subprocess.TimeoutExpired:
            self._set_error("Timeout")
            log.error("LoTW upload timed out")
        except FileNotFoundError:
            self._set_error(f"tqsl nicht gefunden: {self.tqsl_path}")
            log.error("tqsl not found at: %s", self.tqsl_path)
        except Exception as exc:
            self._set_error(str(exc))
            log.exception("LoTW upload error")
        finally:
            Path(tmp_path).unlink(missing_ok=True)
