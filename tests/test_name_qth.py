"""Name and QTH of new QSOs are completed before they reach the outputs."""
import datetime as dt
import threading

from adif_hub.builder import build_outputs
from adif_hub.core.completer import NameQthCompleter, fill_missing
from adif_hub.core.hub import AdifHub
from adif_hub.core.qso import QSO


class Lookup:
    def __init__(self, data=None, error=None):
        self.data, self.error, self.calls = data or {}, error, []

    def lookup(self, call):
        self.calls.append(call)
        if self.error:
            raise self.error
        return self.data.get(call, {})


def _qso(call="DL1ABC", live=True, **fields):
    qso = QSO(call=call, band="40m", mode="FT4", qso_date=dt.date(2027, 1, 2),
              time_on=dt.time(13, 0), **fields)
    qso._live = live
    return qso


def _dispatched(tmp_path, lookup, qso):
    hub = AdifHub(db_path=tmp_path / "qsos.db")
    hub.completer = NameQthCompleter(lookup)
    seen = []
    hub.add_output(seen.append)
    hub._dispatch(qso)
    return seen[0]


def test_new_qso_reaches_outputs_completed(tmp_path):
    lookup = Lookup({"DL1ABC": {"name": "Hans Meier", "qth": "Oelde"}})
    stored = _dispatched(tmp_path, lookup, _qso())
    assert (stored.name, stored.qth) == ("Hans Meier", "Oelde")


def test_logged_values_are_kept(tmp_path):
    lookup = Lookup({"DL1ABC": {"name": "Hans Meier", "qth": "Oelde"}})
    stored = _dispatched(tmp_path, lookup, _qso(name="Hansi"))
    assert (stored.name, stored.qth) == ("Hansi", "Oelde")


def test_imported_history_is_not_looked_up(tmp_path):
    lookup = Lookup()
    _dispatched(tmp_path, lookup, _qso(live=False))
    assert lookup.calls == []


def test_failure_keeps_the_qso_and_pauses(tmp_path):
    lookup = Lookup(error=OSError("offline"))
    complete = NameQthCompleter(lookup)
    complete(_qso())
    complete(_qso("DL2XYZ"))
    assert lookup.calls == ["DL1ABC"]
    assert _dispatched(tmp_path, lookup, _qso()).call == "DL1ABC"


def test_portable_call_takes_only_the_name():
    lookup = Lookup({"DL1ABC": {"name": "Hans", "qth": "Oelde"}})
    qso = _qso("DL1ABC/P")
    NameQthCompleter(lookup)(qso)
    assert (qso.name, qso.qth) == ("Hans", "")


def test_switched_on_only_with_option_and_login(tmp_path):
    hub = AdifHub(db_path=tmp_path / "qsos.db")
    off = {"adif_file": {"enabled": False}, "udp_feed": {"enabled": False}}
    login = {"username": "u", "password": "p"}
    build_outputs({"outputs": off, "sources": {"qrz_logbook": login}}, hub)
    assert hub.completer is None
    login["complete_qsos"] = True
    build_outputs({"outputs": off, "sources": {"qrz_logbook": login}}, hub)
    assert hub.completer is not None


def _fill(hub, lookup, stop=None):
    seen = []
    error = fill_missing(
        hub.store, lookup, hub.store.get_all(), stop=stop or threading.Event(),
        on_updated=seen.append, on_progress=lambda *a: None, pause_s=0)
    return error, seen


def test_fill_missing_asks_once_and_keeps_values(tmp_path):
    hub = AdifHub(db_path=tmp_path / "qsos.db")
    hub.store.insert_or_merge(_qso(name="Hansi"))
    second = _qso()
    second.band = "20m"
    hub.store.insert_or_merge(second)
    hub.store.insert_or_merge(_qso("DL2XYZ", name="A", qth="B"))
    lookup = Lookup({"DL1ABC": {"name": "Hans", "qth": "Oelde", "email": "x@y"}})
    error, seen = _fill(hub, lookup)
    assert error == "" and len(seen) == 2 and lookup.calls == ["DL1ABC"]
    rows = [q for q in hub.store.get_all() if q.call == "DL1ABC"]
    assert sorted((q.name, q.qth, q.email) for q in rows) == [
        ("Hans", "Oelde", ""), ("Hansi", "Oelde", "")]


def test_fill_missing_gives_up(tmp_path):
    hub = AdifHub(db_path=tmp_path / "qsos.db")
    for n in range(8):
        hub.store.insert_or_merge(_qso(f"DL{n}ABC"))
    refused = Lookup(error=PermissionError("Anmeldung"))
    assert _fill(hub, refused)[0] == "Anmeldung" and len(refused.calls) == 1
    offline = Lookup(error=OSError("offline"))
    assert "offline" in _fill(hub, offline)[0] and len(offline.calls) == 5
    stop = threading.Event()
    stop.set()
    assert _fill(hub, Lookup(), stop) == ("", [])
