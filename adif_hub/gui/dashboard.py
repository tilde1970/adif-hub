"""Above the table: key figures and filter chips."""

from __future__ import annotations

from datetime import datetime, timezone

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                             QVBoxLayout, QWidget)

from ..core.qso import QSO
from . import design


def figures(qsos: list[QSO], confirmed) -> dict[str, tuple[str, str]]:
    """(value, note) of each figure; *confirmed(qso)* says what counts."""
    today = datetime.now(timezone.utc).date()
    todays = [q for q in qsos if q.qso_date == today]
    last = max((q.time_on for q in todays if q.time_on), default=None)
    good = [q for q in qsos if confirmed(q)]
    # one entity, whether a record carries the number or only the name
    numbers = {q.country.upper(): q.dxcc for q in qsos if q.country and q.dxcc}

    def entities(records):
        found = (q.dxcc or numbers.get(q.country.upper(), q.country.upper())
                 for q in records)
        return {e for e in found if e}

    return {
        "total": (str(len(qsos)), ""),
        "today": (str(len(todays)),
                  f"zuletzt {last:%H:%M} UTC" if last else ""),
        "confirmed": (f"{round(100 * len(good) / len(qsos))} %" if qsos else "–",
                      f"{len(good)} von {len(qsos)}" if qsos else ""),
        "countries": (str(len(entities(qsos))),
                      f"{len(entities(good))} bestätigt" if qsos else ""),
    }


_TITLES = {"total": "QSOS GESAMT", "today": "HEUTE (UTC)",
           "confirmed": "BESTÄTIGT", "countries": "LÄNDER"}


class KpiBar(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.cards: list[QFrame] = []
        self.values: dict[str, QLabel] = {}
        self.titles: list[QLabel] = []
        self.notes: dict[str, QLabel] = {}
        for key, title in _TITLES.items():
            card = QFrame()
            card.setObjectName("kpi")
            box = QVBoxLayout(card)
            box.setContentsMargins(14, 8, 14, 8)
            box.setSpacing(0)
            self.titles.append(QLabel(title))
            box.addWidget(self.titles[-1])
            line = QHBoxLayout()
            self.values[key], self.notes[key] = QLabel("–"), QLabel()
            line.addWidget(self.values[key])
            line.addWidget(self.notes[key])
            line.addStretch()
            box.addLayout(line)
            self.cards.append(card)
            row.addWidget(card, 1)
        self.restyle()

    def restyle(self) -> None:
        c = design.colors()
        for card in self.cards:
            card.setStyleSheet(f"QFrame#kpi {{ background:{c['card']};"
                               " border-radius:10px; }")
        for label in self.titles:
            label.setStyleSheet(f"color:{c['muted']}; font-size:10px;"
                                " font-weight:bold;")
        for label in self.values.values():
            label.setStyleSheet("font-size:24px; font-weight:bold;")
        for label in self.notes.values():
            label.setStyleSheet(f"color:{c['muted']}; font-size:11px;"
                                " padding-top:7px;")

    def show_figures(self, values: dict[str, tuple[str, str]]) -> None:
        for key, (value, note) in values.items():
            self.values[key].setText(value)
            self.notes[key].setText(note)


class ChipBar(QWidget):
    """One click filters. *clicked* carries the key of the chip."""

    clicked = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(6)
        self._row.addStretch()
        self.chips: dict[str, QPushButton] = {}
        self._active: set[str] = set()

    def set_chips(self, chips: list[tuple[str, str]]) -> None:
        """Show *chips* as (key, label), in this order."""
        if [(k, b.text()) for k, b in self.chips.items()] == chips:
            return
        for button in self.chips.values():
            self._row.removeWidget(button)
            button.deleteLater()
        self.chips = {}
        for index, (key, label) in enumerate(chips):
            button = QPushButton(label)
            button.clicked.connect(lambda _=False, k=key: self.clicked.emit(k))
            self._row.insertWidget(index, button)
            self.chips[key] = button
        self.set_active(self._active)

    def set_active(self, keys: set[str]) -> None:
        self._active = set(keys)
        c = design.colors()
        for key, button in self.chips.items():
            on = key in self._active
            colors = (f"background:{design.BLUE}; color:white;"
                      f" border:1px solid {design.BLUE};" if on else
                      f"background:transparent; color:{c['muted']};"
                      f" border:1px solid {c['muted']};")
            # Qt draws square corners if the radius exceeds half the height,
            # so the height is fixed rather than left to the font.
            height = max(24, button.fontMetrics().height() + 8)
            button.setFixedHeight(height)
            button.setStyleSheet(
                f"QPushButton {{ {colors} border-radius:{height // 2}px;"
                " padding:0 11px; font-size:11px; font-weight:bold; }")
