"""Tests for the QSO data model."""

import pytest
from datetime import date, time, datetime

from adif_hub.core.qso import QSO


class TestQSO:
    def test_datetime_on(self):
        qso = QSO(qso_date=date(2024, 1, 15), time_on=time(9, 30, 0))
        assert qso.datetime_on == datetime(2024, 1, 15, 9, 30, 0)

    def test_datetime_on_none_if_missing(self):
        qso = QSO(call="DL1ABC")
        assert qso.datetime_on is None

    def test_adif_fields_date_format(self):
        qso = QSO(qso_date=date(2024, 3, 5))
        fields = qso.adif_fields
        assert fields["qso_date"] == "20240305"

    def test_adif_fields_time_format(self):
        qso = QSO(time_on=time(8, 5, 3))
        fields = qso.adif_fields
        assert fields["time_on"] == "080503"

    def test_adif_fields_excludes_empty(self):
        qso = QSO(call="TEST", band="", mode="SSB")
        fields = qso.adif_fields
        assert "call" in fields
        assert "band" not in fields
        assert "mode" in fields

    def test_adif_fields_includes_extra(self):
        qso = QSO(call="TEST")
        qso.extra["app_custom_field"] = "value123"
        fields = qso.adif_fields
        assert fields["app_custom_field"] == "value123"

    def test_freq_formatting(self):
        qso = QSO(freq=14.074)
        fields = qso.adif_fields
        assert "freq" in fields
        assert float(fields["freq"]) == pytest.approx(14.074)

    def test_str_representation(self):
        qso = QSO(
            call="DL1ABC",
            band="20m",
            mode="FT8",
            qso_date=date(2024, 6, 1),
            time_on=time(12, 0, 0),
        )
        s = str(qso)
        assert "DL1ABC" in s
        assert "20m" in s
        assert "FT8" in s
