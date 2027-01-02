"""Sidebar sections: dragged by the title, order saved."""
import yaml

from adif_hub.core import secrets


def test_drag_and_restore(tmp_path, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
    from adif_hub.core.hub import AdifHub
    from adif_hub.gui.main_window import MainWindow
    from adif_hub.gui.sidebar import MovableBox, box_order

    monkeypatch.setattr(secrets, "strip_and_persist", lambda cfg: (cfg, True))
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "c.yaml"

    def window(ui):
        w = MainWindow(AdifHub(db_path=tmp_path / "q.db"), [], [],
                       config={"ui": ui}, config_path=path)
        w.resize(1000, 700)
        w.show()
        app.processEvents()
        return w

    first = window({"check_updates": False})
    assert box_order(first._left_layout) == ["sources", "outputs", "online"]
    online = first._left_layout.itemAt(3).widget()
    assert isinstance(online, MovableBox)
    title = QPoint(40, 4)
    top = online.mapFromParent(QPoint(40, 0))
    QTest.mousePress(online, Qt.MouseButton.LeftButton, pos=title)
    QTest.mouseMove(online, top)
    QTest.mouseMove(online, online.mapFromParent(QPoint(40, 0)))
    QTest.mouseRelease(online, Qt.MouseButton.LeftButton, pos=title)
    assert box_order(first._left_layout) == ["online", "sources", "outputs"]
    saved = yaml.safe_load(path.read_text())["ui"]["sidebar_order"]
    assert saved == ["online", "sources", "outputs"]
    first.close()

    second = window({"check_updates": False, "sidebar_order": ["outputs", "gone"]})
    assert box_order(second._left_layout) == ["outputs", "sources", "online"]
    second.close()
