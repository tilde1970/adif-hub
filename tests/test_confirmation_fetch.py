"""LoTW/eQSL: all once a week and on request; an error page is no success."""
import datetime as dt
import io

import pytest

from adif_hub.core.hub import AdifHub, SourceStatus
from adif_hub.core.qso import QSO
from adif_hub.sources import lotw_eqsl


@pytest.fixture
def lotw(tmp_path, monkeypatch):
    monkeypatch.setattr(lotw_eqsl, "_STATE_DIR", tmp_path)
    source = lotw_eqsl.LotwSource(AdifHub(db_path=tmp_path / "q.db"), "u", "p")
    source.answer, source.urls = "ADIF\n<EOH>\n", []

    def urlopen(url, timeout=0):
        source.urls.append(url)
        return io.BytesIO(source.answer.encode())

    monkeypatch.setattr(lotw_eqsl.urllib.request, "urlopen", urlopen)
    return source


def _since(source):
    return source.urls[-1].split("qso_qslsince=")[1].split("&")[0]


def test_everything_first_then_only_new_until_asked(lotw):
    lotw._fetch()
    assert _since(lotw) == "1970-01-01"
    lotw._fetch()
    assert _since(lotw) != "1970-01-01"

    lotw._active = True
    lotw.fetch_now()
    lotw._fetch()
    assert _since(lotw) == "1970-01-01"


def test_everything_again_after_a_week(lotw):
    lotw._fetch()
    lotw._full_file.write_text("0")
    lotw._fetch()
    assert _since(lotw) == "1970-01-01"


def test_error_page_keeps_the_date(lotw):
    lotw._state_file.write_text("2025-03-01")
    lotw.answer = "<html>Username/password incorrect</html>"
    lotw._fetch()
    assert lotw._state_file.read_text() == "2025-03-01"
    assert not lotw._full_file.exists() and not lotw._poll_file.exists()
    assert lotw.hub.get_source_status("lotw")[0] == SourceStatus.ERROR


@pytest.mark.parametrize("theirs, rows", [("DL1ABC/P", 1), ("DL1ABC", 1),
                                          ("DK0XYZ", 2)])
def test_own_call_of_a_confirmation(lotw, theirs, rows):
    store = lotw.hub.store
    store.insert_or_merge(QSO(
        call="K1ABC", band="20m", mode="FT8", qso_date=dt.date(2026, 1, 1),
        time_on=dt.time(12, 0), station_callsign="DL1ABC", _source="QLog"))
    lotw.answer = (
        "ADIF\n<EOH>\n<CALL:5>K1ABC<BAND:3>20M<MODE:3>FT8<QSO_DATE:8>20260101"
        f"<TIME_ON:6>120100<STATION_CALLSIGN:{len(theirs)}>{theirs}"
        "<QSL_RCVD:1>Y<EOR>\n")
    lotw.hub.start()
    lotw._fetch()
    lotw.hub.stop()
    assert "qso_withown=yes" in lotw.urls[-1] and "qso_rcvd" not in lotw.urls[-1]
    stored = store.get_all()
    assert len(stored) == rows
    assert sum(q.lotw_qsl_rcvd == "Y" for q in stored) == 1
    assert "DL1ABC" in {q.station_callsign for q in stored}
