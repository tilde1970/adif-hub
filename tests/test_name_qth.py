"""Name and QTH of new QSOs are completed before they reach the outputs."""
import datetime as dt

from adif_hub.builder import build_outputs
from adif_hub.core.completer import NameQthCompleter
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
