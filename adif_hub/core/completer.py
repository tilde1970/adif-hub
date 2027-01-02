"""Fill in name and QTH of QSOs from QRZ.com."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from .qso import QSO
from .store import QsoStore

log = logging.getLogger(__name__)

_FIELDS = ("name", "qth")
_PAUSE_S = 300  # after a failure: do not hold up every further QSO
_MAX_FAILURES = 5   # in a row: then the service or the net is gone


def _name_qth(lookup, call: str) -> dict[str, str]:
    """What the service knows about *call* (upper case)."""
    data = lookup.lookup(call)
    home = max(call.split("/"), key=len)
    if not data and home != call:
        # DL1ABC/P has no page of its own; only the name carries over
        data = {k: v for k, v in lookup.lookup(home).items() if k == "name"}
    return {k: v for k, v in data.items() if k in _FIELDS and v}


def incomplete(qsos: list[QSO]) -> list[QSO]:
    """The QSOs that lack name or QTH."""
    return [q for q in qsos
            if q.call and not all(getattr(q, f) for f in _FIELDS)]


def fill_missing(store: QsoStore, lookup, qsos: list[QSO], *,
                 stop: threading.Event,
                 on_updated: Callable[[QSO], None],
                 on_progress: Callable[[int, int], None],
                 pause_s: float = 0.2) -> str:
    """Complete name and QTH of stored QSOs, asking once per call.

    Only empty fields are written, call by call, so that what is done stays
    done.  Returns why it gave up, or "".
    """
    by_call: dict[str, list[QSO]] = {}
    for qso in incomplete(qsos):
        by_call.setdefault(qso.call.upper(), []).append(qso)
    failures = 0
    for done, (call, records) in enumerate(by_call.items(), 1):
        if stop.is_set():
            break
        try:
            data = _name_qth(lookup, call)
            failures = 0
        except PermissionError as exc:      # wrong login: no use going on
            return str(exc)
        except Exception as exc:
            log.warning("QRZ.com-Abfrage für %s fehlgeschlagen: %s", call, exc)
            failures += 1
            if failures >= _MAX_FAILURES:
                return f"{failures} Abfragen nacheinander fehlgeschlagen: {exc}"
            data = {}
        if data and not stop.is_set():
            for qso in records:
                updated = store.fill_empty(qso._db_id, data)
                if updated is not None:
                    on_updated(updated)
        on_progress(done, len(by_call))
        stop.wait(pause_s)
    return ""


class NameQthCompleter:
    """Called by the hub before a new QSO is stored and passed to the outputs.

    *lookup* offers lookup(call) → dict, like QrzXmlLookup.
    """

    def __init__(self, lookup) -> None:
        self._lookup = lookup
        self._cache: dict[str, dict[str, str]] = {}
        self._pause_until = 0.0

    def __call__(self, qso: QSO) -> None:
        call = (qso.call or "").upper()
        if not call or all(getattr(qso, f) for f in _FIELDS):
            return
        if time.monotonic() < self._pause_until:
            return
        try:
            data = self._cache.get(call)
            if data is None:
                data = self._cache[call] = _name_qth(self._lookup, call)
        except Exception as exc:    # the QSO must be stored in any case
            log.warning("QRZ.com-Abfrage für %s fehlgeschlagen: %s", call, exc)
            self._pause_until = time.monotonic() + _PAUSE_S
            return
        for field in _FIELDS:
            if not getattr(qso, field) and data.get(field):
                setattr(qso, field, data[field])
