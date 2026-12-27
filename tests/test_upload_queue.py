import datetime as dt
import sqlite3
import time

from adif_hub.core.hub import AdifHub, SourceStatus
from adif_hub.core.qso import QSO
from adif_hub.outputs.base import PendingUploads, UploadOutput, upload_key


def _qso(call):
    q = QSO(call=call, qso_date=dt.date(2026, 1, 1), time_on=dt.time(1, 0),
            band="20m", mode="FT8")
    q._live = True
    return q


class Flaky(UploadOutput):
    label = "Flaky"

    def __init__(self, hub):
        super().__init__(hub, "flaky")
        self.ok = False
        import threading
        threading.Thread(target=lambda: self._run_single(self.post), daemon=True).start()

    def post(self, qso):
        if not self.ok:
            self._set_status(SourceStatus.ERROR, "Server nicht erreichbar")
        return self.ok


def _wait(cond):
    end = time.monotonic() + 3
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return cond()


def test_waiting_with_reason_and_retry(tmp_path, monkeypatch):
    out = Flaky(AdifHub(db_path=tmp_path / "q.db"))
    out.handle(_qso("DL1AAA"))
    out.handle(_qso("DL2BBB"))
    assert _wait(lambda: [r for _, r in out.waiting()] == ["Server nicht erreichbar"] * 2)
    out.ok = True
    out.retry({upload_key(_qso("DL2BBB"))})
    assert _wait(lambda: [q.call for q, _ in out.waiting()] == ["DL1AAA"])

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication
    from adif_hub.gui.upload_queue_dialog import UploadQueueDialog
    app = QApplication.instance() or QApplication([])
    out.remote = True
    dialog = UploadQueueDialog([out])
    assert dialog.table.rowCount() == 1
    assert dialog.table.item(0, 5).text() == "Server nicht erreichbar"
    dialog.retry()
    assert _wait(lambda: out.waiting() == [])
    dialog.refresh()
    assert dialog.table.rowCount() == 0 and not dialog.retry_button.isEnabled()


def test_old_pending_database_gets_the_error_column(tmp_path):
    path = tmp_path / "pending_uploads.db"
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE pending (output TEXT, key TEXT, adif TEXT, "
                  "PRIMARY KEY (output, key))")
    pending = PendingUploads(path)
    pending.add("x", _qso("DL1AAA"))
    assert [(q.call, e) for q, e in pending.entries("x")] == [("DL1AAA", "")]
