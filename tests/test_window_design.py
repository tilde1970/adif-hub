"""The window draws itself; figures and chips work."""
import datetime as dt

from adif_hub.core import secrets
from adif_hub.core.qso import QSO
from adif_hub.gui.dashboard import figures


def _qso(call, **kw):
    return QSO(call=call, qso_date=dt.date(2026, 1, 1), time_on=dt.time(1, 0), **kw)


def test_figures_count_an_entity_once():
    records = [_qso("DL1AAA", dxcc="230", country="Germany", lotw_qsl_rcvd="Y"),
               _qso("DL2BBB", country="GERMANY"), _qso("K1ABC", country="United States")]
    values = figures(records, lambda q: q.lotw_qsl_rcvd == "Y")
    assert values["total"][0] == "3" and values["countries"] == ("2", "1 bestätigt")
    assert values["confirmed"] == ("33 %", "1 von 3")


def test_chips_and_painting(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication
    from adif_hub.builder import build_sources, build_outputs
    from adif_hub.core.hub import AdifHub
    from adif_hub.gui.main_window import MainWindow

    monkeypatch.setattr(secrets, "strip_and_persist", lambda cfg: (cfg, True))
    app = QApplication.instance() or QApplication([])
    hub = AdifHub(db_path=tmp_path / "q.db")
    hub.store.insert_or_merge(_qso("DL1AAA", band="20m", mode="FT8",
                                   lotw_qsl_rcvd="Y", eqsl_qsl_rcvd="N"))
    cfg = {"ui": {"check_updates": False},
           "sources": {"wsjtx": {"enabled": True},
                       "lotw": {"enabled": True, "username": "x", "password": "x"}},
           "outputs": {"adif_file": {"enabled": False},
                       "udp_feed": {"enabled": True}}}
    window = MainWindow(hub, build_sources(cfg, hub), build_outputs(cfg, hub),
                        config=cfg, config_path=tmp_path / "c.yaml")
    window._insert_rows(hub.store.get_all())
    window._refresh_dashboard()
    errors = []
    monkeypatch.setattr("sys.excepthook", lambda *e: errors.append(e))
    window.resize(1200, 700)
    window.show()
    window.grab()
    app.processEvents()
    assert not errors

    assert "band:20m" in window._chips.chips
    window._chips.chips["band:20m"].click()
    assert window._search_box.text() == "band:20m"
    window._chips.chips["band:20m"].click()
    assert window._search_box.text() == ""
    window._chips.chips["unconfirmed"].click()
    assert window._only_unconfirmed
    window._chips.chips["all"].click()
    assert not window._only_unconfirmed
    window.close()


def test_switch_clicks_the_source_button():
    from PyQt6.QtWidgets import QApplication
    from adif_hub.gui.status_widget import _SourceRow

    app = QApplication.instance() or QApplication([])
    seen = []
    row = _SourceRow("wsjtx", "WSJT-X", on_toggle=seen.append,
                     initially_enabled=False)
    row.switch.click()
    row.switch.click()
    assert seen == [True, False] and app is not None
