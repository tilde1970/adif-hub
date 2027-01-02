"""Callsign lookup fills gaps and leaves what the log says."""
import datetime as dt

from adif_hub.core.qso import QSO
from adif_hub.core.store import QsoStore
from adif_hub.gui.window_records import RecordActions
from adif_hub.utils import callsign_lookup


def test_fills_empty_fields_only(tmp_path, monkeypatch):
    store = QsoStore(tmp_path / "q.db")
    store.insert_or_merge(QSO(
        call="DL1AAA", qso_date=dt.date(2026, 1, 1), time_on=dt.time(1, 0),
        band="20m", mode="FT8", gridsquare="JN58", _source="QLog"))
    monkeypatch.setattr(callsign_lookup.QrzRuScraper, "lookup",
                        lambda self, call: {"gridsquare": "JO41CT", "name": "Max"})

    done = []

    class Window(RecordActions):
        class hub:
            pass

        class _bridge:
            class lookup_results_ready:
                emit = staticmethod(done.append)

        def statusBar(self):
            return type("Bar", (), {"showMessage": lambda *a: None})()

    window = Window()
    window.hub.store = store
    window._run_callsign_lookup(store.get_all(), "qrzru")
    for thread in __import__("threading").enumerate():
        if thread.name == "callsign-lookup":
            thread.join(5)
    qso = store.get_all()[0]
    assert (qso.gridsquare, qso.name) == ("JN58", "Max")
    assert done[0][1]["DL1AAA"][0] == ["name"]


def test_replacing_needs_a_tick(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication
    from adif_hub.gui.replace_dialog import ReplaceDialog

    app = QApplication.instance() or QApplication([])
    store = QsoStore(tmp_path / "q.db")
    store.insert_or_merge(QSO(
        call="DL1AAA", qso_date=dt.date(2026, 1, 1), time_on=dt.time(1, 0),
        band="20m", mode="FT8", gridsquare="JN58", name="Moritz", qth="Ulm",
        _source="QLog"))
    qso = store.get_all()[0]
    dialog = ReplaceDialog([(qso, "gridsquare", "JO41CT"), (qso, "name", "Max")])
    assert dialog.chosen() == []
    dialog.check_all()

    window = RecordActions()
    window.hub = type("Hub", (), {"store": store})()
    window._update_row = lambda q: None
    window.statusBar = lambda: type("Bar", (), {"showMessage": lambda *a: None})()
    window._replace_fields(dialog.chosen())
    stored, = store.get_all()
    assert (stored.gridsquare, stored.name, stored.qth) == ("JO41CT", "Max", "Ulm")
