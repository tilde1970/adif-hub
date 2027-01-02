"""Dialog to merge two rows of the table."""

from __future__ import annotations
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QTableWidget,
    QTableWidgetItem, QLabel, QHeaderView, QAbstractItemView, QDialog,
    QDialogButtonBox, QButtonGroup, QRadioButton,
)
from ..core.qso import QSO
from .qso_table import _COLUMN_LABELS


class MergeDialog(QDialog):
    """Side-by-side dialog for manually merging two QSO rows.

    The user picks:
      1. Which row is the *keeper* (the other is deleted).
      2. For each field that differs between the two QSOs: which value to keep.

    Key/identity fields (call, band, mode, date, time) are always taken from
    the keeper and cannot be overridden to avoid breaking the store key lookup.
    """

    # Fields that form the store dedup key — locked to the keeper.
    _KEY_FIELDS = frozenset({"call", "band", "qso_date", "time_on", "mode"})

    def __init__(self, qso_a: QSO, qso_b: QSO, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("QSOs zusammenführen")
        self.setMinimumSize(740, 560)
        self.resize(900, 660)

        self._qso_a = qso_a
        self._qso_b = qso_b
        # fname → QButtonGroup (button id 0 = A, 1 = B)
        self._groups: dict[str, QButtonGroup] = {}

        layout = QVBoxLayout(self)

        # --- Keeper choice --------------------------------------------------
        id_a = self._qso_label(qso_a, "A")
        id_b = self._qso_label(qso_b, "B")

        keeper_box = QGroupBox("Welchen Datensatz behalten? (Der andere wird gelöscht)")
        keeper_row = QHBoxLayout(keeper_box)
        self._rb_keep_a = QRadioButton(id_a)
        self._rb_keep_a.setChecked(True)
        self._rb_keep_b = QRadioButton(id_b)
        self._keep_group = QButtonGroup(self)
        self._keep_group.addButton(self._rb_keep_a, 0)
        self._keep_group.addButton(self._rb_keep_b, 1)
        keeper_row.addWidget(self._rb_keep_a)
        keeper_row.addWidget(self._rb_keep_b)
        layout.addWidget(keeper_box)

        if qso_a.call.upper() != qso_b.call.upper():
            warning = QLabel(
                f"⚠ Verschiedene Rufzeichen ({qso_a.call} und {qso_b.call}): "
                "Das sind vermutlich zwei verschiedene Kontakte.")
            warning.setStyleSheet("color:#ff8800; font-weight:bold;")
            layout.addWidget(warning)

        layout.addWidget(QLabel(
            "Grau hinterlegte Zeilen sind Schlüsselfelder (immer aus dem behaltenen Datensatz).\n"
            "Bei abweichenden Werten die gewünschte Seite per Radio-Button wählen."
        ))

        # --- Field table ----------------------------------------------------
        fields = self._collect_fields()

        tbl = QTableWidget(len(fields), 3)
        tbl.setHorizontalHeaderLabels(["Feld", id_a, id_b])
        hdr = tbl.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        tbl.verticalHeader().setVisible(False)
        tbl.setAlternatingRowColors(True)

        dim = QColor(128, 128, 128)
        key_bg = QColor(60, 60, 80)

        for r, (fname, label, va, vb) in enumerate(fields):
            name_item = QTableWidgetItem(label)
            tbl.setItem(r, 0, name_item)

            if fname in self._KEY_FIELDS:
                # Locked — shown but not selectable
                for item, val in [(name_item, None),
                                  (QTableWidgetItem(va), va),
                                  (QTableWidgetItem(vb), vb)]:
                    item.setBackground(key_bg)
                    item.setForeground(dim)
                    item.setToolTip("Schlüsselfeld — aus dem behaltenen Datensatz")
                tbl.setItem(r, 1, QTableWidgetItem(va))
                tbl.setItem(r, 2, QTableWidgetItem(vb))
                for col in range(3):
                    it = tbl.item(r, col)
                    if it:
                        it.setBackground(key_bg)
                        it.setForeground(dim)
                        it.setToolTip("Schlüsselfeld — aus dem behaltenen Datensatz")

            elif va == vb:
                # Same value — no choice needed
                item_a = QTableWidgetItem(va or "—")
                item_b = QTableWidgetItem("(gleich)")
                item_a.setForeground(dim)
                item_b.setForeground(dim)
                tbl.setItem(r, 1, item_a)
                tbl.setItem(r, 2, item_b)

            else:
                # Different values — radio buttons
                grp = QButtonGroup(self)
                rb_a = QRadioButton(va if va else "—")
                rb_b = QRadioButton(vb if vb else "—")
                grp.addButton(rb_a, 0)
                grp.addButton(rb_b, 1)
                # Default: prefer non-empty; if both non-empty default to A
                if not va and vb:
                    rb_b.setChecked(True)
                else:
                    rb_a.setChecked(True)
                tbl.setCellWidget(r, 1, self._wrap_radio(rb_a))
                tbl.setCellWidget(r, 2, self._wrap_radio(rb_b))
                self._groups[fname] = grp

        tbl.resizeRowsToContents()
        layout.addWidget(tbl)

        # --- OK / Cancel ----------------------------------------------------
        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)
        if qso_a.call.upper() != qso_b.call.upper():
            # Enter must not merge what are probably two contacts
            btns.button(QDialogButtonBox.StandardButton.Ok).setAutoDefault(False)
            btns.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _wrap_radio(rb: QRadioButton) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.addWidget(rb)
        lay.addStretch()
        return w

    @staticmethod
    def _qso_label(qso: QSO, letter: str) -> str:
        date_str = qso.qso_date.strftime("%Y-%m-%d") if qso.qso_date else "?"
        time_str = qso.time_on.strftime("%H:%M") if qso.time_on else "?"
        return (f"QSO {letter}:  {qso.call or '?'}  "
                f"{date_str} {time_str}  {qso.band or '?'}  {qso.mode or '?'}")

    def _collect_fields(self) -> list[tuple[str, str, str, str]]:
        """Return [(fname, display_label, val_a, val_b)] for all relevant fields."""
        from dataclasses import fields as dc_fields

        def _fmt(val) -> str:
            if val is None or val == "":
                return ""
            if hasattr(val, "strftime"):
                if hasattr(val, "hour"):
                    return val.strftime("%H:%M:%S")
                return val.strftime("%Y-%m-%d")
            if isinstance(val, float):
                return f"{val:.4f}"
            return str(val)

        result: list[tuple[str, str, str, str]] = []

        for f in dc_fields(self._qso_a):
            if f.name.startswith("_") or f.name == "extra":
                continue
            va = _fmt(getattr(self._qso_a, f.name))
            vb = _fmt(getattr(self._qso_b, f.name))
            if va or vb:
                label = _COLUMN_LABELS.get(f.name, f.name.replace("_", " "))
                result.append((f.name, label, va, vb))

        # Extra (non-standard) fields from either QSO
        for k in sorted(set(self._qso_a.extra) | set(self._qso_b.extra)):
            va = self._qso_a.extra.get(k, "")
            vb = self._qso_b.extra.get(k, "")
            if va or vb:
                result.append((f"extra:{k}", f"{k} (extra)", va, vb))

        return result

    def result_choices(self) -> tuple[str, dict[str, str]]:
        """Return (keeper: 'a'|'b', {fname: 'a'|'b'}) for user-selectable fields."""
        keeper = "a" if self._keep_group.checkedId() == 0 else "b"
        choices = {
            fname: ("a" if grp.checkedId() == 0 else "b")
            for fname, grp in self._groups.items()
        }
        return keeper, choices
