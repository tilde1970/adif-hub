"""Pick-list window for the search box: period, band, mode, country, source."""

from __future__ import annotations

from datetime import date, timedelta

from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog,
                             QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
                             QVBoxLayout, QWidget)

from ..core.search import parse_token, tokens

# key in the dialog → (search field, negated)
_CHOICES = {
    "band": ("band", False), "mode": ("mode", False), "land": ("country", False),
    "in": ("quelle", False), "not_in": ("quelle", True),
}
_NAMES = {"band": "band", "mode": "mode", "land": "land",
          "in": "quelle", "not_in": "-quelle"}


def split_query(query: str) -> tuple[dict[str, str], list[str]]:
    """What the dialog can show, and the terms that stay as typed."""
    chosen: dict[str, str] = {}
    rest: list[str] = []
    for token in tokens(query):
        term = parse_token(token)
        key = None
        # a typed "land:germany" means "contains": the lists cannot show that
        if term and term.field in ("mode", "country") and not term.exact:
            term = None
        if term and term.field == "datum" and not term.negated:
            key = "datum"
        elif term:
            key = next((k for k, choice in _CHOICES.items()
                        if choice == (term.field, term.negated)), None)
        if key and key not in chosen:
            chosen[key] = term.value
        else:
            rest.append(token)
    return chosen, rest


def build_query(chosen: dict[str, str], rest: list[str]) -> str:
    terms = list(rest)
    for key, value in chosen.items():
        if value:
            if " " in value:
                value = f'"{value}"'
            if key in ("mode", "land"):
                value = f"={value}"     # picked from the list: exactly that
            terms.append(f"{_NAMES.get(key, key)}:{value}")
    return " ".join(terms)


def _presets(today: date) -> dict[str, tuple[date, date]]:
    return {
        "Heute": (today, today),
        "Letzte 7 Tage": (today - timedelta(days=6), today),
        "Letzte 30 Tage": (today - timedelta(days=29), today),
        "Dieses Jahr": (date(today.year, 1, 1), today),
        "Letztes Jahr": (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)),
    }


def _bound(text: str, last: bool) -> date | None:
    """"2026", "2026-02" or "2026-02-03" → the first or last day of it."""
    try:
        parts = [int(p) for p in text.split("-")]
        if len(parts) == 3:
            return date(*parts)
        year, month = parts[0], parts[1] if len(parts) > 1 else (12 if last else 1)
        if not last:
            return date(year, month, 1)
        following = date(year + month // 12, month % 12 + 1, 1)
        return following - timedelta(days=1)
    except (ValueError, IndexError):
        return None


class FilterDialog(QDialog):
    """Edits the search text; everything it does can also be typed."""

    def __init__(self, query: str, choices: dict[str, list[str]],
                 parent: QWidget | None = None) -> None:
        """*choices*: values offered for "band", "mode", "land" and "source"."""
        super().__init__(parent)
        self.setWindowTitle("Filter")
        chosen, self._rest = split_query(query)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)

        self._preset = QComboBox()
        self._preset.addItems(["—", *_presets(date.today())])
        self._preset.textActivated.connect(self._use_preset)
        form.addRow("Zeitraum:", self._preset)

        start, dots, end = chosen.get("datum", "").partition("..")
        if not dots:
            end = start
        self._from_on, self._from = self._date_row(form, "von:", _bound(start, False))
        self._to_on, self._to = self._date_row(form, "bis:", _bound(end, True))

        self._combos: dict[str, QComboBox] = {}
        for key, label, values in (
                ("band", "Band:", "band"), ("mode", "Mode:", "mode"),
                ("land", "Land:", "land"), ("in", "Liegt bei:", "source"),
                ("not_in", "Liegt nicht bei:", "source")):
            combo = QComboBox()
            combo.setEditable(True)
            combo.addItems(["", *choices.get(values, [])])
            index = next((i for i in range(combo.count())
                          if combo.itemText(i).lower() == chosen.get(key, "")), -1)
            if index >= 0:
                combo.setCurrentIndex(index)
            else:
                combo.setEditText(chosen.get(key, ""))
            self._combos[key] = combo
            form.addRow(label, combo)

        if self._rest:
            kept = QLabel("Bleibt im Suchfeld: " + " ".join(self._rest))
            kept.setWordWrap(True)
            layout.addWidget(kept)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.Reset)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        reset = buttons.button(QDialogButtonBox.StandardButton.Reset)
        reset.setText("Zurücksetzen")
        reset.clicked.connect(self.reset)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
        layout.addWidget(buttons)
        self.setMinimumWidth(360)

    def _date_row(self, form: QFormLayout, label: str, value: date | None):
        on = QCheckBox()
        edit = QDateEdit()
        edit.setCalendarPopup(True)
        edit.setDisplayFormat("dd.MM.yyyy")
        shown = value or date.today()
        edit.setDate(QDate(shown.year, shown.month, shown.day))
        on.setChecked(value is not None)
        # picking a day switches the bound on
        edit.dateChanged.connect(lambda _d: on.setChecked(True))
        row = QHBoxLayout()
        row.addWidget(on)
        row.addWidget(edit, stretch=1)
        form.addRow(label, row)
        return on, edit

    def _use_preset(self, name: str) -> None:
        period = _presets(date.today()).get(name)
        if period:
            for edit, on, day in ((self._from, self._from_on, period[0]),
                                  (self._to, self._to_on, period[1])):
                edit.setDate(QDate(day.year, day.month, day.day))
                on.setChecked(True)

    def reset(self) -> None:
        self._preset.setCurrentIndex(0)
        self._from_on.setChecked(False)
        self._to_on.setChecked(False)
        for combo in self._combos.values():
            combo.setCurrentIndex(0)
            combo.setEditText("")

    def query(self) -> str:
        start = (self._from.date().toString("yyyy-MM-dd")
                 if self._from_on.isChecked() else "")
        end = (self._to.date().toString("yyyy-MM-dd")
               if self._to_on.isChecked() else "")
        chosen = {}
        if start or end:
            chosen["datum"] = start if start == end else f"{start}..{end}"
        chosen.update({key: combo.currentText().strip().lower()
                       for key, combo in self._combos.items()})
        return build_query(chosen, self._rest)
