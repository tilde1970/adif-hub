"""Before/after list for overwriting values in QLog."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHeaderView, QLabel,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

_FIELD_LABELS = {"name": "Name", "qth": "QTH", "gridsquare": "Grid"}


class QlogOverwriteDialog(QDialog):
    """Lets the user tick which QLog values get replaced."""

    def __init__(self, changes: list[dict], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("In QLog überschreiben?")
        self.resize(850, 450)
        self._changes = changes

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Diese Werte stehen in QLog anders. Nur angehakte Zeilen werden "
            "überschrieben; leere Felder werden in jedem Fall ergänzt."))

        self.table = QTableWidget(len(changes), 5)
        self.table.setHorizontalHeaderLabels(
            ["Call", "Datum", "Feld", "Vorher (QLog)", "Nachher (Hub)"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        for r, ch in enumerate(changes):
            values = (ch["call"], ch["date"], _FIELD_LABELS[ch["field"]],
                      ch["old"], ch["new"])
            for c, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.table.setItem(r, c, item)
            self.table.item(r, 0).setCheckState(Qt.CheckState.Checked)
        header = self.table.horizontalHeader()
        for c in (0, 1, 2):
            header.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        for c in (3, 4):
            header.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)

        buttons = QDialogButtonBox()
        buttons.addButton("Schreiben", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Abbrechen", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected(self) -> list[dict]:
        return [ch for r, ch in enumerate(self._changes)
                if self.table.item(r, 0).checkState() == Qt.CheckState.Checked]
