"""QRZ.com responses are readable."""

import io

import pytest

from adif_hub.sources import qrz_logbook


def _response(*records, extra=""):
    adif = "".join(records).replace("<", "&lt;").replace(">", "&gt;")
    body = f"RESULT=OK&COUNT={len(records)}&ADIF={adif}{extra}".encode("utf-8")

    return lambda *a, **kw: io.BytesIO(body)


def _record(logid):
    return (f"<call:6>DL1AAA<qso_date:8>20260101<time_on:4>1000<band:3>20m"
            f"<mode:3>FT8<rst_sent:3>+03<name:6>Jürgen<comment:5>A & B"
            f"<app_qrzlog_logid:{len(str(logid))}>{logid}<eor>\n")


class _Store:
    def find_existing(self, qso, window_s=None):
        return None


class _Hub:
    store = _Store()

    def __init__(self):
        self.qsos = []

    def post(self, qso):
        self.qsos.append(qso)

    def after_stored(self, save):
        save()


def test_qrz_response_is_parsed(monkeypatch):
    monkeypatch.setattr(qrz_logbook.urllib.request, "urlopen",
                        _response(_record(41), _record(42)))
    hub = _Hub()
    count, cursor = qrz_logbook.QrzLogbookSource(hub, "key")._fetch_page(0)
    assert (count, cursor) == (2, 43)
    q = hub.qsos[0]
    assert (q.call, q.rst_sent, q.name, q.comment) == (
        "DL1AAA", "+03", "Jürgen", "A & B")


@pytest.mark.parametrize("body", [b"RESULT=FAIL&REASON=subscription required",
                                  b"RESULT=OK&COUNT=2&ADIF=garbage"])
def test_qrz_problems_are_not_silent(monkeypatch, body):
    monkeypatch.setattr(qrz_logbook.urllib.request, "urlopen",
                        lambda *a, **kw: io.BytesIO(body))
    with pytest.raises(RuntimeError):
        qrz_logbook.QrzLogbookSource(_Hub(), "key")._fetch_page(0)


def test_confirmations_are_posted_without_inserting(monkeypatch, tmp_path):
    from adif_hub.core.hub import AdifHub
    from adif_hub.core.qso import QSO
    from adif_hub.sources.qrz_logbook import QrzLogbookSource

    source = QrzLogbookSource(AdifHub(tmp_path / "q.db"), api_key="k")
    source._active = True
    posted, options = [], []
    monkeypatch.setattr(source.hub, "post_qrz_confirmation", posted.append)

    def page(after, extra=""):
        options.append(extra)
        return [QSO(call="DL1ABC", extra={"app_qrzlog_status": s})
                for s in ("C", "N")], after

    monkeypatch.setattr(source, "_request_page", page)
    assert source._fetch_confirmations() == 1 and len(posted) == 1
    assert options == [",STATUS:CONFIRMED"]
