"""Source status traffic-light widget for the PyQt6 GUI."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QBrush
from PyQt6.QtWidgets import (
    QWidget, QHBoxLayout, QLabel, QSizePolicy,
)

from ..core.hub import SourceStatus

# Colour map: status → (fill colour, border colour)
_COLOURS: dict[SourceStatus, tuple[str, str]] = {
    SourceStatus.INACTIVE:    ("#888888", "#555555"),
    SourceStatus.CONNECTING:  ("#FFA500", "#CC8800"),
    SourceStatus.ACTIVE:      ("#00CC44", "#008833"),
    SourceStatus.ERROR:       ("#DD2222", "#AA1111"),
}


class StatusLight(QWidget):
    """A single coloured circle indicating a source status."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._status = SourceStatus.INACTIVE
        self.setFixedSize(18, 18)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_status(self, status: SourceStatus) -> None:
        if self._status != status:
            self._status = status
            self.update()

    def paintEvent(self, _event) -> None:
        fill, border = _COLOURS.get(self._status, ("#888888", "#555555"))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QBrush(QColor(fill)))
        painter.setPen(QColor(border))
        painter.drawEllipse(2, 2, 14, 14)
        painter.end()


class SourceStatusRow(QWidget):
    """One row: [light] [label] [detail text]"""

    def __init__(self, source_id: str, label: str,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.source_id = source_id
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(8)

        self._light = StatusLight()
        layout.addWidget(self._light)

        self._name_label = QLabel(label)
        self._name_label.setMinimumWidth(140)
        layout.addWidget(self._name_label)

        self._detail_label = QLabel("")
        self._detail_label.setStyleSheet("color: gray; font-size: 10px;")
        layout.addWidget(self._detail_label, stretch=1)

    def update_status(self, status: SourceStatus, detail: str = "") -> None:
        self._light.set_status(status)
        self._detail_label.setText(detail)
        tooltip = f"{status.name}"
        if detail:
            tooltip += f": {detail}"
        self._light.setToolTip(tooltip)


class SourceStatusPanel(QWidget):
    """Panel containing one StatusRow per registered source."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from PyQt6.QtWidgets import QVBoxLayout
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(2)
        self._rows: dict[str, SourceStatusRow] = {}

    def add_source(self, source_id: str, label: str) -> None:
        row = SourceStatusRow(source_id, label)
        self._rows[source_id] = row
        self._layout.addWidget(row)

    def update_source(self, source_id: str, status: SourceStatus,
                      detail: str = "") -> None:
        if source_id in self._rows:
            self._rows[source_id].update_status(status, detail)
