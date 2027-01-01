"""Online services often lack the portable suffix of a call."""

from datetime import date, time

import pytest

from adif_hub.core.qso import QSO
from adif_hub.core.store import QsoStore
from adif_hub.outputs import hrdlog_upload

from tests.test_wavelog_status import hub  # noqa: F401


def _qso(call, source, band="30m", mode="FT8", seconds=0, **kw):
    return QSO(call=call, band=band, mode=mode, qso_date=date(2019, 6, 23),
               time_on=time(15, 31, seconds), _source=source, **kw)


def _rows(store):
    return [(q.call, q.band, sorted(q._source.split("+"))) for q in store.get_all()]


@pytest.mark.parametrize("first,second", [
    (("OE/SQ5TDW/P", "QLog"), ("OE/SQ5TDW", "QRZ.com")),
    (("OE/SQ5TDW", "QRZ.com"), ("OE/SQ5TDW/P", "QLog")),
])
@pytest.mark.parametrize("catchup", [False, True])
def test_logged_call_wins(tmp_path, first, second, catchup):
    if catchup and second[1] != "QLog":
        pytest.skip("only local logs are read again")
    store = QsoStore(tmp_path / "q.db")
    store.insert_or_merge(_qso(*first))
    incoming = _qso(*second, seconds=3)
    incoming._catchup = catchup
    store.insert_or_merge(incoming)
    assert _rows(store) == [("OE/SQ5TDW/P", "30m", ["QLog", "QRZ.com"])]


@pytest.mark.parametrize("other", [
    _qso("SQ5TDW", "WSJT-X"),                 # both local
    _qso("SQ5TDW", "QRZ.com", band="80m"),
    _qso("SQ5TDW", "QRZ.com", mode="CW"),
    _qso("SQ5TD", "QRZ.com"),
])
def test_other_contacts_stay_apart(tmp_path, other):
    store = QsoStore(tmp_path / "q.db")
    store.insert_or_merge(_qso("SQ5TDW/P", "QLog"))
    store.insert_or_merge(other)
    assert len(store.get_all()) == 2


def test_stored_rows_are_cleaned_once(tmp_path):
    path = tmp_path / "q.db"
    store = QsoStore(path)
    store.insert_or_merge(_qso("SQ5TDW/P", "QLog"))
    store.insert_or_merge(_qso("DL7NV", "QRZ.com", band="80M"))
    # as an older version stored it
    store._insert(_qso("SQ5TDW", "QRZ.com", band="30M"))
    store._conn.execute("DELETE FROM meta WHERE key='call_variants'")
    store._conn.commit()
    store.close()
    assert sorted(_rows(QsoStore(path))) == [
        ("DL7NV", "80m", ["QRZ.com"]),
        ("SQ5TDW/P", "30m", ["QLog", "QRZ.com"])]


def test_hrdlog_skips_online_only(monkeypatch, tmp_path, hub):  # noqa: F811
    monkeypatch.setattr(hrdlog_upload, "_STATE_DIR", tmp_path)
    hub.store.insert_or_merge(_qso("DL1LOG", "QLog"))
    hub.store.insert_or_merge(_qso("DL2NET", "QRZ.com+HamQTH"))
    out = hrdlog_upload.HrdlogUploadOutput(hub, "DL4YM", "code")
    queued = []
    out._enqueue = lambda q: queued.append(q.call)
    out._schedule_initial_sync()
    out.sync_pending()
    live = _qso("DL3NET", "LoTW")
    out.handle(live)
    assert queued == ["DL1LOG", "DL1LOG"]


def test_reread_log_is_added_as_a_source(tmp_path):
    store = QsoStore(tmp_path / "q.db")
    store.insert_or_merge(_qso("DL1AAA", "WSJT-X"))
    for _ in range(2):          # the second time nothing is left to do
        again = _qso("DL1AAA", "QLog")
        again._catchup = True
        _, action = store.insert_or_merge(again)
    assert action == "duplicate"
    assert _rows(store) == [("DL1AAA", "30m", ["QLog", "WSJT-X"])]


def test_variant_is_found_across_midnight(tmp_path):
    """The date bounds of the variant search must span both days."""
    from datetime import date, time

    from adif_hub.core.qso import QSO
    from adif_hub.core.store import QsoStore

    store = QsoStore(tmp_path / "midnight.db")
    store.insert_or_merge(QSO(call="DL1ABC/P", band="20m", mode="FT8",
                              qso_date=date(2026, 5, 1),
                              time_on=time(23, 59, 30), _source="wsjtx"))
    store.insert_or_merge(QSO(call="DL1ABC", band="20m", mode="FT8",
                              qso_date=date(2026, 5, 2),
                              time_on=time(0, 0, 10), _source="lotw"))
    assert store.count() == 1
