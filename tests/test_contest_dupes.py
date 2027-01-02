"""A station worked twice in a contest stays two entries."""
import datetime as dt

from adif_hub.core.qso import QSO
from adif_hub.core.store import QsoStore


def _qso(minute, stx, srx="", source="QLog"):
    return QSO(call="DL1AAA", qso_date=dt.date(2026, 1, 1),
               time_on=dt.time(12, minute), band="2m", mode="SSB",
               stx=stx, srx=srx, _source=source)


def test_other_serial_number_is_another_contact(tmp_path):
    store = QsoStore(tmp_path / "q.db")
    assert store.insert_or_merge(_qso(0, "001", "17"))[1] == "inserted"
    assert store.insert_or_merge(_qso(1, "002", "18"))[1] == "inserted"
    assert store.count() == 2
    assert store.deduplicate() == 0


def test_same_or_missing_serial_number_still_merges(tmp_path):
    store = QsoStore(tmp_path / "q.db")
    store.insert_or_merge(_qso(0, "001", "17"))
    assert store.insert_or_merge(_qso(0, "1", "71", "Wavelog"))[1] != "inserted"
    assert store.insert_or_merge(_qso(0, "", "", "LoTW"))[1] != "inserted"
    assert store.count() == 1
