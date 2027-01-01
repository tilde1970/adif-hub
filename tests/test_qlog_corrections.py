"""Corrections made in QLog must move the record, not add a second one."""

import functools
import sqlite3
import threading
import time

import pytest

from adif_hub.core.hub import AdifHub
from adif_hub.sources.qlog import QlogSource

_COLUMNS = ("id", "start_time", "callsign", "band", "mode", "submode",
            "station_callsign", "my_gridsquare", "sat_name", "prop_mode")


class _Qlog:
    def __init__(self, path):
        self.path = path
        self.run(f"CREATE TABLE contacts (id INTEGER PRIMARY KEY, "
                 f"{', '.join(_COLUMNS[1:])})")

    def run(self, sql, args=()):
        with sqlite3.connect(self.path) as conn:
            conn.execute(sql, args)
        conn.close()

    def log(self, call, start="2026-05-01T12:00:00Z", **kw):
        row = {"callsign": call, "start_time": start, "band": "20m",
               "mode": "SSB", "station_callsign": "DL1ABC",
               "my_gridsquare": "JO31", **kw}
        self.run(f"INSERT INTO contacts ({', '.join(row)}) VALUES "
                 f"({', '.join('?' * len(row))})", list(row.values()))

    def edit(self, **kw):
        self.run("UPDATE contacts SET " + ", ".join(f"{k}=?" for k in kw),
                 list(kw.values()))


def _wait(condition, seconds=5.0):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


class _Session:
    """One run of the Hub reading the QLog database."""

    def __init__(self, tmp_path, qlog):
        self.hub = AdifHub(tmp_path / "hub.db")
        self.posted = []
        self.hub.add_output(self.posted.append)
        self.hub.start()
        self.source = QlogSource(self.hub, qlog.path, poll_interval=0.02)

    def __enter__(self):
        self.source.start()
        _wait(lambda: self.source._poll_count > 1)
        self.settle()
        return self

    def settle(self):
        """Wait until the source has polled again and the hub is idle."""
        polls = self.source._poll_count
        _wait(lambda: self.source._poll_count > polls + 2)
        done = threading.Event()        # behind everything posted so far
        self.hub._queue.put(functools.partial(done.set))
        assert done.wait(5)

    def rows(self):
        return [(q.call, q.mode, q.station_callsign, q.my_gridsquare)
                for q in self.hub.store.get_all()]

    def __exit__(self, *exc):
        self.source.stop()
        self.hub.stop()


CORRECTIONS = {
    "mode": {"mode": "CW"},
    "own_call": {"station_callsign": "DL1ABC/P"},
    "own_grid": {"my_gridsquare": "JN49"},
    "call_and_mode": {"callsign": "DL2XYY", "mode": "CW"},
}
EXPECTED = {
    "mode": ("DL2XYZ", "CW", "DL1ABC", "JO31"),
    "own_call": ("DL2XYZ", "SSB", "DL1ABC/P", "JO31"),
    "own_grid": ("DL2XYZ", "SSB", "DL1ABC", "JN49"),
    "call_and_mode": ("DL2XYY", "CW", "DL1ABC", "JO31"),
}


@pytest.fixture
def qlog(tmp_path):
    return _Qlog(tmp_path / "qlog.db")


@pytest.mark.parametrize("name", CORRECTIONS)
def test_correction_while_running(tmp_path, qlog, name):
    qlog.log("DL2XYZ")
    with _Session(tmp_path, qlog) as run:
        qlog.edit(**CORRECTIONS[name])
        run.settle()
        assert run.rows() == [EXPECTED[name]]


@pytest.mark.parametrize("name", CORRECTIONS)
def test_correction_while_the_hub_was_closed(tmp_path, qlog, name):
    qlog.log("DL2XYZ")
    with _Session(tmp_path, qlog):
        pass
    qlog.edit(**CORRECTIONS[name])
    with _Session(tmp_path, qlog) as run:
        assert run.rows() == [EXPECTED[name]]
        assert not [q for q in run.posted if q._live or q._catchup], \
            "a correction is not a new QSO for the uploads"


@pytest.mark.parametrize("closed", [False, True])
def test_a_reused_contact_id_is_a_new_qso(tmp_path, qlog, closed):
    qlog.log("DL2XYZ")
    new = dict(start="2026-05-02T09:00:00Z")
    if closed:
        with _Session(tmp_path, qlog):
            pass
        qlog.run("DELETE FROM contacts")
        qlog.log("G4AAA", **new)        # gets the same id again
        with _Session(tmp_path, qlog) as run:
            calls = [r[0] for r in run.rows()]
    else:
        with _Session(tmp_path, qlog) as run:
            qlog.run("DELETE FROM contacts")
            qlog.log("G4AAA", **new)
            run.settle()
            calls = [r[0] for r in run.rows()]
    assert calls == ["DL2XYZ", "G4AAA"]
