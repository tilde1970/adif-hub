"""Show what was found online and let the user confirm the deletion."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from ..core.online_delete import Item

_STATES = {"found": "gefunden", "unchecked": "ungeprüft",
           "manual": "nicht per Hub", "error": "Fehler"}


class OnlineDeleteDialog(QDialog):
    def __init__(self, qsos: list, items: list[Item], parent=None) -> None:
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
                top.addChild(QTreeWidgetItem(["–", "", "online nicht gefunden"]))
            for item in own:
                row = QTreeWidgetItem(
                    [item.service, _STATES[item.state], item.text])
                if item.state in ("found", "unchecked"):
                    row.setCheckState(0, Qt.CheckState.Checked)
                    self._boxes.append((row, item))
                top.addChild(row)
            top.setExpanded(True)
        self._tree.setColumnWidth(0, 260)
        self._tree.setColumnWidth(1, 100)
        layout.addWidget(self._tree)

        buttons = QDialogButtonBox()
        buttons.addButton("Endgültig löschen",
                          QDialogButtonBox.ButtonRole.AcceptRole)
        cancel = buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText("Abbrechen")
        cancel.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected(self) -> list[Item]:
        return [item for row, item in self._boxes
                if row.checkState(0) == Qt.CheckState.Checked]
