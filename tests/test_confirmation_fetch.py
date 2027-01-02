"""LoTW/eQSL: all once a week and on request; an error page is no success."""
import io

import pytest

from adif_hub.core.hub import AdifHub, SourceStatus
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
