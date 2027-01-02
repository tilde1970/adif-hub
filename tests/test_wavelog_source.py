"""Tests for the WavelogSource — fetches QSOs from Wavelog's API."""

from __future__ import annotations

import io
import json
from unittest.mock import patch, MagicMock

import pytest

from adif_hub.sources.wavelog import WavelogSource


_SAMPLE_ADIF = (
    "<CALL:6>DL1ABC<BAND:3>20m<MODE:3>SSB"
    "<QSO_DATE:8>20240315<TIME_ON:6>143022"
    "<LOTW_QSL_SENT:1>Y<EQSL_QSL_SENT:1>Y"
    "<QRZCOM_QSO_UPLOAD_STATUS:1>Y<EOR>\n"
    "<CALL:5>G3XYZ<BAND:3>40m<MODE:2>CW"
    "<QSO_DATE:8>20240316<TIME_ON:4>0800<EOR>\n"
)


def _mock_urlopen(body: dict, status: int = 200):
    """Return a context-manager mock that yields *body* when read+decoded."""
    resp = MagicMock()
    resp.read.return_value = json.dumps(body).encode("utf-8")
    resp.status = status
    cm = MagicMock()
    cm.__enter__.return_value = resp
    cm.__exit__.return_value = False
    return cm


class _FakeHub:
    """Minimal hub double — records posted QSOs."""

    def __init__(self) -> None:
        self.posted: list = []

    def post(self, qso) -> None:
        self.posted.append(qso)

    def after_stored(self, save) -> None:
        save()

    def set_source_status(self, *_a, **_kw) -> None:
        pass


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr("adif_hub.sources.wavelog._STATE_DIR", tmp_path)
    hub = _FakeHub()
    src = WavelogSource(hub, base_url="https://wavelog.example.com",
                        api_key="KEY", station_id=1, poll_hours=1.0)
    # _STATE_DIR is captured at class-init into the instance paths; reset them
    src._state_path = tmp_path / "wavelog_last_fetchid.txt"
    src._poll_file = tmp_path / "wavelog_source_last_poll.txt"
    src._active = True
    return src


class TestWavelogSource:
    def test_fetch_page_parses_adif_and_posts_qsos(self, source):
        response = {
            "exported_qsos": 2,
            "lastfetchedid": 42,
            "message": "ok",
            "adif": _SAMPLE_ADIF,
        }
        with patch("urllib.request.urlopen",
                   return_value=_mock_urlopen(response)):
            count, new_id = source._fetch_page(0)

        assert count == 2
        assert new_id == 42
        posted = source.hub.posted
        assert [q.call for q in posted] == ["DL1ABC", "G3XYZ"]
        assert all(q._live is False for q in posted)
        # Upload-status fields flow through from the ADIF
        assert posted[0].lotw_qsl_sent == "Y"
        assert posted[0].eqsl_qsl_sent == "Y"
        assert posted[0].qrzcom_qso_upload_status == "Y"

    def test_fetch_page_zero_exports_returns_empty(self, source):
        response = {
            "exported_qsos": 0,
            "lastfetchedid": 99,
            "message": "no new qsos",
            "adif": "",
        }
        with patch("urllib.request.urlopen",
                   return_value=_mock_urlopen(response)):
            count, new_id = source._fetch_page(99)

        assert count == 0
        assert new_id == 99
        assert source.hub.posted == []

    def test_fetch_page_http_401_raises_permission_error(self, source):
        import urllib.error

        err = urllib.error.HTTPError(
            url="http://x", code=401, msg="Unauthorized",
            hdrs=None, fp=io.BytesIO(b'{"message":"bad key"}'),
        )
        with patch("urllib.request.urlopen", side_effect=err), \
             pytest.raises(PermissionError):
            source._fetch_page(0)

    def test_fetch_all_new_advances_cursor_and_stops(self, source):
        # First page returns 2 QSOs with a higher lastfetchedid;
        # second page returns 0 exports → loop terminates.
        page1 = {
            "exported_qsos": 2,
            "lastfetchedid": 50,
            "adif": _SAMPLE_ADIF,
        }
        page2 = {
            "exported_qsos": 0,
            "lastfetchedid": 50,
            "adif": "",
        }
        responses = iter([_mock_urlopen(page1), _mock_urlopen(page2)])
        with patch("urllib.request.urlopen", side_effect=lambda *a, **kw: next(responses)):
            total = source._fetch_all_new()

        assert total == 2
        assert source._last_fetchid == 50
        # State persisted
        assert source._state_path.read_text().strip() == "50"

    def test_state_round_trips(self, source):
        source._last_fetchid = 123
        source._save_state(source._last_fetchid)
        source._last_fetchid = 0
        source._load_state()
        assert source._last_fetchid == 123

    def test_label_includes_host(self, source):
        assert source.label == "Wavelog (wavelog.example.com)"