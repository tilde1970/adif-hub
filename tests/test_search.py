"""The search box of the QSO table."""

from datetime import date, time

import pytest

from adif_hub.core.qso import QSO
from adif_hub.core.search import Record, parse

_QSO = QSO(call="DL7NV", band="20m", mode="PSK", submode="PSK31",
           qso_date=date(2026, 6, 15), time_on=time(12, 30), rst_sent="-12",
           country="Fed. Rep. of Germany", qth="Bad Bentheim", freq=14.07,
           station_callsign="DL4YM", my_gridsquare="JO41", notes="Fieldday",
           extra={"app_qrzlog_logid": "4711", "darc_dok": "N33"})
_SOURCES = [("QLog", "QL"), ("QRZ.com", "QR")]


@pytest.mark.parametrize("query", [
    "", "dl7nv", "bentheim fieldday", '"bad bentheim"', "n33", "-12", "14.0700",
    "band:20m", "mode:psk31", "mode:psk", "call:dl7", "rufzeichen:nv",
    "land:germany", 'land:"rep. of"', "my_gridsquare:jo41", "darc_dok:n33",
    "datum:2026", "datum:2026-06-15", "datum:2026-01..2026-06",
    "datum:..2026-12-31", "datum:2026-06-15..", "quelle:qrz", "quelle:ql",
    "-quelle:lotw", "-ft8", "station_callsign:dl4ym", "mode:=psk31",
    'land:="fed. rep. of germany"',
])
def test_matches(query):
    assert Record(_QSO, _SOURCES).matches(parse(query))


@pytest.mark.parametrize("query", [
    "dl4ym", "jo41", "4711", "band:120m", "band:0m", "datum:2025",
    "datum:2026-07..", "datum:..2026-05", "quelle:lotw", "-quelle:qrz",
    "-psk31", "dl7nv band:40m", "call:bentheim", "land:=germany",
])
def test_does_not_match(query):
    assert not Record(_QSO, _SOURCES).matches(parse(query))


def test_unknown_field_is_plain_text():
    assert [(t.field, t.value) for t in parse("12:30 http://x")] == [
        ("", "12:30"), ("", "http://x")]


def test_dialog_keeps_what_it_cannot_show():
    pytest.importorskip("PyQt6")
    from adif_hub.gui.filter_dialog import build_query, split_query

    chosen, rest = split_query('krefeld datum:2026 band:40m -quelle:lotw -ft8 '
                               'land:="fed. rep."')
    assert chosen == {"datum": "2026", "band": "40m", "not_in": "lotw",
                      "land": "fed. rep."}
    assert rest == ["krefeld", "-ft8"]
    assert split_query(build_query(chosen, rest)) == (chosen, rest)


def test_dialog_reads_and_writes_a_period():
    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication

    from adif_hub.gui.filter_dialog import FilterDialog

    app = QApplication.instance() or QApplication([])
    choices = {"band": ["40m", "20m"]}
    dialog = FilterDialog("dl datum:2026-02 band:20m", choices)
    assert dialog.query() == "dl datum:2026-02-01..2026-02-28 band:20m"
    dialog.reset()
    assert dialog.query() == "dl"
    assert app


def test_german_dates_and_hints():
    from adif_hub.core.search import problems
    assert Record(_QSO, _SOURCES).matches(parse("datum:15.6.2026"))
    assert Record(_QSO, _SOURCES).matches(parse("datum:06.2026..30.06.2026"))
    assert problems("band:40m datum:2026 12:30 http://x") == []
    for query in ("bnad:40m", "datum:heute", "band:40", "datum:2026-06..2026-01"):
        assert problems(query), query
