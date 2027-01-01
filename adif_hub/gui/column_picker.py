"""Dialog to choose the table columns."""

from __future__ import annotations
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QPushButton, QDialog, QTreeWidget,
    QTreeWidgetItem, QDialogButtonBox,
)
from .qso_table import _COLUMN_CATEGORIES, _DEFAULT_VISIBLE_ATTRS


class ColumnPickerDialog(QDialog):
    """Tree-based dialog for selecting which QSO columns appear in the table."""

    def __init__(self, active_attrs: list[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Spalten auswählen")
        self.setMinimumSize(380, 560)
        self._active_set = set(active_attrs)

        layout = QVBoxLayout(self)

        self._tree = QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.setColumnCount(1)

        for cat_label, cols in _COLUMN_CATEGORIES:
            cat_item = QTreeWidgetItem([cat_label])
            cat_item.setFlags(
                cat_item.flags() | Qt.ItemFlag.ItemIsAutoTristate
            )
            font = cat_item.font(0)
            font.setBold(True)
            cat_item.setFont(0, font)
            for col_label, attr in cols:
                child = QTreeWidgetItem([col_label])
                child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                child.setCheckState(
                    0,
                    Qt.CheckState.Checked if attr in self._active_set
                    else Qt.CheckState.Unchecked,
                )
                child.setData(0, Qt.ItemDataRole.UserRole, attr)
                cat_item.addChild(child)
            self._tree.addTopLevelItem(cat_item)

        self._tree.expandAll()
        layout.addWidget(self._tree)

        btn_row = QHBoxLayout()
        for label, slot in [
            ("Alle",      self._check_all),
            ("Keine",     self._check_none),
            ("Standard",  self._check_defaults),
        ]:
            b = QPushButton(label)
            b.clicked.connect(slot)
            btn_row.addWidget(b)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        bbox = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel
        )
        bbox.accepted.connect(self.accept)
        bbox.rejected.connect(self.reject)
        layout.addWidget(bbox)

    # ------------------------------------------------------------------

    def _set_all_checks(self, state: Qt.CheckState) -> None:
        for i in range(self._tree.topLevelItemCount()):
            cat = self._tree.topLevelItem(i)
            for j in range(cat.childCount()):
                cat.child(j).setCheckState(0, state)

    def _check_all(self) -> None:
        self._set_all_checks(Qt.CheckState.Checked)

    def _check_none(self) -> None:
        self._set_all_checks(Qt.CheckState.Unchecked)

    def _check_defaults(self) -> None:
        defaults = set(_DEFAULT_VISIBLE_ATTRS)
        for i in range(self._tree.topLevelItemCount()):
            cat = self._tree.topLevelItem(i)
            for j in range(cat.childCount()):
                child = cat.child(j)
                attr = child.data(0, Qt.ItemDataRole.UserRole)
                child.setCheckState(
                    0,
                    Qt.CheckState.Checked if attr in defaults
                    else Qt.CheckState.Unchecked,
                )

    def selected_attrs(self) -> list[str]:
        """Return checked attrs in category order."""
        result: list[str] = []
        for i in range(self._tree.topLevelItemCount()):
            cat = self._tree.topLevelItem(i)
            for j in range(cat.childCount()):
                child = cat.child(j)
                if child.checkState(0) == Qt.CheckState.Checked:
                    result.append(child.data(0, Qt.ItemDataRole.UserRole))
        return result
