import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QPalette  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from adif_hub.gui import theme  # noqa: E402


def test_switching_and_back_to_system():
    app = QApplication.instance() or QApplication([])
    style = app.style().name()
    window = lambda: app.palette().color(QPalette.ColorRole.Window)
    before = window()
    theme.apply("dark")
    assert window().lightness() < 128
    theme.apply("light")
    assert window().lightness() > 128
    theme.apply("system")
    assert window() == before and app.style().name() == style
