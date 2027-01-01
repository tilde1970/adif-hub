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
