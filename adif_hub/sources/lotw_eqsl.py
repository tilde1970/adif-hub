"""LoTW and eQSL API sources — fetch confirmed QSOs periodically.

LoTW:  HTTPS query to lotw.arrl.org/lotwuser/lotwreport.adi
eQSL:  HTTPS query to www.eqsl.cc/qslcard/DownloadInBox.cfm
"""

from __future__ import annotations

import logging
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from ..core.adif_parser import AdifParser
from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .base import BaseSource

log = logging.getLogger(__name__)

_LOTW_URL = "https://lotw.arrl.org/lotwuser/lotwreport.adi"
_EQSL_URL = "https://www.eqsl.cc/qslcard/DownloadInBox.cfm"


class LotwSource(BaseSource):
    """Periodically fetches confirmed QSLs from LoTW."""

    def __init__(self, hub: AdifHub,
                 username: str,
                 password: str,
                 qso_query: bool = True,
                 qsl_only: bool = True,
                 since_days: int = 30,
                 poll_hours: float = 6.0) -> None:
        super().__init__(hub, "lotw")
        self.username = username
        self.password = password
        self.qso_query = qso_query
        self.qsl_only = qsl_only
        self.since_days = since_days
        self.poll_hours = poll_hours
        self._thread: threading.Thread | None = None

    @property
    def label(self) -> str:
        return f"LoTW ({self.username})"

    def _start(self) -> None:
        self._thread = threading.Thread(
            target=self._run, name="lotw-poller", daemon=True
        )
        self._thread.start()

    def _stop(self) -> None:
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while self._active:
            self._fetch()
            time.sleep(self.poll_hours * 3600)

    def _fetch(self) -> None:
        self._set_status(SourceStatus.CONNECTING, "Fetching…")
        since = (datetime.utcnow() - timedelta(days=self.since_days)
                 ).strftime("%Y-%m-%d")
        params = {
            "login": self.username,
            "password": self.password,
            "qso_query": "1" if self.qso_query else "0",
            "qso_qslsince": since,
            "qso_rcvd": "yes" if self.qsl_only else "no",
            "qso_mydetail": "yes",
            "qso_qsldetail": "yes",
        }
        url = _LOTW_URL + "?" + urllib.parse.urlencode(params)
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                data = resp.read().decode("utf-8", errors="replace")
            count = 0
            for qso in AdifParser.stream_string(data, source="LoTW"):
                qso.lotw_qsl_rcvd = "Y"
                self.hub.post(qso)
                count += 1
            log.info("LoTW: fetched %d QSLs", count)
            self._set_active()
        except Exception as exc:
            log.exception("LoTW fetch error")
            self._set_error(str(exc))


class EqslSource(BaseSource):
    """Periodically fetches incoming QSLs from eQSL.cc."""

    def __init__(self, hub: AdifHub,
                 username: str,
                 password: str,
                 since_days: int = 30,
                 poll_hours: float = 6.0) -> None:
        super().__init__(hub, "eqsl")
        self.username = username
        self.password = password
        self.since_days = since_days
        self.poll_hours = poll_hours
        self._thread: threading.Thread | None = None

    @property
    def label(self) -> str:
        return f"eQSL ({self.username})"

    def _start(self) -> None:
        self._thread = threading.Thread(
            target=self._run, name="eqsl-poller", daemon=True
        )
        self._thread.start()

    def _stop(self) -> None:
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while self._active:
            self._fetch()
            time.sleep(self.poll_hours * 3600)

    def _fetch(self) -> None:
        self._set_status(SourceStatus.CONNECTING, "Fetching…")
        since = (datetime.utcnow() - timedelta(days=self.since_days)
                 ).strftime("%Y-%m-%d")
        params = {
            "UserName": self.username,
            "Password": self.password,
            "RcvdSince": since,
        }
        url = _EQSL_URL + "?" + urllib.parse.urlencode(params)
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                data = resp.read().decode("utf-8", errors="replace")
            count = 0
            for qso in AdifParser.stream_string(data, source="eQSL"):
                qso.eqsl_qsl_rcvd = "Y"
                self.hub.post(qso)
                count += 1
            log.info("eQSL: fetched %d QSLs", count)
            self._set_active()
        except Exception as exc:
            log.exception("eQSL fetch error")
            self._set_error(str(exc))
