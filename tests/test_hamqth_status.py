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
