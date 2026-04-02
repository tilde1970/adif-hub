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
from ..core.qso import QSO
from .base import BaseOutput

log = logging.getLogger(__name__)


class LotwUploadOutput(BaseOutput):
    """Batches QSOs and uploads them to LoTW using tqsl."""

    def __init__(self,
                 station_location: str,
                 tqsl_path: str = "tqsl",
                 batch_size: int = 1,
                 batch_timeout_s: float = 5.0) -> None:
        """
        Args:
            station_location: tqsl station location name
            tqsl_path: path to tqsl binary
            batch_size: upload when this many QSOs queued
            batch_timeout_s: or after this many seconds
        """
        self.station_location = station_location
        self.tqsl_path = tqsl_path
        self.batch_size = batch_size
        self.batch_timeout = batch_timeout_s
        self._queue: queue.Queue[QSO] = queue.Queue()
        self._thread = threading.Thread(
            target=self._worker, name="lotw-uploader", daemon=True
        )
        self._thread.start()

    def handle(self, qso: QSO) -> None:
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
        adif_text = AdifWriter.write_string(qsos, program_id="ADIF Hub")
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".adi", delete=False, encoding="utf-8"
        ) as tmp:
            tmp.write(adif_text)
            tmp_path = tmp.name

        try:
            cmd = [
                self.tqsl_path,
                "-x",                          # suppress GUI
                "-l", self.station_location,   # station location
                "-d",                          # delete after upload
                tmp_path,
            ]
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=60,
            )
            if result.returncode == 0:
                log.info("LoTW upload OK: %s", result.stdout.strip())
            else:
                log.error("LoTW upload failed (rc=%d): %s",
                          result.returncode, result.stderr.strip())
        except subprocess.TimeoutExpired:
            log.error("LoTW upload timed out")
        except FileNotFoundError:
            log.error("tqsl not found at: %s", self.tqsl_path)
        except Exception:
            log.exception("LoTW upload error")
        finally:
            Path(tmp_path).unlink(missing_ok=True)
