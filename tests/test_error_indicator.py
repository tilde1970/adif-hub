"""Errors stay visible in the status bar until they are gone."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QProgressBar, QPushButton  # noqa: E402

from adif_hub.core.hub import SourceStatus  # noqa: E402
from adif_hub.gui.main_window import MainWindow  # noqa: E402


def test_error_stays_until_resolved():
    app = QApplication.instance() or QApplication([])  # noqa: F841

    class Source:
        source_id, label = "wavelog", "Wavelog Abruf"

    window = MainWindow.__new__(MainWindow)
    window.sources, window.outputs, window._errors = [Source()], [], {}
    window._error_btn = QPushButton()
    window._load_progress = QProgressBar()
    window._load_progress.setMaximum(1)
    window._load_progress.setValue(1)

    window._note_status("source", "wavelog", SourceStatus.ERROR, "kaputt")
    assert window._error_btn.text() == "⚠ 1 Fehler"
    assert window._error_btn.toolTip() == "Wavelog Abruf: kaputt"
    assert window._done_text() == "Geladen, mit Fehlern"

    # a retry, and the output of the same name, leave it alone
    window._note_status("source", "wavelog", SourceStatus.CONNECTING, "")
    window._note_status("output", "wavelog", SourceStatus.ACTIVE, "")
    assert not window._error_btn.isHidden()

    window._note_status("source", "wavelog", SourceStatus.ACTIVE, "")
    assert window._error_btn.isHidden()
    assert window._load_progress.format() == "✓ Bereit"
