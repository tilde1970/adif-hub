import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from adif_hub.core.hub import SourceStatus  # noqa: E402
from adif_hub.builder import missing_output_settings  # noqa: E402
from adif_hub.gui.status_widget import OnlinePanel  # noqa: E402


def test_both_directions_of_one_service_are_independent():
    app = QApplication.instance() or QApplication([])  # noqa: F841
    calls = []
    panel = OnlinePanel()
    panel.add("Wavelog", "down", "wavelog", "Wavelog", initially_enabled=False,
              on_toggle=lambda on: calls.append(("down", on)))
    panel.add("Wavelog", "up", "wavelog", "Wavelog", initially_enabled=False,
              on_toggle=lambda on: calls.append(("up", on)))
    panel._cells["up", "wavelog"].button.click()
    assert calls == [("up", True)]
    panel.update_status("down", "wavelog", SourceStatus.ERROR, "kaputt")
    assert "kaputt" in panel._cells["down", "wavelog"].button.toolTip()
    assert "kaputt" not in panel._cells["up", "wavelog"].button.toolTip()


def test_incomplete_upload_shows_what_is_missing():
    app = QApplication.instance() or QApplication([])  # noqa: F841
    cfg = {"outputs": {"hrdlog_upload": {"enabled": True, "callsign": "",
                                         "upload_code": "x"}}}
    assert missing_output_settings(cfg) == {"hrdlog_upload": "Rufzeichen fehlt"}
    panel = OnlinePanel()
    panel.add_hint("HRDLog", "Rufzeichen fehlt")
    assert panel._placeholders["HRDLog", "up"].text() == "Rufzeichen fehlt"
    assert not panel.is_empty()


def test_start_and_stop_all_move_the_switches():
    from adif_hub.gui.main_window import MainWindow
    from adif_hub.gui.status_widget import SourceStatusPanel

    app = QApplication.instance() or QApplication([])  # noqa: F841

    class Source:
        def __init__(self, source_id):
            self.source_id, self.running = source_id, False

        def start(self):
            self.running = True

        def stop(self):
            self.running = False

    calls = []
    window = MainWindow.__new__(MainWindow)
    window.sources = [Source("wsjtx"), Source("lotw")]
    window._status_panel, window._online_panel = SourceStatusPanel(), OnlinePanel()
    window._status_panel.add_source("wsjtx", "WSJT-X", initially_enabled=False,
                                    on_toggle=calls.append)
    window._online_panel.add("LoTW", "down", "lotw", "LoTW", initially_enabled=False,
                             on_toggle=calls.append)

    class Hub:
        def get_source_status(self, source_id):
            return SourceStatus.ACTIVE, ""

    window.hub = Hub()
    window._show_source_status = lambda *a: None
    window._update_enabled_list = lambda *a: None
    buttons = (window._status_panel._rows["wsjtx"].button,
               window._online_panel._cells["down", "lotw"].button)

    window._on_start_all_sources()
    assert all(b.isChecked() for b in buttons) and buttons[0].text().startswith("☑")
    assert "ist ein" in buttons[1].toolTip()
    window._on_stop_all_sources()
    assert not any(b.isChecked() for b in buttons)
    assert buttons[0].text().startswith("☐") and "ist aus" in buttons[1].toolTip()
    assert calls == []      # switched once, by the menu action itself
