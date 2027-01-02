"""What a Cabrillo log needs beyond the QSOs: header and exchange."""

from __future__ import annotations

from collections import Counter

from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox,
    QLabel, QLineEdit, QPlainTextEdit, QVBoxLayout,
)

from .. import __version__
from ..core import cabrillo
from ..core.qso import QSO

# Cabrillo tag → label; kept for the next contest
_PERSONAL = (("NAME", "Name"), ("EMAIL", "E-Mail"), ("CLUB", "Club / OV"),
             ("LOCATION", "Location"), ("GRID-LOCATOR", "Locator"),
             ("OPERATORS", "Operators"))
_CATEGORIES = (
    ("CATEGORY-OPERATOR", "Operator", ("SINGLE-OP", "MULTI-OP", "CHECKLOG")),
    ("CATEGORY-POWER", "Leistung", ("HIGH", "LOW", "QRP")),
    ("CATEGORY-ASSISTED", "Assisted", ("NON-ASSISTED", "ASSISTED")),
    ("CATEGORY-STATION", "Station",
     ("FIXED", "PORTABLE", "MOBILE", "EXPEDITION", "SCHOOL")),
    ("CATEGORY-TRANSMITTER", "Sender", ("ONE", "TWO", "LIMITED", "UNLIMITED")),
)


def _combo(values, current: str = "", editable: bool = False) -> QComboBox:
    box = QComboBox()
    box.setEditable(editable)
    box.addItems(values)
    if current:
        box.setCurrentText(current)
    return box


class CabrilloDialog(QDialog):
    """*saved* is what settings() returned last time."""

    def __init__(self, qsos: list[QSO], saved: dict, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Cabrillo-Log aus {len(qsos)} QSO(s)")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)

        calls = Counter(q.station_callsign.upper() for q in qsos
                        if q.station_callsign)
        grids = Counter(q.my_gridsquare.upper() for q in qsos if q.my_gridsquare)
        band, mode = cabrillo.categories(qsos)

        contest = QGroupBox("Contest")
        form = QFormLayout(contest)
        names = Counter(q.contest_id.upper() for q in qsos
                        if q.contest_id.upper() in cabrillo.PRESETS)
        self.contest = _combo(cabrillo.PRESETS, editable=True)
        form.addRow("Contest:", self.contest)
        self.callsign = QLineEdit(calls.most_common(1)[0][0] if calls else "")
        form.addRow("Rufzeichen:", self.callsign)
        if len(calls) > 1:
            warning = QLabel("Achtung: Die QSOs haben verschiedene eigene "
                             "Rufzeichen: " + ", ".join(sorted(calls)))
            warning.setWordWrap(True)
            form.addRow(warning)
        self.sent = QLineEdit()
        self.sent.setPlaceholderText("leer: wie im Log (STX)")
        self.sent.setToolTip('Fester Text, z. B. die Zone. "#" ist die laufende '
                             'Nummer, "{grid}" der eigene Locator.')
        form.addRow("Gesendet:", self.sent)
        self.received = QComboBox()
        for key, label in cabrillo.RECEIVED.items():
            self.received.addItem(label, key)
        form.addRow("Empfangen:", self.received)
        self.rst = QCheckBox("mit Rapporten (RST)")
        form.addRow("", self.rst)
        layout.addWidget(contest)

        entry = QGroupBox("Teilnahme")
        form = QFormLayout(entry)
        self.categories = {
            "CATEGORY-BAND": _combo(
                ("ALL", "160M", "80M", "40M", "20M", "15M", "10M", "6M", "4M",
                 "2M", "432"), band, editable=True),
            "CATEGORY-MODE": _combo(
                ("CW", "SSB", "DIGI", "RTTY", "FM", "MIXED"), mode),
        }
        form.addRow("Band:", self.categories["CATEGORY-BAND"])
        form.addRow("Betriebsart:", self.categories["CATEGORY-MODE"])
        for tag, label, values in _CATEGORIES:
            self.categories[tag] = _combo(values, saved.get(tag, ""))
            form.addRow(label + ":", self.categories[tag])
        layout.addWidget(entry)

        person = QGroupBox("Angaben zur Person")
        form = QFormLayout(person)
        defaults = {"LOCATION": "DX",
                    "GRID-LOCATOR": grids.most_common(1)[0][0] if grids else ""}
        self.personal = {}
        for tag, label in _PERSONAL:
            # the locator is that of these QSOs, not of the last contest
            value = (defaults[tag] if tag == "GRID-LOCATOR"
                     else saved.get(tag, defaults.get(tag, "")))
            self.personal[tag] = QLineEdit(value)
            form.addRow(label + ":", self.personal[tag])
        self.address = QPlainTextEdit(saved.get("ADDRESS", ""))
        self.address.setFixedHeight(64)
        form.addRow("Anschrift:", self.address)
        self.soapbox = QPlainTextEdit()
        self.soapbox.setFixedHeight(48)
        form.addRow("Kommentar:", self.soapbox)
        layout.addWidget(person)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Speichern…")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.contest.currentTextChanged.connect(self._use_preset)
        first = (names.most_common(1)[0][0] if names
                 else saved.get("CONTEST", next(iter(cabrillo.PRESETS))))
        self.contest.setCurrentText(first)
        self._use_preset(first)
        if saved.get("CONTEST") == first:       # what was typed last time
            self.sent.setText(saved.get("sent", self.sent.text()))
            self._select_received(saved.get("received", ""))
            self.rst.setChecked(saved.get("rst", self.rst.isChecked()))

    def _select_received(self, key: str) -> None:
        index = self.received.findData(key)
        if index >= 0:
            self.received.setCurrentIndex(index)

    def _use_preset(self, name: str) -> None:
        preset = cabrillo.PRESETS.get(name.strip().upper(), cabrillo.Preset())
        self.sent.setText(preset.sent)
        self._select_received(preset.received)
        self.rst.setChecked(preset.rst)

    def header(self) -> list[tuple[str, str]]:
        fields = [("CONTEST", self.contest.currentText().strip().upper()),
                  ("CALLSIGN", self.callsign.text().strip().upper())]
        fields += [(tag, box.currentText().strip())
                   for tag, box in self.categories.items()]
        fields += [(tag, edit.text().strip())
                   for tag, edit in self.personal.items()]
        fields += [("ADDRESS", self.address.toPlainText()),
                   ("SOAPBOX", self.soapbox.toPlainText()),
                   ("CREATED-BY", f"ADIF Hub {__version__}")]
        return [(tag, value) for tag, value in fields if value]

    def options(self) -> dict:
        """The arguments of cabrillo.build()."""
        return {"callsign": self.callsign.text().strip().upper(),
                "sent": self.sent.text().strip(),
                "received": self.received.currentData(),
                "rst": self.rst.isChecked()}

    def settings(self) -> dict:
        """What to offer again next time."""
        keep = {tag: value for tag, value in self.header()
                if tag not in ("CALLSIGN", "SOAPBOX", "CREATED-BY")}
        return keep | {k: v for k, v in self.options().items() if k != "callsign"}
