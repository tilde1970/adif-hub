"""Clearing fields and merging rows can be taken back."""

import os
from datetime import date, time

import pytest

pytest.importorskip("PyQt6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QDialog, QFileDialog, QListWidget, QMessageBox)

from adif_hub.core.hub import AdifHub  # noqa: E402
from adif_hub.core.qso import QSO  # noqa: E402
from adif_hub.gui.main_window import MainWindow  # noqa: E402
from adif_hub.gui.merge_dialog import MergeDialog  # noqa: E402


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    hub = AdifHub(tmp_path / "q.db")
    win = MainWindow(hub, config={}, config_path=tmp_path / "config.yaml")
    win._preloaded = True
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    yield win
    win.deleteLater()
    assert app


def _add(window, call, minute, **fields):
    fields.setdefault("_source", "QLog")
    window.hub.store.insert_or_merge(QSO(
        call=call, band="20m", mode="SSB", qso_date=date(2026, 5, 1),
        time_on=time(12, minute), **fields))
    window._reload_table()


def _state(window):
    return sorted(
        (q._db_id, q.call, q.name, q.qth, q.comment, q.lotw_qsl_rcvd,
         q._source, tuple(sorted(q.extra.items())))
        for q in window.hub.store.get_all())


def _restore(window, monkeypatch, tmp_path):
    (copy_file,) = (tmp_path / "backups").glob("geaendert_*.adi")
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *a: (str(copy_file), ""))
    window._on_restore_deleted()


def _clear_all_fields(window, monkeypatch):
    def accept(dialog):
        items = dialog.findChild(QListWidget)
        for i in range(items.count()):
            items.item(i).setCheckState(Qt.CheckState.Checked)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", accept)
    window._clear_qso_fields(window.hub.store.get_all())


def test_cleared_fields_come_back(window, monkeypatch, tmp_path):
    _add(window, "DL1AAA", 0, name="Anna", qth="Bonn", comment="a|b\nc",
         lotw_qsl_rcvd="Y", extra={"app_x": "1"})
    before = _state(window)
    _clear_all_fields(window, monkeypatch)
    assert window.hub.store.get_all()[0].name == ""

    _restore(window, monkeypatch, tmp_path)
    assert _state(window) == before
    assert window._model.record(0).name == "Anna", "the table shows it"


@pytest.mark.parametrize("keep", ["a", "b"])
@pytest.mark.parametrize("other_call", ["DL1AAA", "DL2BBB"])
def test_a_merge_can_be_taken_back(window, monkeypatch, tmp_path,
                                   keep, other_call):
    _add(window, "DL1AAA", 0, name="Anna", qth="Bonn")
    _add(window, other_call, 30, name="Bert", comment="nur B",
         lotw_qsl_rcvd="Y", _source="LoTW")
    before = _state(window)
    one, two = window.hub.store.get_all()
    monkeypatch.setattr(MergeDialog, "exec",
                        lambda d: QDialog.DialogCode.Accepted)
    # take the other record's values wherever they differ
    other = "b" if keep == "a" else "a"
    monkeypatch.setattr(MergeDialog, "result_choices", lambda d: (
        keep, {"name": other, "comment": other, "call": other}))
    window._merge_two_qsos(0, one, 1, two)
    assert window.hub.store.count() == 1

    _restore(window, monkeypatch, tmp_path)
    assert _state(window) == before


def test_a_later_confirmation_survives_the_restore(window, monkeypatch,
                                                   tmp_path):
    _add(window, "DL1AAA", 0, name="Anna")
    _clear_all_fields(window, monkeypatch)
    _add(window, "DL1AAA", 0, lotw_qsl_rcvd="Y", _source="LoTW")

    _restore(window, monkeypatch, tmp_path)
    (qso,) = window.hub.store.get_all()
    assert (qso.name, qso.lotw_qsl_rcvd) == ("Anna", "Y")
    assert qso._source.split("+") == ["QLog", "LoTW"]


def test_nothing_changes_without_a_safety_copy(window, monkeypatch, tmp_path):
    _add(window, "DL1AAA", 0, name="Anna")
    (tmp_path / "backups").write_text("a file, not a folder")
    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: errors.append(a[2]))
    _clear_all_fields(window, monkeypatch)
    assert errors and window.hub.store.get_all()[0].name == "Anna"
