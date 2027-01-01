"""Upload to the QRZ.com logbook."""

import io

import pytest

from adif_hub.outputs import qrz_upload

from tests.test_wavelog_status import _qso, _wait, hub  # noqa: F401


def _output(monkeypatch, answer):
    def urlopen(request, **_kw):
        response = io.BytesIO(answer.encode())
        response.headers = type("H", (), {
            "get_content_charset": lambda self: "utf-8"})()
        return response

    monkeypatch.setattr(qrz_upload.urllib.request, "urlopen", urlopen)


def _send(hub, monkeypatch, answer):  # noqa: F811
    """One QSO through the queue, as if just logged."""
    _output(monkeypatch, answer)
    out = qrz_upload.QrzUploadOutput(hub, "KEY")
    hub.store.insert_or_merge(_qso("DL1AAA"))
    qso = hub.store.get_all()[0]
    qso._live = True
    out.handle(qso)
    assert _wait(lambda: not out._queued), "not processed"
    return out


def _stored(hub):  # noqa: F811
    return hub.store.get_all()[0]


@pytest.mark.parametrize("answer", [
    "RESULT=OK&LOGID=1",
    "RESULT=FAIL&REASON=Unable to add QSO to database: duplicate",
])
def test_accepted_qsos_are_marked(monkeypatch, hub, answer):  # noqa: F811
    out = _send(hub, monkeypatch, answer)
    assert out.waiting() == []
    assert _wait(lambda: _stored(hub).qrzcom_qso_upload_status == "Y")
    assert _stored(hub).qrzcom_qso_upload_date


def test_a_rejected_qso_stays_in_the_overview(monkeypatch, hub):  # noqa: F811
    out = _send(hub, monkeypatch,
                "RESULT=FAIL&REASON=wrong station_callsign for this logbook")
    (qso, reason), = out.waiting()
    assert qso.call == "DL1AAA"
    assert reason.startswith("Abgelehnt: wrong station_callsign")
    assert _stored(hub).qrzcom_qso_upload_status != "Y"

    # not sent again by itself …
    out._requeue_pending()
    assert not out._queued
    # … only when the user asks
    _output(monkeypatch, "RESULT=OK&LOGID=2")
    out.retry()
    assert _wait(lambda: not out.waiting())


@pytest.mark.parametrize("answer", [
    "RESULT=AUTH",
    "RESULT=FAIL&REASON=invalid api key",
    "<html>maintenance</html>",
])
def test_trouble_with_the_account_or_server_is_retried(
        monkeypatch, hub, answer):  # noqa: F811
    out = _send(hub, monkeypatch, answer)
    (_, reason), = out.waiting()
    assert not reason.startswith("Abgelehnt")
    out._requeue_pending()
    assert out._queued or out.waiting()
