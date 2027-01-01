"""The card shown on double click."""

from datetime import date, time

import pytest

pytest.importorskip("PyQt6")

from adif_hub.core.qso import QSO  # noqa: E402
from adif_hub.gui.qso_card import (card_rows, confirmations,  # noqa: E402
                                   distance_and_bearing)


def test_distance_and_bearing():
    km, bearing = distance_and_bearing("JO31", "JO62QM")
    assert 440 < km < 520 and 60 < bearing < 90
    assert distance_and_bearing("", "JO62") is None
    assert distance_and_bearing("JO31", "ZZ99") is None


def test_only_filled_rows():
    qso = QSO(call="DL7NV", band="20m", mode="PSK", submode="PSK31",
              qso_date=date(2026, 6, 15), time_on=time(12, 30), rst_sent="-12",
              lotw_qsl_rcvd="Y")
    assert card_rows(qso) == [
        ("Zeit", "15.06.2026  12:30 UTC"), ("Band", "20m"),
        ("Mode", "PSK (PSK31)"), ("Rapport", "gesendet -12")]
    assert dict(confirmations(qso))["LoTW"]
    assert not dict(confirmations(qso))["eQSL"]
