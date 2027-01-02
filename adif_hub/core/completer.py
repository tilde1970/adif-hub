"""Fill in name and QTH of a newly logged QSO from QRZ.com."""

from __future__ import annotations

import logging
import time

from .qso import QSO

log = logging.getLogger(__name__)

_FIELDS = ("name", "qth")
_PAUSE_S = 300  # after a failure: do not hold up every further QSO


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
                data = self._lookup.lookup(call)
                home = max(call.split("/"), key=len)
                if not data and home != call:
                    # DL1ABC/P has no page of its own; only the name carries over
                    data = {k: v for k, v in self._lookup.lookup(home).items()
                            if k == "name"}
                self._cache[call] = data
        except Exception as exc:    # the QSO must be stored in any case
            log.warning("QRZ.com-Abfrage für %s fehlgeschlagen: %s", call, exc)
            self._pause_until = time.monotonic() + _PAUSE_S
            return
        for field in _FIELDS:
            if not getattr(qso, field) and data.get(field):
                setattr(qso, field, data[field])
