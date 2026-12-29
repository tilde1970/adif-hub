"""Regression tests for the findings of the v0.9.14 review."""

import os
import sys
import types
from datetime import date, time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from adif_hub.core import online_delete as od  # noqa: E402
from adif_hub.core.hub import AdifHub  # noqa: E402
from adif_hub.core.qso import QSO, upload_key  # noqa: E402
from adif_hub.core.store import QsoStore  # noqa: E402
from adif_hub.outputs.base import PendingUploads  # noqa: E402


def _qso(**kw):
    values = dict(call="DL1ABC", band="20m", mode="FT8",
                  qso_date=date(2026, 1, 5), time_on=time(12, 0))
    values.update(kw)
    return QSO(**values)


def test_upload_key_survives_the_adif_round_trip(tmp_path):
    qso = _qso(mode="FT4", time_on=time(12, 0, 1, 500000))
    pending = PendingUploads(tmp_path / "p.db")
    pending.add("qrz_upload", qso)
    assert upload_key(pending.load("qrz_upload")[0]) == upload_key(qso)
    # a key written by an older version is corrected on opening
    pending._conn.execute("UPDATE pending SET key='OLD'")
    pending._conn.commit()
    again = PendingUploads(tmp_path / "p.db")
    again.remove("qrz_upload", again.load("qrz_upload")[0])
    assert not again.load("qrz_upload")


def test_history_is_known_only_after_a_complete_read(tmp_path):
    store = QsoStore(tmp_path / "q.db")
    assert not store.history_known("QLog")       # first read starts
    store.insert_or_merge(_qso(_source="QLog"))  # … and is interrupted
    assert not store.history_known("QLog")
    store.history_done("QLog")
    assert store.history_known("QLog")


def test_old_database_counts_as_read(tmp_path):
    store = QsoStore(tmp_path / "q.db")
    store.insert_or_merge(_qso(_source="QLog"))
    assert store.history_known("QLog")


def test_cqrlog_stop_during_history_posts_nothing_live(tmp_path, monkeypatch):
    from adif_hub.sources import cqrlog

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, *a): pass
        def fetchall(self): return [{"id": i} for i in range(1, 50)]

    class Conn:
        def cursor(self): return Cursor()
        def close(self): pass

    fake = types.ModuleType("pymysql")
    fake.connect = lambda **kw: Conn()
    fake.cursors = types.SimpleNamespace(DictCursor=None)
    monkeypatch.setitem(sys.modules, "pymysql", fake)
    monkeypatch.setitem(sys.modules, "pymysql.cursors", fake.cursors)
    source = cqrlog.CqrlogSource(AdifHub(tmp_path / "q.db"))
    posted = []

    def post(qso):
        posted.append(qso)
        source._active = False          # stopped during the first record

    monkeypatch.setattr(source.hub, "post", post)
    monkeypatch.setattr(cqrlog, "_row_to_qso", lambda row: _qso())
    source._active = True
    source._poll()
    assert len(posted) == 1 and not posted[0]._live


def test_held_and_deleted_qsos_are_not_uploaded(tmp_path):
    hub = AdifHub(tmp_path / "q.db")
    stored, _ = hub.store.insert_or_merge(_qso(mode="FT4"))
    hub.hold([stored])
    assert hub.upload_state(stored) == "held"
    hub.release([stored])
    assert hub.upload_state(stored) == "ok"
    hub.store.delete([stored._db_id])
    assert hub.upload_state(_qso(mode="MFSK", submode="FT4")) == "deleted"
    hub.store.restore([stored])
    assert hub.upload_state(stored) == "ok"


def test_record_of_a_kept_qso_is_not_preselected():
    class Client:
        def list_qsos(self, callsign=None):
            return [{"id": 1, "call": "DL1ABC", "band": "20m", "mode": "FT8",
                     "qso_date": "2026-01-05 12:00:00"}]

    items = od.plan([od.Wavelog(Client())], [_qso(time_on=time(12, 1))],
                    kept=[_qso(my_gridsquare="JO41")])
    assert [i.state for i in items] == ["shared"]


def test_enter_does_not_delete():
    from adif_hub.gui.online_delete_dialog import OnlineDeleteDialog

    app = QApplication.instance() or QApplication([])
    qso = _qso()
    dialog = OnlineDeleteDialog([qso], [od.Item(qso, "QRZ.com", "found")],
                                asked=["QRZ.com"])
    dialog.show()
    app.processEvents()
    for widget in (dialog, dialog._tree):
        dialog.show()
        widget.setFocus()
        QTest.keyClick(widget, Qt.Key.Key_Return)
        assert dialog.result() == 0


def test_generic_log_mode_keeps_the_precise_one(tmp_path):
    store = QsoStore(tmp_path / "q.db")
    store.insert_or_merge(_qso(_source="LoTW"))
    for extra in ({"_catchup": True}, {}):
        stored, _ = store.insert_or_merge(_qso(mode="DATA", _source="QLog", **extra))
        assert stored.mode == "FT8" and store.count() == 1
