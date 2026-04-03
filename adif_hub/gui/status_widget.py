"""Source status traffic-light widget for the PyQt6 GUI."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPainter, QBrush, QFont
from PyQt6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel, QSizePolicy, QFrame,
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
    """Coloured shape indicating a source status.

    Local sources use a circle; remote/online sources use a diamond.
    """

    def __init__(self, remote: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._status = SourceStatus.INACTIVE
        self._remote = remote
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
        if self._remote:
            # Diamond (rotated square) for online/remote sources
            from PyQt6.QtGui import QPolygonF
            from PyQt6.QtCore import QPointF
            cx, cy, r = 9, 9, 7
            diamond = QPolygonF([
                QPointF(cx,      cy - r),
                QPointF(cx + r,  cy),
                QPointF(cx,      cy + r),
                QPointF(cx - r,  cy),
            ])
            painter.drawPolygon(diamond)
        else:
            # Circle for local sources
            painter.drawEllipse(2, 2, 14, 14)
        painter.end()


class _SectionHeader(QWidget):
    """Thin separator with a category label."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 6, 4, 2)
        layout.setSpacing(6)

        label = QLabel(title)
        font = label.font()
        font.setPointSize(font.pointSize() - 1)
        font.setBold(True)
        label.setFont(font)
        label.setStyleSheet("color: #666666;")
        layout.addWidget(label)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color: #cccccc;")
        layout.addWidget(line, stretch=1)


class SourceStatusRow(QWidget):
    """One row: [shape-light] [label] [detail text]"""

    def __init__(self, source_id: str, label: str, remote: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.source_id = source_id
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(8)

        self._light = StatusLight(remote=remote)
        layout.addWidget(self._light)

        self._name_label = QLabel(label)
        self._name_label.setMinimumWidth(140)
        if remote:
            font = self._name_label.font()
            font.setItalic(True)
            self._name_label.setFont(font)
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
    """Panel with one StatusRow per registered source, grouped into
    'Lokal' (circle) and 'Online' (diamond) sections."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(2)
        self._rows: dict[str, SourceStatusRow] = {}
        self._has_local = False
        self._has_remote = False

    def add_source(self, source_id: str, label: str,
                   remote: bool = False) -> None:
        # Insert section header on first source of each type
        if remote and not self._has_remote:
            self._has_remote = True
            self._layout.addWidget(_SectionHeader("Online"))
        elif not remote and not self._has_local:
            self._has_local = True
            self._layout.addWidget(_SectionHeader("Lokal"))

        row = SourceStatusRow(source_id, label, remote=remote)
        self._rows[source_id] = row
        self._layout.addWidget(row)

    def update_source(self, source_id: str, status: SourceStatus,
                      detail: str = "") -> None:
        if source_id in self._rows:
            self._rows[source_id].update_status(status, detail)
