"""A QSO accepted by HamQTH is marked in the store."""

import io

import pytest

from adif_hub.outputs import hamqth_upload

from tests.test_wavelog_status import _qso, _wait, hub  # noqa: F401


@pytest.mark.parametrize("status,body", [(200, b"QSO saved"),
                                         (400, b"Duplicate QSO")])
def test_accepted_qso_gets_upload_status(monkeypatch, hub, status, body):
    hub.store.insert_or_merge(_qso("DL1AAA"))

    class Response(io.BytesIO):
        pass

    Response.status = status
    monkeypatch.setattr(hamqth_upload.urllib.request, "urlopen",
                        lambda *a, **kw: Response(body))
    out = hamqth_upload.HamqthUploadOutput(hub, "user", "pw", "DL4YM")
    assert out._post(_qso("DL1AAA"))
    assert _wait(lambda: hub.store.get_all()[0].hamqth_qso_upload_status == "Y")
    assert "HamQTH" in hub.store.get_all()[0]._source.split("+")


def test_sync_marks_found_and_queues_missing(monkeypatch, hub):
    monkeypatch.setattr(hamqth_upload, "_DELAY_S", 0)
    for call in ("DL1HAS", "DL2NOT"):
        hub.store.insert_or_merge(_qso(call, _source="QLog"))
    hub.store.insert_or_merge(_qso("DL3OTHER", station_callsign="DL0CLUB"))
    hub.store.insert_or_merge(_qso("DL4NET", _source="QRZ.com+LoTW"))
    out = hamqth_upload.HamqthUploadOutput(hub, "user", "pw", "DL4YM")
    asked, queued = [], []

    def verify(qso, with_mode):
        asked.append(qso.call)
        return {"log": True, "found": qso.call == "DL1HAS"}

    out._verify, out._enqueue = verify, lambda q: queued.append(q.call)

    def rows():
        return {q.call: (q.hamqth_qso_upload_status, q._source)
                for q in hub.store.get_all()}

    out._sync()
    assert _wait(lambda: rows()["DL1HAS"] == ("Y", "QLog+HamQTH"))
    assert queued == ["DL2NOT"] and sorted(asked) == ["DL1HAS", "DL2NOT", "DL4NET"]

    # after a rebuild the stored answer is used, without asking again
    hub.store.clear()
    hub.store.insert_or_merge(_qso("DL1HAS", _source="QLog"))
    asked.clear()
    out._sync()
    assert _wait(lambda: rows()["DL1HAS"] == ("Y", "QLog+HamQTH"))
    assert asked == []


def test_sync_uploads_nothing_without_a_log(monkeypatch, hub):
    monkeypatch.setattr(hamqth_upload, "_DELAY_S", 0)
    hub.store.insert_or_merge(_qso("DL1AAA"))
    out = hamqth_upload.HamqthUploadOutput(hub, "user", "pw", "DL4YM")
    queued = []
    out._verify = lambda qso, with_mode: {"log": False, "found": False}
    out._enqueue = queued.append
    out._sync()
    assert queued == []


def test_a_rejected_qso_stays_in_the_overview(monkeypatch, hub):  # noqa: F811
    monkeypatch.setattr(hamqth_upload, "_DELAY_S", 0)
    answer = {"status": 400, "body": b"Unknown band"}

    def urlopen(*_a, **_kw):
        response = io.BytesIO(answer["body"])
        response.status = answer["status"]
        return response

    monkeypatch.setattr(hamqth_upload.urllib.request, "urlopen", urlopen)
    hub.store.insert_or_merge(_qso("DL1AAA", _source="QLog"))
    out = hamqth_upload.HamqthUploadOutput(hub, "user", "pw", "DL4YM")
    qso = hub.store.get_all()[0]
    qso._live = True
    out.handle(qso)
    assert _wait(lambda: not out._queued), "not processed"

    (waiting, reason), = out.waiting()
    assert waiting.call == "DL1AAA"
    assert reason.startswith("Abgelehnt: Unknown band")

    # neither the retry timer nor the comparison sends it again
    queued = []
    enqueue, out._enqueue = out._enqueue, queued.append
    out._verify = lambda q, with_mode: {"log": True, "found": False}
    out._requeue_pending()
    out._sync()
    assert queued == []
    assert out.waiting()[0][1].startswith("Abgelehnt")

    # the user can
    out._enqueue = enqueue
    answer.update(status=200, body=b"QSO saved")
    out.retry()
    assert _wait(lambda: not out.waiting())
    assert _wait(
        lambda: hub.store.get_all()[0].hamqth_qso_upload_status == "Y")


def test_a_web_page_is_not_uploaded(monkeypatch, hub):  # noqa: F811
    def urlopen(*_a, **_kw):
        response = io.BytesIO(b"<html>maintenance</html>")
        response.status = 200
        return response

    monkeypatch.setattr(hamqth_upload.urllib.request, "urlopen", urlopen)
    out = hamqth_upload.HamqthUploadOutput(hub, "user", "pw", "DL4YM")
    assert out._post(_qso("DL1AAA")) is False
