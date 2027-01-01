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
