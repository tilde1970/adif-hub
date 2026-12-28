"""The Wavelog status column must show what is known to be in Wavelog."""

import io
import json
import time

import pytest

from adif_hub.core.adif_parser import AdifWriter
from adif_hub.core.hub import AdifHub
from adif_hub.outputs import wavelog as wavelog_out
from adif_hub.sources import wavelog as wavelog_src

from tests.test_release_051 import _qso, _wait


@pytest.fixture
def hub(tmp_path):
    h = AdifHub(db_path=tmp_path / "q.db")
    h.start()
    yield h
    h.stop()


def _status(hub):
    return {q.call: q.wavelog_qso_upload_status for q in hub.store.get_all()}


def test_fetched_qsos_are_marked_as_in_wavelog(tmp_path, monkeypatch, hub):
    hub.store.insert_or_merge(_qso("DL1OLD", _source="QLog"))
    body = json.dumps({
        "exported_qsos": 2, "lastfetchedid": 2,
        "adif": AdifWriter.record(_qso("DL1OLD")) + AdifWriter.record(_qso("DL2NEW")),
    }).encode()

    class Response(io.BytesIO):
        status = 200

    monkeypatch.setattr(wavelog_src, "_STATE_DIR", tmp_path)
    monkeypatch.setattr(wavelog_src.urllib.request, "urlopen",
                        lambda *a, **kw: Response(body))
    source = wavelog_src.WavelogSource(hub, "http://127.0.0.1:1", "key")
    source._fetch_page(0)
    assert _wait(lambda: _status(hub) == {"DL1OLD": "Y", "DL2NEW": "Y"})


def test_initial_sync_restores_status_without_uploading(tmp_path, monkeypatch, hub):
    monkeypatch.setattr(wavelog_out, "_STATE_DIR", tmp_path)
    hub.store.insert_or_merge(_qso("DL1AAA"))
    out = wavelog_out.WavelogOutput(hub, "http://127.0.0.1:1", "key")
    out._set_baseline()
    out._mark_uploaded(_qso("DL1AAA"))
    assert _wait(lambda: _status(hub) == {"DL1AAA": "Y"})
    hub.post_status(_qso("DL1AAA"), {"wavelog_qso_upload_status": ""})
    assert _wait(lambda: not _status(hub)["DL1AAA"])

    out._schedule_initial_sync()
    assert _wait(lambda: _status(hub) == {"DL1AAA": "Y"})
    assert out._queue.empty()


def test_initial_sync_without_baseline_marks_nothing(tmp_path, monkeypatch, hub):
    monkeypatch.setattr(wavelog_out, "_STATE_DIR", tmp_path)
    hub.store.insert_or_merge(_qso("DL1AAA"))
    out = wavelog_out.WavelogOutput(hub, "http://127.0.0.1:1", "key")
    out._schedule_initial_sync()
    time.sleep(0.2)
    assert not _status(hub)["DL1AAA"]
