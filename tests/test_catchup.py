"""Startup catch-up: QSOs logged while the Hub was closed must appear."""

import time

from adif_hub.core.hub import AdifHub
from adif_hub.sources.adif_file import AdifFileSource
from adif_hub.sources.fldigi import FldigiSource


def _rec(call, time_on="100000", extra=""):
    return (f"<call:{len(call)}>{call} <qso_date:8>20260101 <time_on:6>{time_on} "
            f"<band:3>20m <mode:3>FT8 {extra}<eor>\n")


def _wait(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def _run(tmp_path, make_source):
    log_file = tmp_path / "log.adi"
    hub = AdifHub(db_path=tmp_path / "q.db")
    hub.start()
    try:
        log_file.write_text(_rec("DL1AAA", extra="<lotw_qsl_sent:1>N "))
        src = make_source(hub, log_file)
        src.start()
        assert _wait(lambda: hub.store.count() == 1)
        src.stop()

        stored = hub.store.get_all()[0]
        stored.lotw_qsl_sent = "Y"
        stored._source = "LoTW"
        hub.post(stored)
        assert _wait(lambda: hub.store.get_all()[0].lotw_qsl_sent == "Y")

        with log_file.open("a") as fh:           # logged while "closed"
            fh.write(_rec("DL2BBB", "110000"))
        src = make_source(hub, log_file)
        src.start()
        assert _wait(lambda: hub.store.count() == 2)
        src.stop()
        by_call = {q.call: q for q in hub.store.get_all()}
        # old value from the log must not overwrite the stored status
        assert by_call["DL1AAA"].lotw_qsl_sent == "Y"
    finally:
        hub.stop()


def test_adif_watch_catches_up(tmp_path):
    _run(tmp_path, lambda hub, p: AdifFileSource(
        hub, p, one_shot=False, source_id="wsjtx_adif", label="WSJT-X ADIF",
        poll_interval=0.1))


def test_fldigi_catches_up(tmp_path):
    _run(tmp_path, lambda hub, p: FldigiSource(hub, p, poll_interval=0.1))
