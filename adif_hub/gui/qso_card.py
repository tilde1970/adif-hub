"""Compact card with the essentials of one QSO (double click in the table)."""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPolygonF
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QGridLayout,
                             QHBoxLayout, QLabel, QVBoxLayout, QWidget)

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


_WIDTH = 440
_BANNER = ("qlineargradient(x1:0,y1:0,x2:1,y2:1,"
           "stop:0 #1d4e7a,stop:1 #2a7ab8)")
_CONFIRMED, _ARROW = "#2e8b57", "#f0980c"
_DIRECTIONS = ("Nord", "Nordost", "Ost", "Südost",
               "Süd", "Südwest", "West", "Nordwest")


def _label(text: str, style: str = "", wrap: bool = True) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)   # log text is not markup
    label.setWordWrap(wrap)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setStyleSheet(style)
    return label


def _mix(a: QColor, b: QColor, share: float) -> str:
    """*a* with a *share* of *b* in it."""
    return QColor(*(round(x + (y - x) * share) for x, y in (
        (a.red(), b.red()), (a.green(), b.green()),
        (a.blue(), b.blue())))).name()


def _box(style: str) -> QFrame:
    box = QFrame()
    box.setObjectName("box")        # the style is not for the children
    box.setStyleSheet("QFrame#box { %s }" % style)
    return box


class Compass(QWidget):
    """Dial with an arrow towards the other station."""

    def __init__(self, bearing: int, ring: str, letters: str) -> None:
        super().__init__()
        self.bearing = bearing
        self._ring, self._letters = ring, letters
        self.setFixedSize(104, 104)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle = self.width() / 2
        centre = QPointF(middle, middle)
        painter.setPen(QColor(self._ring))
        for share in (0.96, 0.62):
            painter.drawEllipse(centre, middle * share, middle * share)

        def at(angle: float, radius: float) -> QPointF:
            return QPointF(middle + middle * radius * math.sin(angle),
                           middle - middle * radius * math.cos(angle))

        painter.setPen(QColor(self._letters))
        painter.setFont(QFont(self.font().family(), 8, QFont.Weight.Bold))
        for quarter, letter in enumerate("NOSW"):
            point = at(quarter * math.pi / 2, 0.79)
            painter.drawText(int(point.x()) - 10, int(point.y()) - 8, 20, 16,
                             Qt.AlignmentFlag.AlignCenter, letter)
        angle = math.radians(self.bearing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_ARROW))
        painter.drawPolygon(QPolygonF([
            at(angle, 0.62), at(angle + 2.6, 0.24), centre,
            at(angle - 2.6, 0.24)]))


class QsoCard(QDialog):
    """Read-only; closes with Esc."""

    def __init__(self, qso: QSO, stored_in: list[str],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"QSO mit {qso.call}")
        palette = self.palette()        # follows the chosen design
        window = palette.color(palette.ColorRole.Window)
        text = palette.color(palette.ColorRole.WindowText)
        self._muted = _mix(window, text, 0.55)
        self._tile = _mix(window, text, 0.06)
        self._line = _mix(window, text, 0.18)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._banner(qso))

        body = QVBoxLayout()
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(10)
        layout.addLayout(body)
        body.addLayout(self._tiles(qso))
        way = distance_and_bearing(qso.my_gridsquare, qso.gridsquare)
        if way:
            body.addWidget(self._way(*way))
        rows = [(name, value) for name, value in card_rows(qso) if name in (
            "Satellit", "Leistung", "Referenzen", "Kommentar", "Notizen")]
        if rows:
            body.addLayout(self._grid(rows))
        body.addLayout(self._marks(qso))
        own = dict(card_rows(qso)).get("Eigenes Call", "")
        foot = "\n".join(filter(None, (
            f"Eigene Station {own}" if own else "",
            f"Liegt bei {', '.join(stored_in)}" if stored_in else "")))
        if foot:
            body.addWidget(_label(foot, f"color:{self._muted}; font-size:11px;"))

        buttons = QDialogButtonBox()
        buttons.addButton("Schließen", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(self.reject)
        body.addWidget(buttons)
        # as high as the text needs at this width, no empty space
        self.setFixedSize(_WIDTH, layout.totalHeightForWidth(_WIDTH))

    def _banner(self, qso: QSO) -> QFrame:
        banner = _box(f"background:{_BANNER};")
        row = QHBoxLayout(banner)
        row.setContentsMargins(20, 16, 20, 16)
        names = QVBoxLayout()
        size = 34 if len(qso.call) <= 9 else 23     # stays on one line
        names.addWidget(_label(qso.call, f"color:white; font-size:{size}px;"
                                         " font-weight:bold;", wrap=False))
        who = "  ·  ".join(filter(None, (qso.name, qso.qth, qso.country)))
        if who:
            names.addWidget(_label(who, "color:#d6e8f7;"))
        row.addLayout(names, 1)
        mode = dict(card_rows(qso)).get("Mode", "")
        for value in (qso.band, mode):
            if value:
                badge = _label(value, "background:rgba(255,255,255,45);"
                               " color:white; border-radius:9px; padding:0 12px;"
                               " font-size:17px; font-weight:bold;", wrap=False)
                badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
                badge.setFixedHeight(48)
                badge.setMinimumWidth(58)
                row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
        return banner

    def _tiles(self, qso: QSO) -> QGridLayout:
        values = (
            ("DATUM", qso.qso_date.strftime("%d.%m.%Y") if qso.qso_date else ""),
            ("ZEIT (UTC)", qso.time_on.strftime("%H:%M") if qso.time_on else ""),
            ("FREQUENZ", f"{qso.freq:.4f} MHz" if qso.freq else ""),
            ("RST GESENDET", qso.rst_sent),
            ("RST ERHALTEN", qso.rst_rcvd),
            ("LOCATOR", qso.gridsquare))
        grid = QGridLayout()
        grid.setSpacing(8)
        for column in range(3):
            grid.setColumnStretch(column, 1)
        for i, (name, value) in enumerate((n, v) for n, v in values if v):
            tile = _box(f"background:{self._tile}; border-radius:7px;")
            box = QVBoxLayout(tile)
            box.setContentsMargins(10, 7, 10, 7)
            box.setSpacing(1)
            box.addWidget(_label(name, f"color:{self._muted}; font-size:10px;"
                                       " font-weight:bold;"))
            box.addWidget(_label(value, "font-size:16px;"))
            grid.addWidget(tile, i // 3, i % 3)
        return grid

    def _way(self, km: int, bearing: int) -> QFrame:
        frame = _box(f"background:{self._tile}; border-radius:7px;")
        row = QHBoxLayout(frame)
        row.setContentsMargins(14, 8, 14, 8)
        row.setSpacing(16)
        row.addWidget(Compass(bearing, self._line, self._muted))
        facts = QVBoxLayout()
        facts.setSpacing(0)
        facts.addStretch()
        facts.addWidget(_label("ENTFERNUNG", f"color:{self._muted};"
                                             " font-size:10px; font-weight:bold;"))
        facts.addWidget(_label(f"{km:,} km".replace(",", "."),
                               "font-size:28px; font-weight:bold;"))
        direction = _DIRECTIONS[(bearing + 22) % 360 // 45]
        facts.addWidget(_label(f"Richtung {bearing}°  ·  {direction}",
                               f"color:{self._muted};"))
        facts.addStretch()
        row.addLayout(facts, 1)
        return frame

    def _marks(self, qso: QSO) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(5)
        for name, ok in confirmations(qso):
            color = (f"background:{_CONFIRMED}; color:white;"
                     f" border:1px solid {_CONFIRMED};" if ok else
                     f"color:{self._muted}; border:1px solid {self._line};")
            mark = _label(f"✓ {name}" if ok else name, color +
                          " border-radius:9px; padding:2px 8px; font-size:11px;",
                          wrap=False)
            mark.setToolTip("bestätigt" if ok else "nicht bestätigt")
            row.addWidget(mark)
        row.addStretch()
        return row

    def _grid(self, rows: list[tuple[str, str]]) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setColumnStretch(1, 1)
        grid.setColumnMinimumWidth(0, 90)
        for row, (name, value) in enumerate(rows):
            grid.addWidget(_label(name, f"color:{self._muted};"), row, 0,
                           Qt.AlignmentFlag.AlignTop)
            grid.addWidget(_label(value), row, 1)
        return grid
