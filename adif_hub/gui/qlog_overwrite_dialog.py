"""Before/after list for overwriting values in QLog or Wavelog."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QHeaderView, QLabel,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

_FIELD_LABELS = {"name": "Name", "qth": "QTH", "gridsquare": "Grid",
                 "address": "Adresse", "qsl_via": "QSL via", "notes": "Notiz",
                 "comment": "Kommentar"}


class QlogOverwriteDialog(QDialog):
    """Lets the user tick which values get replaced."""

    def __init__(self, changes: list[dict], parent=None, target: str = "QLog",
                 hint: str = "leere Felder werden in jedem Fall ergänzt.") -> None:
        super().__init__(parent)
        self.setWindowTitle(f"In {target} überschreiben?")
        self.resize(850, 450)
        self._changes = changes

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            f"{len(changes)} Werte stehen in {target} anders. Nur angehakte Zeilen "
            f"werden überschrieben; {hint}"))

        self.table = QTableWidget(len(changes), 5)
        self.table.setHorizontalHeaderLabels(
            ["Call", "Datum", "Feld", f"Vorher ({target})", "Nachher"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        for r, ch in enumerate(changes):
            values = (ch["call"], ch["date"], _FIELD_LABELS.get(ch["field"], ch["field"]),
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

        everything = QCheckBox("Alle an- oder abhaken")
        everything.setChecked(True)
        everything.toggled.connect(self._check_all)
        layout.addWidget(everything)

        buttons = QDialogButtonBox()
        buttons.addButton("Schreiben", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Abbrechen", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _check_all(self, on: bool) -> None:
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        for row in range(self.table.rowCount()):
            self.table.item(row, 0).setCheckState(state)

    def selected(self) -> list[dict]:
        return [ch for r, ch in enumerate(self._changes)
                if self.table.item(r, 0).checkState() == Qt.CheckState.Checked]
