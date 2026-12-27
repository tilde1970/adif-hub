"""Regression tests for the problems found in the v0.5.0 review."""

import datetime as dt
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from adif_hub.core.adif_parser import AdifParser, AdifWriter
from adif_hub.core.hub import AdifHub
from adif_hub.core.qso import QSO
from adif_hub.core.store import _source_tier
from adif_hub.outputs import lotw_upload, wavelog
from adif_hub.outputs.base import UploadOutput
from adif_hub.sources.cqrlog import _row_to_qso
from adif_hub.sync.peer import PeerSyncServer


def _qso(call="DL1AAA", **kw):
    kw.setdefault("qso_date", dt.date(2026, 1, 1))
    kw.setdefault("time_on", dt.time(10, 0))
    kw.setdefault("band", "20m")
    kw.setdefault("mode", "FT8")
    return QSO(call=call, **kw)


def _wait(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def hub(tmp_path):
    h = AdifHub(db_path=tmp_path / "q.db")
    h.start()
    yield h
    h.stop()


def test_loading_barrier_waits_for_stored_qsos(hub):
    hub.begin_loading("qlog")
    seen = []
    done = threading.Event()
    hub.on_loading_complete(lambda: (seen.append(hub.store.count()), done.set()))
    for i in range(200):
        hub.post(_qso(f"DL{i}XY", _live=False))
    hub.end_loading("qlog")
    assert done.wait(10)
    assert seen == [200]


def test_tiers_follow_source_labels():
    assert _source_tier("WSJT-X") == _source_tier("WSJT-X ADIF") == 1
    assert _source_tier("QLog") == 2
    assert _source_tier("LoTW") == _source_tier("QRZ.com") == 3
    assert _source_tier("QLog+WSJT-X") == 1


def test_catchup_fills_and_upgrades_but_never_downgrades(hub):
    hub.store.insert_or_merge(_qso(name="Hans", lotw_qsl_rcvd="N",
                                   eqsl_qsl_rcvd="Y", _source="QLog"))
    _, action = hub.store.insert_or_merge(
        _qso(name="Peter", qth="Oelde", lotw_qsl_rcvd="Y", eqsl_qsl_rcvd="N",
             _source="QLog", _catchup=True))
    q = hub.store.get_all()[0]
    assert action == "merged"
    assert (q.name, q.qth, q.lotw_qsl_rcvd, q.eqsl_qsl_rcvd) == (
        "Hans", "Oelde", "Y", "Y")
    assert q._merged == 0


def test_status_feedback_keeps_newer_data_and_can_clear(hub):
    hub.store.insert_or_merge(_qso(lotw_qsl_rcvd="Y"))
    stale = _qso(lotw_qsl_rcvd="N")
    hub.post_status(stale, {"wavelog_qso_upload_status": "Y"})
    assert _wait(lambda: hub.store.get_all()[0].wavelog_qso_upload_status == "Y")
    assert hub.store.get_all()[0].lotw_qsl_rcvd == "Y"
    hub.post_status(stale, {"wavelog_qso_upload_status": ""})
    assert _wait(lambda: not hub.store.get_all()[0].wavelog_qso_upload_status)
    hub.post_status(_qso("NOBODY"), {"wavelog_qso_upload_status": "Y"})
    time.sleep(0.2)
    assert hub.store.count() == 1


class _Uploader(UploadOutput):
    def __init__(self, hub, ok):
        super().__init__(hub, "test")
        self.ok, self.sent = ok, []
        threading.Thread(target=self._run_single, args=(self._post,),
                         daemon=True).start()

    label = "test"

    def _post(self, qso):
        self.sent.append(qso.call)
        return self.ok


def test_failed_uploads_survive_restart(hub):
    first = _Uploader(hub, ok=False)
    first.handle(_qso("DL1AAA"))
    first.handle(_qso("DL2BBB", _live=False, _catchup=True))
    first.handle(_qso("DL3CCC", _live=False))          # plain history
    assert _wait(lambda: len(first.sent) == 2)

    second = _Uploader(hub, ok=True)                   # "restart"
    second.set_enabled(True)
    assert _wait(lambda: sorted(second.sent) == ["DL1AAA", "DL2BBB"])
    assert _wait(lambda: not second._pending.load("test"))


@pytest.mark.parametrize("rc,done", [(0, True), (8, True), (9, True), (1, False)])
def test_lotw_really_uploads(hub, monkeypatch, rc, done):
    calls = []

    class FakeProc:
        returncode = rc

        def __init__(self, cmd, **kw):
            calls.append(cmd)

        def communicate(self, timeout=None):
            return "", ""

        def poll(self):
            return rc

    monkeypatch.setattr(lotw_upload.subprocess, "Popen", FakeProc)
    out = lotw_upload.LotwUploadOutput(hub, station_location="Home")
    assert out._upload([_qso()]) is done
    assert "-u" in calls[0]
    assert calls[0][calls[0].index("-a") + 1] == "compliant"


def test_adif_roundtrip_with_umlauts():
    q = _qso(name="Jürgen", qth="Köln", comment="73")
    for text in (AdifWriter.record(q),                 # counts characters
                 "<call:6>DL1AAA <name:7>Jürgen <qth:5>Köln <comment:2>73 <eor>"):
        back = AdifParser.parse_string(text)[0]
        assert (back.name, back.qth, back.comment) == ("Jürgen", "Köln", "73")


def test_cqrlog_null_is_empty():
    q = _row_to_qso({"callsign": "DL1AAA", "name": None, "lotw_r": None})
    assert q.name == "" and q.lotw_qsl_rcvd == ""


def test_live_upload_does_not_create_wavelog_baseline(tmp_path, monkeypatch, hub):
    monkeypatch.setattr(wavelog, "_STATE_DIR", tmp_path)
    hub.store.insert_or_merge(_qso("DL9OLD"))
    out = wavelog.WavelogOutput(hub, "http://127.0.0.1:1", "key")
    out._mark_uploaded(_qso("DL1NEW"))
    out._schedule_initial_sync()
    assert out._queue.empty()


def test_stalled_peer_does_not_block_stop(hub):
    server = PeerSyncServer(hub, "k" * 64, port=0)
    server.start()
    port = server._server.server_address[1]
    client = socket.create_connection(("127.0.0.1", port))
    client.sendall(b"POST /api/sync HTTP/1.1\r\nContent-Length: 100\r\n\r\n")
    time.sleep(0.2)
    stopper = threading.Thread(target=server.stop)
    stopper.start()
    stopper.join(5)
    client.close()
    assert not stopper.is_alive()


_GUI = """
import sys, pathlib
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QTimer
app = QApplication([])
from adif_hub.core import secrets
secrets.get = lambda path: None
from adif_hub.core.hub import AdifHub
from adif_hub.gui.main_window import MainWindow
d = pathlib.Path(sys.argv[1]); h = AdifHub(db_path=d / "q.db"); h.start()
cfg = {"outputs": {"adif_file": {"path": str(d / "o.adi")}, "udp_feed": {"enabled": False},
                   "uaac": {"enabled": False}},
       "sources": {"wsjtx": {"enabled": False}}, "ui": {"enabled_outputs": ["adif_file"]}}
w = MainWindow(h, [], outputs=[], config=cfg, config_path=d / "c.yaml")
w._show_first_run_warning = lambda: None
w._apply_config(cfg); w._apply_config(cfg)
print("outputs", len(h._outputs))          # GUI callback + one ADIF output
w.show(); QTimer.singleShot(300, w.close); QTimer.singleShot(8000, lambda: app.exit(9))
rc = app.exec(); print("running", h._running); sys.exit(rc)
"""


def test_gui_reload_and_close(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen",
           "HOME": str(tmp_path), "PYTHONPATH": str(root)}
    r = subprocess.run([sys.executable, "-c", _GUI, str(tmp_path)], cwd=root,
                       env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "outputs 2" in r.stdout
    assert "running False" in r.stdout


@pytest.mark.parametrize("rc,ok,flag", [(0, True, "Y"), (8, True, ""), (1, False, "")])
def test_lotw_manual_upload_of_history(hub, monkeypatch, rc, ok, flag):
    runs = []

    class FakeProc:
        returncode = rc

        def __init__(self, cmd, **kw):
            runs.append(Path(cmd[cmd.index("-d") + 1]).read_text())

        def communicate(self, timeout=None):
            return "", "tqsl says no"

        def poll(self):
            return rc

    monkeypatch.setattr(lotw_upload.subprocess, "Popen", FakeProc)
    for call in ("DL1AAA", "DL2BBB"):
        hub.store.insert_or_merge(_qso(call))
    out = lotw_upload.LotwUploadOutput(hub, station_location="Home")
    result = []
    out.upload_now(hub.store.get_all(), on_done=lambda *a: result.append(a))
    assert _wait(lambda: result)
    time.sleep(0.2)
    assert len(runs) == 1 and "DL1AAA" in runs[0] and "DL2BBB" in runs[0]
    assert result[0][0] is ok and result[0][1]
    assert {q.lotw_qsl_sent for q in hub.store.get_all()} == {flag}


def test_gui_column_widths_persist(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication
    import yaml
    from adif_hub.core import secrets
    from adif_hub.gui.main_window import MainWindow

    monkeypatch.setattr(secrets, "strip_and_persist", lambda cfg: (cfg, True))
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "c.yaml"
    cfg = {"ui": {"check_updates": False}}

    def window(config):
        h = AdifHub(db_path=tmp_path / "w.db")
        h.start()
        return MainWindow(h, [], outputs=[], config=config, config_path=path)

    w = window(cfg)
    attr = w._active_cols[1][1]
    w._table.setColumnWidth(1, 213)
    w._shutdown()        # before the save timer fires
    saved = yaml.safe_load(path.read_text())
    assert saved["column_widths"] == {attr: 213}

    w = window(saved)
    assert w._table.columnWidth(1) == 213
    assert not w._sidebar.isHidden()
    w._sidebar_btn.click()
    assert w._sidebar.isHidden()
    assert yaml.safe_load(path.read_text())["ui"]["sidebar_visible"] is False
    hidden = window(yaml.safe_load(path.read_text()))
    assert hidden._sidebar.isHidden() and hidden._sidebar_btn.text() == "▶"
    hidden._shutdown()
    w._sidebar_btn.click()
    w._table.setColumnWidth(1, 5)    # narrower than the header label
    hint = w._min_column_width(1)
    assert w._table.columnWidth(1) == hint > 5
    assert w._config["column_widths"][attr] == hint
    w._shutdown()


def test_gui_tooltip_only_for_cut_off_text(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import QEvent, QPoint
    from PyQt6.QtGui import QHelpEvent
    from PyQt6.QtWidgets import (
        QApplication, QStyleOptionViewItem, QTableWidgetItem, QToolTip)
    from adif_hub.core import secrets
    from adif_hub.gui.main_window import MainWindow

    monkeypatch.setattr(secrets, "strip_and_persist", lambda cfg: (cfg, True))
    shown = []
    monkeypatch.setattr(QToolTip, "showText", lambda pos, text, w=None: shown.append(text))
    monkeypatch.setattr(QToolTip, "hideText", lambda: shown.append(None))
    app = QApplication.instance() or QApplication([])
    h = AdifHub(db_path=tmp_path / "t.db")
    h.start()
    w = MainWindow(h, [], outputs=[], config_path=tmp_path / "c.yaml",
                   config={"ui": {"check_updates": False}, "columns": ["name", "qth"]})
    table = w._table
    table.setRowCount(1)
    table.setItem(0, 0, QTableWidgetItem("<b> " + "very long name " * 20))
    table.setItem(0, 1, QTableWidgetItem("Bonn"))
    for col in (0, 1):
        event = QHelpEvent(QEvent.Type.ToolTip, QPoint(1, 1), QPoint(1, 1))
        table.itemDelegate().helpEvent(
            event, table, QStyleOptionViewItem(), table.model().index(0, col))
    assert shown[0].startswith("<qt>&lt;b&gt; very long name")
    assert shown[1] is None
    w._shutdown()


def test_file_dialog_shows_hidden_folders(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("HOME", str(tmp_path))
    from PyQt6.QtCore import QDir
    from PyQt6.QtWidgets import QApplication
    from adif_hub.gui import file_dialog

    app = QApplication.instance() or QApplication([])
    logs = tmp_path / ".local" / "share"
    logs.mkdir(parents=True)
    (logs / "wsjtx_log.adi").touch()
    for mode, start in (("open", "~/.local/share/wsjtx_log.adi"),
                        ("save", "~/.local/share/new.adi"), ("dir", "~/.local/share")):
        d = file_dialog.build(None, "t", start, mode)
        assert d.filter() & QDir.Filter.Hidden
        assert d.directory().absolutePath() == str(logs)
