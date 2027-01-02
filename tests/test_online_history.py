"""Online logs are history: no uploads, no second entry for a shifted time."""

import datetime as dt
import io

from adif_hub.core.adif_parser import AdifWriter
from adif_hub.outputs import lotw_upload, wavelog
from adif_hub.sources import lotw_eqsl

from tests.test_wavelog_status import _qso, _wait, hub  # noqa: F401


def test_lotw_merges_shifted_time_and_is_not_live(tmp_path, monkeypatch, hub):
    hub.store.insert_or_merge(_qso("DL1AAA", _source="QLog"))       # 10:00
    records = (_qso("DL1AAA"), _qso("DL2NEW"))
    records[0].time_on = dt.time(10, 20)
    body = (AdifWriter.header()
            + "".join(AdifWriter.record(q) for q in records)).encode()
    monkeypatch.setattr(lotw_eqsl, "_STATE_DIR", tmp_path)
    monkeypatch.setattr(lotw_eqsl.urllib.request, "urlopen",
                        lambda *a, **kw: io.BytesIO(body))
    seen = []
    hub.add_output(seen.append)
    lotw_eqsl.LotwSource(hub, "me", "pw")._fetch()
    assert _wait(lambda: hub.store.count() == 2 and len(seen) == 2)
    assert not any(q._live for q in seen)


def test_wavelog_sync_leaves_online_only_contacts(tmp_path, monkeypatch, hub):
    monkeypatch.setattr(wavelog, "_STATE_DIR", tmp_path)
    for call, source in (("DL1LOC", "QLog+LoTW"), ("DL2NET", "QRZ.com+LoTW")):
        hub.store.insert_or_merge(_qso(call, _source=source))
    out = wavelog.WavelogOutput(hub, "http://127.0.0.1:1", "key")
    queued = []
    out._enqueue = queued.append
    out._set_baseline()
    out._schedule_initial_sync()
    assert [q.call for q in queued] == ["DL1LOC"]


def test_tqsl_does_not_see_bundled_libraries(monkeypatch):
    monkeypatch.setattr(lotw_upload.sys, "frozen", True, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/bundle")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    assert "LD_LIBRARY_PATH" not in lotw_upload._system_env()
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/opt/lib")
    assert lotw_upload._system_env()["LD_LIBRARY_PATH"] == "/opt/lib"
