"""Before/after list for overwriting values in QLog or Wavelog."""

from __future__ import annotations

import threading

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QHeaderView, QLabel,
    QMenu, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

_FIELD_LABELS = {"name": "Name", "qth": "QTH", "gridsquare": "Grid",
                 "address": "Adresse", "qsl_via": "QSL via", "notes": "Notiz",
                 "comment": "Kommentar"}


class QlogOverwriteDialog(QDialog):
    """Lets the user tick which values get replaced.

    The new value can be edited, or fetched from a callsign service via
    right-click (*lookups*: label → factory of an object with .lookup(call)).
    """

    _looked_up = pyqtSignal(object, str)    # ([(row, value)], message)

    def __init__(self, changes: list[dict], parent=None, target: str = "QLog",
                 hint: str = "leere Felder werden in jedem Fall ergänzt.",
                 lookups: dict | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"In {target} überschreiben?")
        self.resize(850, 450)
        self._changes = changes
        self._lookups = lookups or {}
        self._busy = False

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            f"{len(changes)} Werte stehen in {target} anders. Nur angehakte Zeilen "
            f"werden überschrieben; {hint}"))

        self.table = QTableWidget(len(changes), 5)
        self.table.setHorizontalHeaderLabels(
            ["Call", "Datum", "Feld", f"Vorher ({target})", "Nachher"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        for r, ch in enumerate(changes):
            values = (ch["call"], ch["date"], _FIELD_LABELS.get(ch["field"], ch["field"]),
                      ch["old"], ch["new"])
            for c, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if c != 4:      # only the new value can be edited
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(r, c, item)
            self.table.item(r, 0).setCheckState(Qt.CheckState.Checked)
        header = self.table.horizontalHeader()
        for c in (0, 1, 2):
            header.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        for c in (3, 4):
            header.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_context_menu)
        self._looked_up.connect(self._on_looked_up)

        self.status = QLabel(
            "Abgeschnittene Werte: Doppelklick auf „Nachher“ zum Bearbeiten"
            + (", Rechtsklick zum Online-Nachschlagen (liefert die heutigen "
               "Angaben zu Name, QTH und Grid)." if self._lookups else "."))
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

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

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() == 4:
            self._changes[item.row()]["new"] = item.text().strip()
            item.setToolTip(item.text())

    def _on_context_menu(self, pos) -> None:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        rows = [r for r in rows
                if self._changes[r]["field"] in ("name", "qth", "gridsquare")]
        if not (rows and self._lookups) or self._busy:
            return
        menu = QMenu(self)
        actions = {menu.addAction(f"Online nachschlagen → {label}  ({len(rows)})"): label
                   for label in self._lookups}
        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen:
            self.look_up(rows, actions[chosen])

    def look_up(self, rows: list[int], service: str) -> None:
        """Fetch the values for *rows* in the background."""
        self._busy = True
        self.status.setText(f"{service}: frage {len(rows)} Zeile(n) ab…")
        wanted = [(r, self._changes[r]["call"], self._changes[r]["field"])
                  for r in rows]

        def _work() -> None:
            found, missing, cache = [], [], {}
            try:
                lookup = self._lookups[service]()
                for row, call, field in wanted:
                    if call not in cache:
                        cache[call] = lookup.lookup(call)
                    value = (cache[call] or {}).get(field)
                    if value:
                        found.append((row, value))
                    else:
                        missing.append(call)
                message = f"{service}: {len(found)} Wert(e) übernommen."
                if missing:
                    message += " Nichts gefunden für: " + ", ".join(sorted(set(missing))[:8])
            except Exception as exc:
                message = f"{service}: {exc}"
            try:
                self._looked_up.emit(found, message)
            except RuntimeError:    # dialog already closed
                pass

        threading.Thread(target=_work, name="dialog-lookup", daemon=True).start()

    def _on_looked_up(self, found: list, message: str) -> None:
        self._busy = False
        for row, value in found:
            self.table.item(row, 4).setText(value)
            self.table.item(row, 0).setCheckState(Qt.CheckState.Checked)
        self.status.setText(message)

    def _check_all(self, on: bool) -> None:
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        for row in range(self.table.rowCount()):
            self.table.item(row, 0).setCheckState(state)

    def selected(self) -> list[dict]:
        return [ch for r, ch in enumerate(self._changes)
                if self.table.item(r, 0).checkState() == Qt.CheckState.Checked
                and ch["new"] and ch["new"] != ch["old"]]
