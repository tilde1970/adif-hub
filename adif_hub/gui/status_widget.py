"""Source/output toggle button widget for the PyQt6 GUI."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel, QFrame, QPushButton,
)

from ..core.hub import SourceStatus

# Background colours per status (enabled button)
_STATUS_BG: dict[SourceStatus, str] = {
    SourceStatus.INACTIVE:   "#5a5a5a",
    SourceStatus.CONNECTING: "#b87800",
    SourceStatus.ACTIVE:     "#1a7a3a",
    SourceStatus.ERROR:      "#9a1a1a",
}

_DISABLED_STYLE = (
    "QPushButton {"
    "  background:#444; color:#888;"
    "  border:1px solid #333; border-radius:4px;"
    "  padding:4px 10px; text-align:left;"
    "}"
)


def _enabled_style(status: SourceStatus) -> str:
    bg = _STATUS_BG.get(status, "#5a5a5a")
    return (
        f"QPushButton {{"
        f"  background:{bg}; color:white;"
        f"  border:1px solid rgba(0,0,0,0.4); border-radius:4px;"
        f"  padding:4px 10px; text-align:left;"
        f"}}"
        f"QPushButton:hover {{ background:{bg}dd; }}"
    )


class _SectionHeader(QWidget):
    """Thin separator with a bold category label."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 6, 4, 2)
        layout.setSpacing(6)

        lbl = QLabel(title)
        font = lbl.font()
        font.setPointSize(font.pointSize() - 1)
        font.setBold(True)
        lbl.setFont(font)
        lbl.setStyleSheet("color:#666;")
        layout.addWidget(lbl)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color:#ccc;")
        layout.addWidget(line, stretch=1)


class SourceButton(QPushButton):
    """Checkable button for one source or output.

    Checked (default) = enabled — background colour reflects live status.
    Unchecked = manually disabled — dark grey.
    """

    #: Emitted when the user toggles the button.
    toggled_enabled = pyqtSignal(str, bool)  # (source_id, enabled)

    def __init__(self, source_id: str, label: str, remote: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(label, parent)
        self.source_id = source_id
        self._status = SourceStatus.INACTIVE
        self._detail = ""
        self.setCheckable(True)
        self.setChecked(True)
        self.setMinimumWidth(160)
        if remote:
            font = self.font()
            font.setItalic(True)
            self.setFont(font)
        self._apply_style()
        self.toggled.connect(self._on_toggled)

    def set_status(self, status: SourceStatus, detail: str = "") -> None:
        self._status = status
        self._detail = detail
        self._apply_style()
        self.setToolTip(detail if detail else status.name)

    # ------------------------------------------------------------------

    def _on_toggled(self, checked: bool) -> None:
        self._apply_style()
        self.toggled_enabled.emit(self.source_id, checked)

    def _apply_style(self) -> None:
        if self.isChecked():
            self.setStyleSheet(_enabled_style(self._status))
        else:
            self.setStyleSheet(_DISABLED_STYLE)


class SourceStatusPanel(QWidget):
    """Panel with one toggle button per registered source/output.

    Local entries get a 'Lokal' section header; remote ones get 'Online'.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(3)
        self._buttons: dict[str, SourceButton] = {}
        self._has_local = False
        self._has_remote = False

    def add_source(self, source_id: str, label: str, remote: bool = False,
                   on_toggle: Callable[[bool], None] | None = None) -> None:
        """Add a source/output button.

        *on_toggle* is called with ``True`` when the button is checked
        (enabled) and ``False`` when unchecked (disabled).
        """
        if remote and not self._has_remote:
            self._has_remote = True
            self._layout.addWidget(_SectionHeader("Online"))
        elif not remote and not self._has_local:
            self._has_local = True
            self._layout.addWidget(_SectionHeader("Lokal"))

        btn = SourceButton(source_id, label, remote=remote)
        if on_toggle is not None:
            btn.toggled_enabled.connect(
                lambda sid, enabled, cb=on_toggle: cb(enabled))
        self._buttons[source_id] = btn
        self._layout.addWidget(btn)

    def update_source(self, source_id: str, status: SourceStatus,
                      detail: str = "") -> None:
        if source_id in self._buttons:
            self._buttons[source_id].set_status(status, detail)
