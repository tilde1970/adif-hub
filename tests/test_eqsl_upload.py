"""Upload to eQSL.cc."""

import io

import pytest

from adif_hub.builder import missing_output_settings
from adif_hub.outputs import eqsl_upload

from tests.test_wavelog_status import _qso, _wait, hub  # noqa: F401


def _output(monkeypatch, hub, answer):  # noqa: F811
    sent = []

    def urlopen(request, **_kw):
        sent.append(request.data.decode())
        return io.BytesIO(f"<HTML><BODY>{answer}<BR></BODY></HTML>".encode())

    monkeypatch.setattr(eqsl_upload.urllib.request, "urlopen", urlopen)
    return eqsl_upload.EqslUploadOutput(hub, "DL4YM", "pw", "Home"), sent


@pytest.mark.parametrize("answer,done,marked", [
    ("Result: 1 out of 1 records added", True, True),
    ("Warning: Y=2019 M=06 D=23 Bad record: Duplicate<BR>"
     "Result: 0 out of 1 records added", True, True),
    ("Warning: Y=2019 M=06 D=23 Bad Mode: XY<BR>"
     "Result: 0 out of 1 records added", False, False),
    ("Error: No match on eQSL_User/eQSL_Pswd", False, False),
    ("maintenance", False, False),
])
def test_answers(monkeypatch, hub, answer, done, marked):  # noqa: F811
    hub.store.insert_or_merge(_qso("DL1AAA"))
    out, sent = _output(monkeypatch, hub, answer)
    assert out._post(hub.store.get_all()[0]) is done
    assert "APP_EQSL_QTH_NICKNAME%3A4%3EHome" in sent[0]
    if marked:
        assert _wait(lambda: hub.store.get_all()[0].eqsl_qsl_sent == "Y")
    else:
        assert hub.store.get_all()[0].eqsl_qsl_sent != "Y"


def test_only_new_logged_qsos_are_queued(monkeypatch, hub):  # noqa: F811
    out, _ = _output(monkeypatch, hub, "")
    queued = []
    out._enqueue = lambda q: queued.append(q.call)
    for call, fields in (("DL1NEW", {"_source": "WSJT-X"}),
                         ("DL2SENT", {"_source": "QLog", "eqsl_qsl_sent": "Y"}),
                         ("DL3NET", {"_source": "QRZ.com"})):
        out.handle(_qso(call, **fields))
    assert queued == ["DL1NEW"]


def test_missing_account_is_reported():
    cfg = {"outputs": {"eqsl_upload": {"enabled": True}}}
    assert missing_output_settings(cfg) == {"eqsl_upload": "Benutzername fehlt"}
    cfg["sources"] = {"eqsl": {"username": "x", "password": "y"}}
    assert missing_output_settings(cfg) == {}


def test_wrong_password_stops_after_one_request(monkeypatch, hub):  # noqa: F811
    out, sent = _output(monkeypatch, hub,
                        "Error: No match on eQSL_User/eQSL_Pswd")
    assert out._post(_qso("DL1AAA")) is False
    assert out._post(_qso("DL2BBB")) is False
    assert len(sent) == 1
    out.retry()
    out._post(_qso("DL1AAA"))
    assert len(sent) == 2


def test_rejected_records_are_kept_but_not_resent(monkeypatch, hub):  # noqa: F811
    out, _ = _output(monkeypatch, hub, "")
    queued = []
    out._enqueue = lambda q: queued.append(q.call)
    qso = _qso("DL1AAA")
    out._pending.add(out.output_id, qso)
    out._pending.set_error(out.output_id, qso, "Abgelehnt: Bad Mode")
    out._requeue_pending()
    assert queued == [] and len(out.waiting()) == 1


def test_other_station_call_and_private_fields(monkeypatch, hub):  # noqa: F811
    out, sent = _output(monkeypatch, hub, "Result: 1 out of 1 records added")
    assert out._post(_qso("DL1AAA", station_callsign="DK0XX")) is False
    assert not sent
    record = out._record(_qso("DL1AAA", station_callsign="DL4YM/P",
                              qslmsg="Grüße", notes="privat"))
    assert "Gruesse" in record and "privat" not in record


def test_nickname_by_own_locator():
    from adif_hub.outputs.eqsl_upload import _nickname
    assert _nickname("Oelde, NRW", "JO31") == "Oelde, NRW"
    many = "JO41=Zuhause, JO31=Portabel"
    assert _nickname(many, "jo41ct") == "Zuhause"
    assert _nickname(many, "JN58") is None
    assert _nickname(many + ", Sonst", "") == "Sonst"
