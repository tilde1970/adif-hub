"""Contest log in Cabrillo 3.0."""
import datetime as dt

from adif_hub.core import cabrillo
from adif_hub.core.qso import QSO


def _qso(call="K1ABC", minute=0, **fields):
    values = dict(band="20m", mode="CW", freq=14.0255, cqz="5")
    values.update(fields)
    return QSO(call=call, qso_date=dt.date(2026, 11, 28),
               time_on=dt.time(12, minute), **values)


def test_lines_are_sorted_and_complete():
    text, problems = cabrillo.build(
        [_qso("W2XYZ", 5, rst_sent="579"), _qso()],
        [("CONTEST", "CQ-WW-CW"), ("ADDRESS", "Straße 1\nOelde")],
        callsign="dl4ym", sent="14", received="cqz")
    assert problems == []
    lines = text.splitlines()
    assert lines[:4] == ["START-OF-LOG: 3.0", "CONTEST: CQ-WW-CW",
                         "ADDRESS: Strasse 1", "ADDRESS: Oelde"]
    assert lines[4].split() == ["QSO:", "14026", "CW", "2026-11-28", "1200",
                                "DL4YM", "599", "14", "K1ABC", "599", "5"]
    assert lines[5].split()[6] == "579" and lines[-1] == "END-OF-LOG:"


def test_serial_numbers_and_missing_exchange():
    text, problems = cabrillo.build(
        [_qso(srx_string="F01"), _qso("W2XYZ", 5, mode="SSB")], [],
        callsign="DL4YM", sent="#")
    first, second = text.splitlines()[1:3]
    assert first.split()[-4:] == ["001", "K1ABC", "599", "F01"]
    assert second.split()[2] == "PH"
    assert second.split()[-4:] == ["002", "W2XYZ", "59", "?"]
    assert problems == ["W2XYZ 1205: empfangener Austausch fehlt"]


def test_ww_digi_has_no_reports():
    text, _ = cabrillo.build(
        [_qso(mode="FT8", gridsquare="FN42aa", my_gridsquare="JO41CT")], [],
        callsign="DL4YM", sent="{grid}", received="grid", rst=False)
    assert text.splitlines()[1].split()[-4:] == ["DL4YM", "JO41", "K1ABC", "FN42"]


def test_frequency_and_categories():
    assert cabrillo.frequency(_qso(freq=None)) == "14000"
    assert cabrillo.frequency(_qso(band="2m")) == "144"
    assert cabrillo.frequency(_qso(band="")) == ""
    assert cabrillo.categories([_qso(), _qso()]) == ("20M", "CW")
    assert cabrillo.categories([_qso(), _qso(band="40m", mode="SSB")]) == (
        "ALL", "MIXED")
