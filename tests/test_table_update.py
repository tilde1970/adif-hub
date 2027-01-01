"""Updating table rows while the table is sorted."""

import os
from datetime import date, time

import pytest

pytest.importorskip("PyQt6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from adif_hub.core.hub import AdifHub  # noqa: E402
from adif_hub.core.qso import QSO  # noqa: E402
from adif_hub.gui.main_window import MainWindow  # noqa: E402


def _qso(call, db_id, band="20m"):
    qso = QSO(call=call, band=band, mode="FT8", name=f"name-{call}",
              qso_date=date(2026, 5, 1), time_on=time(10, db_id))
    qso._db_id = db_id
    qso._live = False
    return qso


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    hub = AdifHub(tmp_path / "q.db")
    win = MainWindow(hub, config={}, config_path=tmp_path / "config.yaml")
    win._preloaded = True
    yield win
    win.deleteLater()
    assert app


def _rows(win):
    columns = [attr for _, attr in win._active_cols]
    out = []
    for row in range(win._table.rowCount()):
        qso = win._table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        shown = win._table.item(row, columns.index("call")).text()
        assert shown == qso.call, "cells and record belong together"
        assert win._table.item(row, columns.index("band")).text() == qso.band
        out.append(qso.call)
    return out


def test_update_while_sorted_by_the_changing_column(window):
    window._insert_rows([_qso("AA1A", 1), _qso("BB1B", 2, "40m")])
    call = [attr for _, attr in window._active_cols].index("call")
    window._table.sortItems(call, Qt.SortOrder.AscendingOrder)
    window._on_qso(_qso("ZZ9Z", 1))
    assert sorted(_rows(window)) == ["BB1B", "ZZ9Z"]
    window._resort()
    assert _rows(window) == ["BB1B", "ZZ9Z"]


def test_changed_call_keeps_one_row(window):
    window._insert_rows([_qso("DL1ABC", 1)])
    window._on_qso(_qso("DL1ABC/P", 1))
    window._flush_pending()
    assert _rows(window) == ["DL1ABC/P"]


def test_records_that_look_alike_stay_apart(window):
    window._insert_rows([_qso("DL1ABC", 1)])
    twin = _qso("DL1ABC", 1)
    twin._db_id = 2                     # e.g. another own call
    window._on_qso(twin)
    window._flush_pending()
    assert window._table.rowCount() == 2


def _mark(window, *calls):
    window._table.clearSelection()
    for row in range(window._table.rowCount()):
        item = window._table.item(row, 0)
        if item.data(Qt.ItemDataRole.UserRole).call in calls:
            window._table.selectRow(row)


def test_context_menu_keeps_the_marked_record(window, monkeypatch):
    from PyQt6.QtCore import QPoint
    from PyQt6.QtWidgets import QMenu

    window._insert_rows([_qso("DL1AAA", 1), _qso("DL2BBB", 2)])
    _mark(window, "DL1AAA")

    def new_qso_arrives_then_delete(menu, *_args):
        window._on_qso(_qso("DL3NEW", 3))
        window._flush_pending()
        return next(a for a in menu.actions()
                    if a.text().startswith("Löschen  "))

    deleted = []
    monkeypatch.setattr(QMenu, "exec", new_qso_arrives_then_delete)
    window._delete_qsos = lambda rows, qsos: deleted.extend(q.call for q in qsos)
    window._on_table_context_menu(QPoint(0, 0))
    assert deleted == ["DL1AAA"]


def test_export_choices(window, monkeypatch):
    from PyQt6.QtWidgets import QInputDialog

    window._insert_rows([_qso("DL1AAA", 1), _qso("DL2BBB", 2)])
    offered = []

    def answer(_parent, _title, _text, choices, index, _editable):
        offered.extend(choices)
        window._on_qso(_qso("DL3NEW", 3))
        window._flush_pending()
        return choices[index], True

    monkeypatch.setattr(QInputDialog, "getItem", answer)
    _mark(window, "DL1AAA")
    window._table.setRowHidden(1 - window._table.currentRow(), True)
    ok, chosen = window._choose_export()
    assert ok and [q.call for q in chosen] == ["DL1AAA"]
    offered.clear()
    for row in range(window._table.rowCount()):
        window._table.setRowHidden(row, True)
    assert window._choose_export() == (True, None)
    assert offered == ["Alle QSOs"]          # no "nothing" that means all


def test_column_change_keeps_the_rows(window):
    window._insert_rows([_qso("AA1A", 1), _qso("BB1B", 2)])
    window._table.sortItems(
        [a for _, a in window._active_cols].index("call"))
    window._rebuild_columns()
    assert window._table.rowCount() == 2


def test_double_click_opens_the_card(window, monkeypatch):
    from adif_hub.gui.qso_card import QsoCard

    window._insert_rows([_qso("DL1AAA", 1)])
    opened = []
    monkeypatch.setattr(QsoCard, "exec",
                        lambda card: opened.append(card.windowTitle()))
    window._table.itemDoubleClicked.emit(window._table.item(0, 3))
    assert opened == ["QSO mit DL1AAA"]
