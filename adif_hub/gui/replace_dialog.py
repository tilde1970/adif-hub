"""Ask which values of the log a callsign lookup may replace."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

_LABELS = {"name": "Name", "qth": "QTH", "gridsquare": "Locator",
           "country": "Land", "dxcc": "DXCC", "cqz": "CQ-Zone",
           "ituz": "ITU-Zone", "state": "State", "cont": "Kontinent",
           "iota": "IOTA", "lat": "Breite", "lon": "Länge",
           "email": "E-Mail", "web": "Web"}


class ReplaceDialog(QDialog):
    """Nothing is ticked at first: the log stays unless the user says so."""

    def __init__(self, differing: list[tuple],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Werte ersetzen?")
        self._differing = differing
        layout = QVBoxLayout(self)
        note = QLabel("Der Lookup kennt andere Werte als das Log. Angekreuzte "
                      "werden ersetzt. Bei QSOs von unterwegs stimmt meist das "
                      "Log, denn der Dienst nennt die Heimatadresse.")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["QSO", "Feld", "Im Log", "Neu"])
        self.tree.setRootIsDecorated(False)
        for qso, attr, new in differing:
            when = qso.qso_date.strftime("%d.%m.%Y") if qso.qso_date else ""
            item = QTreeWidgetItem([
                f"{qso.call}  {when}  {qso.band}", _LABELS.get(attr, attr),
                str(getattr(qso, attr)), str(new)])
            item.setCheckState(0, Qt.CheckState.Unchecked)
            self.tree.addTopLevelItem(item)
        for column in range(3):
            self.tree.resizeColumnToContents(column)
        layout.addWidget(self.tree)

        buttons = QDialogButtonBox()
        every = buttons.addButton("Alle ankreuzen",
                                  QDialogButtonBox.ButtonRole.ActionRole)
        every.clicked.connect(self.check_all)
        buttons.addButton("Angekreuzte ersetzen",
                          QDialogButtonBox.ButtonRole.AcceptRole)
        keep = buttons.addButton("Nichts ersetzen",
                                 QDialogButtonBox.ButtonRole.RejectRole)
        keep.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(680, 360)

    def check_all(self) -> None:
        for row in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(row).setCheckState(0, Qt.CheckState.Checked)

    def chosen(self) -> list[tuple]:
        return [entry for row, entry in enumerate(self._differing)
                if self.tree.topLevelItem(row).checkState(0)
                == Qt.CheckState.Checked]
