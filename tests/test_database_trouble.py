"""A locked database delays a QSO; a failed clean-up changes nothing."""
import datetime as dt
import sqlite3
import time

import pytest

from adif_hub.core import hub as hub_module
from adif_hub.core.hub import AdifHub
from adif_hub.core.qso import QSO
from adif_hub.core.store import QsoStore


def _qso(minute=0):
    return QSO(call="DL1AAA", qso_date=dt.date(2026, 1, 1),
               time_on=dt.time(1, minute), band="20m", mode="FT8")


def test_locked_database_does_not_lose_the_qso(tmp_path, monkeypatch):
    monkeypatch.setattr(hub_module, "_RETRY_FIRST_S", 0.02)
    hub = AdifHub(db_path=tmp_path / "q.db")
    hub.store._conn.execute("PRAGMA busy_timeout=10")
    other = sqlite3.connect(tmp_path / "q.db")
    other.execute("BEGIN IMMEDIATE")
    hub.start()
    try:
        hub.post(_qso())
        time.sleep(0.2)
        other.rollback()
        end = time.monotonic() + 5
        while not hub.store.count() and time.monotonic() < end:
            time.sleep(0.02)
        assert hub.store.count() == 1
    finally:
        hub.stop()


def test_failed_clean_up_changes_nothing(tmp_path, monkeypatch):
    store = QsoStore(tmp_path / "q.db", time_window_s=1)
    store.insert_or_merge(_qso(0))
    store.insert_or_merge(_qso(1))
    store.time_window_s = 120

    def broken(*_):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(store, "_update", broken)
    with pytest.raises(sqlite3.OperationalError):
        store.deduplicate()
    assert store.count() == 2
    monkeypatch.undo()
    assert store.deduplicate() == 1 and store.count() == 1
