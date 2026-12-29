import json
from datetime import date, time

from adif_hub.core import online_delete as od
from adif_hub.core.qso import QSO
from adif_hub.outputs.base import PendingUploads


def _qso(**kw):
    values = dict(call="DL1ABC", band="20m", mode="FT8",
                  qso_date=date(2024, 1, 5), time_on=time(12, 0))
    values.update(kw)
    return QSO(**values)


def _adif(logid, at="1200", mode="FT8"):
    return (f"&lt;call:6&gt;DL1ABC &lt;band:3&gt;20m &lt;mode:{len(mode)}&gt;{mode} "
            f"&lt;qso_date:8&gt;20240105 &lt;time_on:4&gt;{at} "
            f"&lt;app_qrzlog_logid:{len(logid)}&gt;{logid} &lt;eor&gt;")


def test_qrz_deletes_only_the_matching_record(monkeypatch):
    sent = []

    def fake(request, **kw):
        body = request.data.decode()
        sent.append(body)
        if "ACTION=FETCH" in body:
            return ("RESULT=OK&COUNT=3&ADIF=" + _adif("11", "1201")
                    + _adif("22", "1500") + _adif("33", mode="CW")).encode()
        return b"RESULT=OK&COUNT=1"

    monkeypatch.setattr(od, "_open", fake)
    service = od.Qrz("key")
    items = od.plan([service], [_qso()])
    assert [i.ref for i in items] == ["11"]
    assert od.execute([service], items) == (1, [])
    assert "ACTION=DELETE&LOGIDS=11" in sent[-1]


def test_search_error_is_reported(monkeypatch):
    monkeypatch.setattr(od, "_open", lambda r, **kw: b"RESULT=AUTH&REASON=bad key")
    items = od.plan([od.Qrz("key")], [_qso()])
    assert [(i.state, i.text) for i in items] == [("error", "bad key")]


def test_wavelog_keeps_other_station_callsign():
    class Client:
        def list_qsos(self, callsign=None):
            row = {"call": "DL1ABC", "band": "20m", "mode": "FT8",
                   "qso_date": "2024-01-05 12:00:30"}
            return [dict(row, id=1, station_callsign="DL0OTHER"),
                    dict(row, id=2, station_callsign="DL0ME")]

    items = od.plan([od.Wavelog(Client())], [_qso(station_callsign="DL0ME")])
    assert [i.ref for i in items] == [2]


def test_hamqth_delete_request(monkeypatch):
    seen = []

    def fake(request, **kw):
        seen.append(request)
        if request.full_url.endswith("login"):
            return json.dumps({"token": "t"}).encode()
        if "verify" in request.full_url:
            return json.dumps({"log": True, "found": True}).encode()
        return b""

    monkeypatch.setattr(od, "_open", fake)
    monkeypatch.setattr(od.time, "sleep", lambda s: None)
    service = od.HamQth("dl0me", "pw")
    assert od.execute([service], od.plan([service], [_qso()])) == (1, [])
    assert seen[-1].get_method() == "DELETE"
    assert "qso_date=20240105&time_on=1200&band=20M&mode=FT8" in seen[-1].full_url


def test_hrdlog_answers(monkeypatch):
    answer = ('<HrdLog xmlns="http://xml.hrdlog.com"><NewEntry>'
              '<delete>{}</delete></NewEntry></HrdLog>')
    service = od.HrdLog("DL0ME", "code")
    items = od.plan([service], [_qso()])
    monkeypatch.setattr(od, "_open", lambda r, **kw: answer.format(1).encode())
    assert od.execute([service], items) == (1, [])
    monkeypatch.setattr(od, "_open", lambda r, **kw: answer.format(0).encode())
    assert od.execute([service], items) == (0, [])
    monkeypatch.setattr(od, "_open", lambda r, **kw: b"<html/>")
    assert len(od.execute([service], items)[1]) == 1


def test_lotw_is_left_to_the_user():
    items = od.plan([], [_qso(_source="LoTW")])
    assert [(i.service, i.state) for i in items] == [("LoTW", "manual")]


def test_pending_uploads_are_dropped(tmp_path):
    pending = PendingUploads(tmp_path / "pending_uploads.db")
    pending.add("qrz_upload", _qso())
    pending.add("hamqth_upload", _qso())
    od.drop_pending(tmp_path, [_qso()])
    assert not pending.load("qrz_upload") and not pending.load("hamqth_upload")


def test_twin_entry_is_not_deleted_blindly():
    items = od.plan([od.HrdLog("DL0ME", "code")], [_qso(mode="FSQ")],
                    kept=[_qso(mode="FT2")])
    assert [i.state for i in items] == ["manual"]
