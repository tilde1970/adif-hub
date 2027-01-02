"""An online service with another own locator is not a second contact."""
import datetime as dt

import pytest

from adif_hub.core.qso import QSO
from adif_hub.core.store import QsoStore


def _qso(source, grid, minute=0, **kw):
    q = QSO(call="DL1AAA", qso_date=dt.date(2026, 1, 1), time_on=dt.time(12, minute),
            band="20m", mode="FT8", my_gridsquare=grid, _source=source)
    for name, value in kw.items():
        setattr(q, name, value)
    return q


@pytest.mark.parametrize("catchup", [False, True])
def test_one_row_and_the_logged_locator_in_either_order(tmp_path, catchup):
    first = QsoStore(tmp_path / "a.db")
    first.insert_or_merge(_qso("QLog", "JO31AA"))
    first.insert_or_merge(_qso("LoTW", "JO41CT", 1, lotw_qsl_rcvd="Y"))
    second = QsoStore(tmp_path / "b.db")
    second.insert_or_merge(_qso("LoTW", "JO41CT", lotw_qsl_rcvd="Y"))
    logged = _qso("QLog", "JO31AA", 1)
    logged._catchup = catchup
    second.insert_or_merge(logged)
    for store in (first, second):
        rows = store.get_all()
        assert [(r.my_gridsquare, r.lotw_qsl_rcvd) for r in rows] == [("JO31AA", "Y")]


def test_two_logged_locators_or_another_call_sign_stay_apart(tmp_path):
    store = QsoStore(tmp_path / "q.db")
    store.insert_or_merge(_qso("QLog", "JO31AA", station_callsign="DL4ABC/P"))
    store.insert_or_merge(_qso("WSJT-X", "JO41CT", station_callsign="DL4ABC/P"))
    store.insert_or_merge(_qso("LoTW", "JO62AA", station_callsign="DL4ABC"))
    assert store.count() == 3
    assert store.deduplicate() == 0


def test_cleanup_merges_rows_that_are_already_there(tmp_path):
    store = QsoStore(tmp_path / "q.db")
    for source, grid in (("QLog", "JO31AA"), ("LoTW", "JO41CT")):
        q = _qso(source, grid)
        store._insert(q, tier=2 if source == "QLog" else 3)
    store._conn.commit()
    assert store.deduplicate() == 1
    assert [r.my_gridsquare for r in store.get_all()] == ["JO31AA"]
