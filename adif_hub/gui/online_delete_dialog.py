"""Show what was found online and let the user confirm the deletion."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from ..core.online_delete import Item

_STATES = {"found": "gefunden", "shared": "behalten?", "unchecked": "ungeprüft",
           "manual": "nicht per Hub", "error": "Fehler"}
_DELETABLE = ("QRZ.com", "Wavelog", "HamQTH", "HRDLog")


class OnlineDeleteDialog(QDialog):
    def __init__(self, qsos: list, items: list[Item], parent=None,
                 asked: list[str] | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("QSOs löschen – lokal und online")
        self.resize(760, 420)
        layout = QVBoxLayout(self)

        label = QLabel(
            f"<b>{len(qsos)} QSO(s)</b> werden lokal gelöscht, die angehakten "
            "Einträge auch beim Dienst. <b>Online-Löschen lässt sich nicht "
            "rückgängig machen.</b> QSOs mit einem „Fehler“ bleiben lokal "
            "erhalten. Lokale Logbuchprogramme (z. B. QLog) und ADIF-Dateien "
            "werden nicht verändert.")
        label.setWordWrap(True)
        layout.addWidget(label)

        if asked is not None:
            missing = [s for s in _DELETABLE if s not in asked]
            text = "Abgefragt: " + (", ".join(asked) or "–")
            if missing:
                text += (". <b>Nicht eingerichtet, dort bleibt alles stehen:</b> "
                         + ", ".join(missing))
            note = QLabel(text)
            note.setWordWrap(True)
            layout.addWidget(note)

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["QSO / Dienst", "Status", "Details"])
        self._boxes: list[tuple[QTreeWidgetItem, Item]] = []
        for qso in qsos:
            when = f"{qso.qso_date:%d.%m.%Y}" if qso.qso_date else "?"
            when += f" {qso.time_on:%H:%M}" if qso.time_on else ""
            top = QTreeWidgetItem([f"{qso.call}  {when}  {qso.band} {qso.mode}"])
            self._tree.addTopLevelItem(top)
            own = [i for i in items if i.qso is qso]
            if not own:
                top.addChild(QTreeWidgetItem(["–", "", "bei den abgefragten Diensten nicht gefunden"]))
            for item in own:
                row = QTreeWidgetItem(
                    [item.service, _STATES[item.state], item.text])
                if item.state in ("found", "unchecked", "shared"):
                    row.setCheckState(0, Qt.CheckState.Unchecked
                                      if item.state == "shared"
                                      else Qt.CheckState.Checked)
                    self._boxes.append((row, item))
                top.addChild(row)
            top.setExpanded(True)
        self._tree.setColumnWidth(0, 260)
        self._tree.setColumnWidth(1, 100)
        layout.addWidget(self._tree)

        # Enter must never delete: the dialog appears unannounced after the
        # search, so "Abbrechen" is the only default button.
        buttons = QDialogButtonBox()
        confirm = buttons.addButton(f"{len(qsos)} QSO(s) endgültig löschen",
                                    QDialogButtonBox.ButtonRole.DestructiveRole)
        confirm.setAutoDefault(False)
        confirm.clicked.connect(self.accept)
        cancel = buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText("Abbrechen")
        cancel.setDefault(True)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.confirm_button = confirm

    def selected(self) -> list[Item]:
        return [item for row, item in self._boxes
                if row.checkState(0) == Qt.CheckState.Checked]
