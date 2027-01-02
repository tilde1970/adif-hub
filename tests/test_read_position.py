"""A read position is saved only once the QSOs before it are stored."""
import datetime as dt
import sqlite3
import time

from adif_hub.core.hub import AdifHub
from adif_hub.core.qso import QSO


def _qso(call):
    return QSO(call=call, band="20m", mode="FT8", qso_date=dt.date(2026, 1, 1),
               time_on=dt.time(1, 0), _source="QRZ.com")


def _wait(done):
    for _ in range(200):
        if done():
            return True
        time.sleep(0.01)
    return False


def test_saved_after_the_qsos(tmp_path):
    hub = AdifHub(db_path=tmp_path / "q.db")
    seen = []
    hub.start()
    hub.post(_qso("DL1AAA"))
    hub.after_stored(lambda: seen.append(len(hub.store.get_all())))
    assert _wait(lambda: seen) and seen == [1]
    hub.stop()


def test_not_saved_if_a_qso_was_lost(tmp_path, monkeypatch):
    hub = AdifHub(db_path=tmp_path / "q.db")

    def fail(_qso):
        raise sqlite3.DatabaseError("broken")

    monkeypatch.setattr(hub.store, "insert_or_merge", fail)
    seen, done = [], []
    hub.start()
    hub.post(_qso("DL1AAA"))
    hub.after_stored(lambda: seen.append(1))
    hub._queue.put(lambda: done.append(1))
    assert _wait(lambda: done) and not seen
    hub.stop()
    hub.after_stored(lambda: seen.append(1))    # a late source after stop
    assert not seen
