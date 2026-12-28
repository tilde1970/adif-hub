"""Fixes from the ADIF review: dedup, corrections, field names, export."""

from datetime import date, time

import pytest

from adif_hub.core.adif_parser import AdifParser, AdifWriter
from adif_hub.core.qso import QSO
from adif_hub.core.store import QsoStore
from adif_hub.sources.lotw_eqsl import _eqsl_confirmation
from adif_hub.sources.wsjtx import _freq_to_band


@pytest.fixture
def store(tmp_path):
    return QsoStore(tmp_path / "test.db", time_window_s=120)


def _qso(**kwargs) -> QSO:
    values = dict(call="DL1ABC", band="20m", mode="FT8",
                  qso_date=date(2024, 6, 1), time_on=time(12, 0, 0))
    values.update(kwargs)
    return QSO(**values)


@pytest.mark.parametrize("name,one,two", [
    ("station_callsign", "DL4X", "DK0CLUB"),
    ("my_gridsquare", "JO31", "JN58ab"),
    ("sat_name", "SO-50", "AO-91"),
])
def test_different_circumstances_stay_apart(store, name, one, two):
    store.insert_or_merge(_qso(**{name: one}))
    store.insert_or_merge(_qso(time_on=time(12, 1), **{name: two}))
    assert store.count() == 2
    assert store.deduplicate() == 0


def test_closest_contact_is_merged(store):
    store.insert_or_merge(_qso(time_on=time(12, 0)))
    store.insert_or_merge(_qso(time_on=time(12, 3)))
    merged, _ = store.insert_or_merge(_qso(time_on=time(12, 2), name="Hans"))
    assert merged.time_on == time(12, 3)


def test_logbook_edit_overwrites_report_and_locator(store):
    store.insert_or_merge(_qso(rst_sent="-10", gridsquare="JN58", _source="WSJT-X"))
    store.insert_or_merge(_qso(rst_sent="-05", gridsquare="JO31",
                               _source="QLog", _from_update=True))
    stored = store.get_all()[0]
    assert (stored.rst_sent, stored.gridsquare) == ("-05", "JO31")


def test_longer_locator_of_another_place_is_ignored(store):
    store.insert_or_merge(_qso(gridsquare="JN58", _source="WSJT-X"))
    store.insert_or_merge(_qso(gridsquare="JO31ab", _source="QLog"))
    assert store.get_all()[0].gridsquare == "JN58"


def test_corrected_call_replaces_the_old_one(store):
    store.insert_or_merge(_qso(_source="QLog"))
    store.insert_or_merge(_qso(call="DL1ABD", _source="QLog",
                               _from_update=True, _previous=_qso()))
    assert [q.call for q in store.get_all()] == ["DL1ABD"]
    store.insert_or_merge(_qso(_catchup=True, _live=False))  # old log re-read
    assert store.count() == 1


def test_deleted_qso_stays_deleted_unless_logged_again(store):
    qso, _ = store.insert_or_merge(_qso(_source="WSJT-X"))
    store.delete([qso._db_id])
    store.insert_or_merge(_qso(_source="WSJT-X ADIF", _live=False))
    assert store.count() == 0
    store.insert_or_merge(_qso(_source="WSJT-X"))
    assert store.count() == 1


def test_merge_result_is_stored_as_chosen(store):
    a, _ = store.insert_or_merge(_qso(rst_sent="-10", _source="WSJT-X"))
    b, _ = store.insert_or_merge(_qso(call="DL1ABD", rst_sent="-05", _source="QLog"))
    a.rst_sent = b.rst_sent
    result = store.merge_records(a, b)
    assert (store.count(), result.rst_sent, result._source) == (1, "-05", "WSJT-X+QLog")


def test_adif_names_modes_and_frequency_round_trip():
    qso = _qso(mode="FT4", freq=144.174123, qsl_rdate="20240605")
    record = AdifWriter.record(qso).upper()
    for part in ("<MODE:4>MFSK", "<SUBMODE:3>FT4", "<QSLRDATE:8>", "144.174123"):
        assert part in record
    parsed = next(AdifParser.stream_string(record))
    assert parsed.qsl_rdate == "20240605"


@pytest.mark.parametrize("freq,band", [
    (0.4742, "630m"), (70.154, "4m"), (222.1, "1.25m"), (1296.174, "23cm"),
])
def test_bands(freq, band):
    assert _freq_to_band(freq) == band


def test_eqsl_record_is_not_taken_over_as_own_data():
    theirs = _qso(rst_sent="-15", qsl_sent_via="E", qslmsg="73",
                  time_on=time(12, 10))
    result = _eqsl_confirmation(theirs, _qso())
    assert (result.rst_rcvd, result.rst_sent, result.qsl_sent_via,
            result.qslmsg, result.qslmsg_rcvd) == ("-15", "", "", "", "73")
    assert result.time_on == time(12, 0)
