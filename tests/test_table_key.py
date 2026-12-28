"""A table row must be found again after the store rounded the time."""

import datetime as dt

from adif_hub.core.store import QsoStore
from adif_hub.gui.main_window import MainWindow

from tests.test_wavelog_status import _qso


def test_row_key_survives_fractional_seconds(tmp_path):
    store = QsoStore(tmp_path / "q.db")
    logged = _qso("5P4MG", _source="QLog")
    logged.time_on = dt.time(17, 18, 0, 361000)
    first, _ = store.insert_or_merge(logged)
    key = MainWindow._qso_key(first)
    update = _qso("5P4MG", _source="Wavelog")
    update.time_on = dt.time(17, 18)
    second, action = store.insert_or_merge(update)
    assert action == "merged"
    assert MainWindow._qso_key(second) == key
