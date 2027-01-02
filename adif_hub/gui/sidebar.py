"""Sidebar sections that can be dragged into the user's order by their title."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QGroupBox, QVBoxLayout, QWidget


class MovableBox(QGroupBox):
    """A titled section of a vertical layout, moved with the mouse."""

    moved = pyqtSignal()

    def __init__(self, key: str, title: str, panel: QWidget) -> None:
        super().__init__("⠿ " + title)
        self.key = key
        self._dragging = False
        self.setMouseTracking(True)
        inner = QVBoxLayout(self)
        inner.setContentsMargins(4, 4, 4, 4)
        inner.addWidget(panel)

    def _on_title(self, event) -> bool:
        return event.position().y() < self.contentsRect().top()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._on_title(event):
            self._dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self.drag_to(self.mapToParent(event.position().toPoint()).y())
        elif self._on_title(event):
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging:
            self._dragging = False
            self.unsetCursor()
            self.moved.emit()
        else:
            super().mouseReleaseEvent(event)

    def drag_to(self, y: int) -> None:
        """Take the place of a neighbour once *y* is past its middle."""
        layout = self.parentWidget().layout()
        index = layout.indexOf(self)
        for other_index in (index - 1, index + 1):
            item = layout.itemAt(other_index)
            other = item.widget() if item else None
            if not isinstance(other, MovableBox):
                continue
            middle = other.geometry().center().y()
            if (y < middle) if other_index < index else (y > middle):
                layout.removeWidget(self)
                layout.insertWidget(other_index, self)
                layout.activate()       # geometries for the next move
                return


def box_order(layout) -> list[str]:
    widgets = (layout.itemAt(i).widget() for i in range(layout.count()))
    return [w.key for w in widgets if isinstance(w, MovableBox)]
