"""Overview of uploads that have not gone through yet."""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHeaderView, QLabel,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .plain_errors import plain_error
from ..outputs.base import upload_key


class UploadQueueDialog(QDialog):
    """Lists waiting QSOs per service and lets the user retry them."""

    def __init__(self, outputs: list, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Wartende Uploads")
        self.resize(850, 450)
        self._outputs = [o for o in outputs if o.remote]
        self._rows: list[tuple] = []        # (output, key)

        layout = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Dienst", "Call", "Datum / Zeit", "Band", "Mode", "Grund"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        for column in range(5):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)

        buttons = QDialogButtonBox()
        self.retry_button = buttons.addButton(
            "Erneut versuchen", QDialogButtonBox.ButtonRole.ActionRole)
        self.retry_button.clicked.connect(self.retry)
        buttons.addButton("Schließen", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        # The uploads run in the background: keep the list current.
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(2000)
        self._shown: list | None = None
        self.refresh()

    def refresh(self) -> None:
        entries = []
        for output in self._outputs:
            for qso, reason in output.waiting():
                if not output.enabled:
                    reason = "Ausgabe ist deaktiviert" + (f" – {reason}" if reason else "")
                reason = plain_error(reason)
                values = (output.label, qso.call,
                          f"{qso.qso_date} {str(qso.time_on or '')[:5]}",
                          qso.band, qso.mode, reason or "wartet auf den Versand")
                entries.append((output, upload_key(qso), values))
        if entries == self._shown:
            return                          # keep the selection
        self._shown = entries
        self._rows = [(output, key) for output, key, _ in entries]
        self.table.setRowCount(len(entries))
        for row, (_, _, values) in enumerate(entries):
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                self.table.setItem(row, column, item)
        self.retry_button.setEnabled(bool(entries))
        self.summary.setText(
            (f"{len(entries)} Upload(s) offen. „Erneut versuchen“ gilt für die "
             "markierten Zeilen, ohne Markierung für alle."
             if entries else "Keine offenen Uploads.")
            + " Bei Wavelog und HRDLog erscheinen Fehlschläge seit dem Programmstart.")

    def retry(self) -> None:
        rows = {i.row() for i in self.table.selectedIndexes()} or range(len(self._rows))
        wanted: dict = {}
        for row in rows:
            output, key = self._rows[row]
            wanted.setdefault(output, set()).add(key)
        for output, keys in wanted.items():
            output.retry(keys)
        self.table.clearSelection()
        self.refresh()
