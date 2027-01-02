"""A serial number corrected in the logbook changes the row, it adds none."""
import datetime as dt

from adif_hub.core.qso import QSO
from adif_hub.core.store import QsoStore


def _qso(stx, origin="1"):
    q = QSO(call="DL1AAA", qso_date=dt.date(2026, 5, 1), time_on=dt.time(10, 0),
            band="20m", mode="CW", stx=stx, _source="QLog")
    q._origin = origin
    return q


def test_corrected_serial_number(tmp_path):
    store = QsoStore(tmp_path / "q.db")
    store.insert_or_merge(_qso("001"))
    changed = _qso("002")
    changed._previous = store.origins("QLog")["1"]
    store.insert_or_merge(changed)
    assert [q.stx for q in store.get_all()] == ["002"]
