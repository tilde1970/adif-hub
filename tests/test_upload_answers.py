"""A web page instead of the service's answer is not "uploaded"."""
import datetime as dt

from adif_hub.core.hub import AdifHub
from adif_hub.core.qso import QSO
from adif_hub.outputs import hrdlog_upload
from adif_hub.outputs.wavelog import WavelogOutput

PAGE = "<html><body>Please log in</body></html>"


def _qso():
    return QSO(call="DL1AAA", qso_date=dt.date(2026, 1, 1), time_on=dt.time(1, 0),
               band="20m", mode="FT8")


def test_wavelog(tmp_path, monkeypatch):
    monkeypatch.setattr("adif_hub.outputs.wavelog._STATE_DIR", tmp_path)
    out = WavelogOutput(AdifHub(db_path=tmp_path / "q.db"), "http://x", "k",
                        station_profile_id=1)
    assert out._handle_response(200, PAGE, _qso()) == "error"
    assert out._handle_response(201, '{"status":"created"}', _qso()) == "ok"


def test_hrdlog(tmp_path, monkeypatch):
    monkeypatch.setattr(hrdlog_upload, "_STATE_DIR", tmp_path)
    out = hrdlog_upload.HrdlogUploadOutput(AdifHub(db_path=tmp_path / "q.db"),
                                           "DL0XYZ", "code")
    assert out._handle_response(200, PAGE, _qso()) == "error"
    assert not out._is_uploaded(_qso())
    answer = "<NewEntry><insert>{}</insert></NewEntry>"
    assert out._handle_response(200, answer.format(0), _qso()) == "duplicate"
    assert out._handle_response(200, answer.format(7), _qso()) == "ok"
