"""tqsl exit codes 8/9: duplicates are done, refused records stay waiting."""
import datetime as dt
import time
from pathlib import Path

import pytest

from adif_hub.core.hub import AdifHub
from adif_hub.core.qso import QSO
from adif_hub.outputs import lotw_upload


def _qso(call):
    q = QSO(call=call, qso_date=dt.date(2026, 1, 1), time_on=dt.time(1, 0),
            band="20m", mode="FT8")
    q._live = True
    return q


def _wait(cond):
    end = time.monotonic() + 5
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return cond()


@pytest.fixture
def out(tmp_path, monkeypatch):
    """tqsl that refuses DL0BAD and already knows DL0DUP."""
    class Tqsl:
        def __init__(self, cmd, **kw):
            text = Path(cmd[-1]).read_text()
            calls = [c for c in ("DL0BAD", "DL0DUP", "DL1NEW", "DL2NEW") if c in text]
            dupes = calls.count("DL0DUP")
            new = len(calls) - dupes - calls.count("DL0BAD")
            self.returncode = 0 if new == len(calls) else 9 if new else 8
            self.stderr = ("Signing using Callsign X\nGridsquare mismatch on line 3\n"
                           "<CALL:6>DL0BAD\n" if "DL0BAD" in calls else "")
            note = (f"{dupes} duplicate QSO records" if dupes > 1
                    else "Duplicate QSO record" if dupes else "")
            Path(cmd[cmd.index("-t") + 1]).write_bytes(
                f"Command Line: x\r\n{note}\r\n".encode())

        def communicate(self, timeout=None):
            return "", self.stderr

        def poll(self):
            return self.returncode

    monkeypatch.setattr(lotw_upload.subprocess, "Popen", Tqsl)
    o = lotw_upload.LotwUploadOutput(AdifHub(db_path=tmp_path / "q.db"), "Home",
                                     batch_timeout_s=0.05)
    o.station_data = tmp_path / "none"
    return o


def test_batch_keeps_only_the_refused_record(out):
    batch = [_qso(c) for c in ("DL1NEW", "DL0BAD", "DL0DUP", "DL2NEW")]
    ok, refused = out._upload(batch, "Home")
    assert ok
    assert [(q.call, r) for q, r in refused] == [
        ("DL0BAD", "Abgelehnt: tqsl: Gridsquare mismatch on line 3")]


def test_queue_keeps_refused_and_drops_duplicate(out):
    out.handle(_qso("DL0BAD"))
    out.handle(_qso("DL0DUP"))
    assert _wait(lambda: [(q.call, r[:10]) for q, r in out.waiting()]
                 == [("DL0BAD", "Abgelehnt:")])


def test_manual_upload_reports_refused(out):
    done = []
    out.upload_now([_qso("DL1NEW"), _qso("DL0BAD")],
                   lambda ok, msg: done.append((ok, msg)))
    assert _wait(lambda: done)
    assert done[0][0] is False and "1 QSO(s) nicht übertragen" in done[0][1]
    assert [q.call for q, _ in out.waiting()] == ["DL0BAD"]
