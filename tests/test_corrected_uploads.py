"""A contact corrected in QLog while it waits; foreign station callsigns."""
import datetime as dt
import time

from adif_hub.core.hub import AdifHub
from adif_hub.core.qso import QSO
from adif_hub.outputs.base import UploadOutput, own_contact


def _qso(call, source="QLog", live=True):
    q = QSO(call=call, qso_date=dt.date(2026, 5, 1), time_on=dt.time(10, 0),
            band="20m", mode="CW", _source=source)
    q._live = live
    q._origin = "1"
    return q


def _wait(cond):
    end = time.monotonic() + 5
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return cond()


class Upload(UploadOutput):
    label = "test"
    online = False

    def __init__(self, hub):
        super().__init__(hub, "test")
        self.sent = []

    def post(self, qso):
        if self.online:
            self.sent.append(qso.call)
        return self.online


def test_corrected_call_is_uploaded(tmp_path):
    hub = AdifHub(db_path=tmp_path / "q.db")
    out = Upload(hub)
    hub.add_output(out.handle)
    hub.start()
    try:
        hub.post(_qso("DL1AAB"))
        assert _wait(lambda: [q.call for q, _ in out.waiting()] == ["DL1AAB"])
        changed = _qso("DL1AAA", live=False)
        changed._from_update = True
        changed._previous = hub.store.origins("QLog")["1"]
        hub.post(changed)
        assert _wait(lambda: [q.call for q, _ in out.waiting()] == ["DL1AAA"])

        import threading
        threading.Thread(target=out._run_single, args=(out.post,),
                         daemon=True).start()
        assert _wait(lambda: out._queue.empty())
        out.online = True
        out.retry()
        assert _wait(lambda: not out.waiting())
        assert out.sent == ["DL1AAA"]
    finally:
        hub.stop()


def test_own_contact():
    q = _qso("DL1AAA")
    for station, own in (("", True), ("DL4ABC/P", True), ("OE/DL4ABC", True),
                         ("DL0XYZ", False)):
        q.station_callsign = station
        assert own_contact(q, "DL4ABC") is own
