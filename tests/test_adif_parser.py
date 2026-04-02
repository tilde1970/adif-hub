"""Tests for the ADIF parser and writer."""

import pytest
from datetime import date, time

from adif_hub.core.adif_parser import AdifParser, AdifWriter
from adif_hub.core.qso import QSO


SAMPLE_ADI = """
ADIF Export
<ADIF_VER:5>3.1.4
<EOH>

<CALL:6>DL1ABC <BAND:3>20m <MODE:3>SSB <FREQ:8>14.21500
<QSO_DATE:8>20240315 <TIME_ON:6>143022
<RST_SENT:2>59 <RST_RCVD:2>59
<NAME:4>Hans <QTH:6>Berlin
<EOR>

<CALL:5>G3XYZ <BAND:3>40m <MODE:2>CW <FREQ:6>7.0235
<QSO_DATE:8>20240316 <TIME_ON:4>0800
<RST_SENT:3>599 <RST_RCVD:3>579
<EOR>
"""

NO_HEADER_ADI = """
<CALL:5>W1AW <BAND:3>80m <MODE:3>FT8 <QSO_DATE:8>20240101 <TIME_ON:6>120000 <EOR>
"""


class TestAdifParser:
    def test_parse_two_records(self):
        qsos = AdifParser.parse_string(SAMPLE_ADI)
        assert len(qsos) == 2

    def test_first_record_call(self):
        qsos = AdifParser.parse_string(SAMPLE_ADI)
        assert qsos[0].call == "DL1ABC"

    def test_first_record_date(self):
        qsos = AdifParser.parse_string(SAMPLE_ADI)
        assert qsos[0].qso_date == date(2024, 3, 15)

    def test_first_record_time(self):
        qsos = AdifParser.parse_string(SAMPLE_ADI)
        assert qsos[0].time_on == time(14, 30, 22)

    def test_first_record_freq(self):
        qsos = AdifParser.parse_string(SAMPLE_ADI)
        assert abs(qsos[0].freq - 14.215) < 1e-6

    def test_second_record(self):
        qsos = AdifParser.parse_string(SAMPLE_ADI)
        assert qsos[1].call == "G3XYZ"
        assert qsos[1].band == "40m"
        assert qsos[1].mode == "CW"

    def test_time_four_digits(self):
        """TIME_ON with HHMM (no seconds) should parse correctly."""
        qsos = AdifParser.parse_string(SAMPLE_ADI)
        assert qsos[1].time_on == time(8, 0, 0)

    def test_no_header(self):
        qsos = AdifParser.parse_string(NO_HEADER_ADI)
        assert len(qsos) == 1
        assert qsos[0].call == "W1AW"

    def test_source_tag(self):
        qsos = AdifParser.parse_string(SAMPLE_ADI, source="testfile.adi")
        assert qsos[0]._source == "testfile.adi"

    def test_empty_string(self):
        assert AdifParser.parse_string("") == []

    def test_header_only(self):
        assert AdifParser.parse_string("<EOH>") == []


class TestAdifWriter:
    def test_roundtrip(self):
        original = [
            QSO(
                call="OE3ABC",
                band="20m",
                mode="FT8",
                freq=14.074,
                qso_date=date(2024, 6, 1),
                time_on=time(12, 0, 0),
                rst_sent="−05",
                rst_rcvd="+10",
            )
        ]
        adif_text = AdifWriter.write_string(original)
        parsed = AdifParser.parse_string(adif_text)
        assert len(parsed) == 1
        assert parsed[0].call == "OE3ABC"
        assert parsed[0].band == "20m"
        assert parsed[0].mode == "FT8"
        assert parsed[0].qso_date == date(2024, 6, 1)
        assert abs(parsed[0].freq - 14.074) < 1e-6

    def test_record_contains_eor(self):
        qso = QSO(call="DK1TEST", band="2m", mode="FM")
        record = AdifWriter.record(qso)
        assert "<EOR>" in record.upper()

    def test_header_contains_eoh(self):
        header = AdifWriter.header()
        assert "<EOH>" in header.upper()

    def test_empty_fields_not_written(self):
        qso = QSO(call="DL0TEST", band="", mode="SSB")
        record = AdifWriter.record(qso)
        # BAND is empty, should not appear
        assert "<BAND:" not in record.upper()
