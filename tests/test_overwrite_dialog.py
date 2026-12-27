import time


def test_new_value_can_be_looked_up_and_edited(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication
    from adif_hub.gui.qlog_overwrite_dialog import QlogOverwriteDialog

    app = QApplication.instance() or QApplication([])

    class Lookup:
        def lookup(self, call):
            return {"qth": "Västerås"} if call == "SM5DXR" else {}

    changes = [{"id": i, "call": call, "date": "2025-08-30", "field": field,
                "old": "72471 vÃ¤sterÃ", "new": "72471 västerÃ"}
               for i, (call, field) in enumerate(
                   [("SM5DXR", "qth"), ("DL1AAA", "qth"), ("SM5DXR", "address")])]
    dialog = QlogOverwriteDialog(changes, lookups={"Test": Lookup})
    dialog._check_all(False)
    dialog.look_up([0, 1], "Test")
    end = time.monotonic() + 3
    while dialog._busy and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)
    assert "DL1AAA" in dialog.status.text()
    assert [c["new"] for c in dialog.selected()] == ["Västerås"]
    dialog.table.item(2, 4).setText("Gatan 1, Västerås")
    dialog.table.item(2, 0).setCheckState(Qt.CheckState.Checked)
    assert [c["new"] for c in dialog.selected()] == ["Västerås", "Gatan 1, Västerås"]
