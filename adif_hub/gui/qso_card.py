"""Compact card with the essentials of one QSO (double click in the table)."""

from __future__ import annotations

import math

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QGridLayout,
                             QLabel, QVBoxLayout, QWidget)

from ..core.qso import QSO


def _position(locator: str) -> tuple[float, float] | None:
    """Centre of a Maidenhead locator (4 or 6 characters) as (lat, lon)."""
    loc = locator.strip().upper()[:6]
    if len(loc) < 4 or not (loc[:2].isalpha() and loc[2:4].isdigit()
                            and "A" <= loc[0] <= "R" and "A" <= loc[1] <= "R"):
        return None
    lon = (ord(loc[0]) - ord("A")) * 20 - 180 + int(loc[2]) * 2
    lat = (ord(loc[1]) - ord("A")) * 10 - 90 + int(loc[3])
    if len(loc) == 6 and "A" <= loc[4] <= "X" and "A" <= loc[5] <= "X":
        return (lat + (ord(loc[5]) - ord("A") + 0.5) / 24,
                lon + (ord(loc[4]) - ord("A") + 0.5) / 12)
    return lat + 0.5, lon + 1.0


def distance_and_bearing(own: str, other: str) -> tuple[int, int] | None:
    """Great circle (km, degrees) from locator *own* to *other*."""
    a, b = _position(own), _position(other)
    if a is None or b is None:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    d_lon = lon2 - lon1
    half = (math.sin((lat2 - lat1) / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin(d_lon / 2) ** 2)
    km = 2 * 6371 * math.asin(math.sqrt(half))
    bearing = math.degrees(math.atan2(
        math.sin(d_lon) * math.cos(lat2),
        math.cos(lat1) * math.sin(lat2)
        - math.sin(lat1) * math.cos(lat2) * math.cos(d_lon)))
    return round(km), round(bearing) % 360


def card_rows(qso: QSO) -> list[tuple[str, str]]:
    """(label, value) of everything worth showing; empty ones are left out."""
    when = qso.qso_date.strftime("%d.%m.%Y") if qso.qso_date else ""
    if qso.time_on:
        when += qso.time_on.strftime("  %H:%M UTC")
    band = "  ·  ".join(filter(None, (
        qso.band, f"{qso.freq:.4f} MHz" if qso.freq else "")))
    mode = qso.mode
    if qso.submode and qso.submode != qso.mode:
        mode += f" ({qso.submode})"
    way = distance_and_bearing(qso.my_gridsquare, qso.gridsquare)
    references = "  ·  ".join(
        f"{label} {value}" for label, value in (
            ("DXCC", qso.dxcc), ("CQ", qso.cqz), ("ITU", qso.ituz),
            ("IOTA", qso.iota), ("SOTA", qso.sota_ref),
            ("POTA", qso.pota_ref), ("WWFF", qso.wwff_ref)) if value)
    rows = [
        ("Zeit", when),
        ("Band", band),
        ("Mode", mode),
        ("Rapport", "  ·  ".join(filter(None, (
            f"gesendet {qso.rst_sent}" if qso.rst_sent else "",
            f"erhalten {qso.rst_rcvd}" if qso.rst_rcvd else "")))),
        ("Locator", qso.gridsquare),
        ("Entfernung", f"{way[0]} km  ·  {way[1]}°" if way else ""),
        ("Satellit", qso.sat_name),
        ("Leistung", f"{qso.tx_pwr.removesuffix('.0')} W" if qso.tx_pwr else ""),
        ("Eigenes Call", "  ·  ".join(filter(None, (
            qso.station_callsign, qso.my_gridsquare)))),
        ("Referenzen", references),
        ("Kommentar", qso.comment),
        ("Notizen", qso.notes),
    ]
    return [(label, value) for label, value in rows if value]


def confirmations(qso: QSO) -> list[tuple[str, bool]]:
    return [(name, value.upper() in ("Y", "V")) for name, value in (
        ("LoTW", qso.lotw_qsl_rcvd), ("eQSL", qso.eqsl_qsl_rcvd),
        ("QRZ.com", qso.qrz_qsl_rcvd), ("DCL", qso.dcl_qsl_rcvd),
        ("Karte", qso.qsl_rcvd))]


def _label(text: str, style: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)   # log text is not markup
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setStyleSheet(style)
    return label


class QsoCard(QDialog):
    """Read-only; closes with Esc."""

    def __init__(self, qso: QSO, stored_in: list[str],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"QSO mit {qso.call}")
        layout = QVBoxLayout(self)
        layout.addWidget(_label(qso.call, "font-size:24px; font-weight:bold;"))
        who = "  ·  ".join(filter(None, (qso.name, qso.qth, qso.country)))
        if who:
            layout.addWidget(_label(who, "color:#888;"))
        layout.addWidget(self._line())

        layout.addLayout(self._grid(card_rows(qso)))
        layout.addWidget(self._line())

        marks = "   ".join(f"{'✓' if ok else '–'} {name}"
                           for name, ok in confirmations(qso))
        layout.addLayout(self._grid([("Bestätigt", marks),
                                     ("Liegt bei", ", ".join(stored_in))]))
        buttons = QDialogButtonBox()
        buttons.addButton("Schließen", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        # as high as the text needs at this width, no empty space
        self.setFixedSize(440, layout.totalHeightForWidth(440))

    @staticmethod
    def _grid(rows: list[tuple[str, str]]) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setColumnStretch(1, 1)
        grid.setColumnMinimumWidth(0, 90)
        for row, (name, value) in enumerate((n, v) for n, v in rows if v):
            grid.addWidget(_label(name, "color:#888;"), row, 0,
                           Qt.AlignmentFlag.AlignTop)
            grid.addWidget(_label(value), row, 1)
        return grid

    @staticmethod
    def _line() -> QFrame:
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color:palette(mid);")
        return line
