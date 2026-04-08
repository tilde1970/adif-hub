"""Source/output toggle button widget for the PyQt6 GUI."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from PyQt6.QtCore import Qt, QTimer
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


def _ago(ts: datetime) -> str:
    """Return a compact German relative time string."""
    delta = int((datetime.now(timezone.utc) - ts).total_seconds())
    if delta < 60:
        return "eben"
    if delta < 3600:
        return f"{delta // 60} Min."
    if delta < 86400:
        return f"{delta // 3600} Std."
    return f"{delta // 86400}d"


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

    Checked (default) = enabled.  Background colour reflects live status.
    Unchecked = manually disabled — dark grey.
    The optional *on_toggle* callable is called with ``True``/``False``
    when the button is clicked by the user.
    """

    def __init__(self, source_id: str, label: str, remote: bool = False,
                 on_toggle: Callable[[bool], None] | None = None,
                 initially_enabled: bool = True,
                 parent: QWidget | None = None) -> None:
        super().__init__(label, parent)
        self.source_id = source_id
        self._status = SourceStatus.INACTIVE
        self._on_toggle_cb = on_toggle
        self.setCheckable(True)
        self.setChecked(initially_enabled)
        self.setMinimumWidth(120)
        if remote:
            font = self.font()
            font.setItalic(True)
            self.setFont(font)
        self._apply_style()
        self.clicked.connect(self._on_clicked)

    def set_status(self, status: SourceStatus, detail: str = "") -> None:
        self._status = status
        self._apply_style()
        self.setToolTip(detail if detail else status.name)

    # ------------------------------------------------------------------

    def _on_clicked(self, checked: bool) -> None:
        self._apply_style()
        if self._on_toggle_cb is not None:
            self._on_toggle_cb(checked)

    def _apply_style(self) -> None:
        if self.isChecked():
            self.setStyleSheet(_enabled_style(self._status))
        else:
            self.setStyleSheet(_DISABLED_STYLE)


class _SourceRow(QWidget):
    """Button + compact 'last sync' timestamp in one horizontal row."""

    def __init__(self, source_id: str, label: str, remote: bool = False,
                 on_toggle: Callable[[bool], None] | None = None,
                 on_export: Callable[[], None] | None = None,
                 initially_enabled: bool = True,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._last_active: datetime | None = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.button = SourceButton(
            source_id, label, remote=remote,
            on_toggle=on_toggle,
            initially_enabled=initially_enabled,
        )
        layout.addWidget(self.button, stretch=1)

        if on_export is not None:
            export_btn = QPushButton("↓")
            export_btn.setFixedSize(22, 22)
            export_btn.setToolTip("Jetzt in Datei schreiben")
            export_btn.setStyleSheet(
                "QPushButton { background:#2a5a8a; color:white; border:1px solid #1a3a6a;"
                " border-radius:3px; font-weight:bold; }"
                "QPushButton:hover { background:#3a6a9a; }"
                "QPushButton:pressed { background:#1a4a7a; }"
            )
            export_btn.clicked.connect(on_export)
            layout.addWidget(export_btn)

        self._sync_label = QLabel()
        self._sync_label.setFixedWidth(44)
        self._sync_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        font = self._sync_label.font()
        font.setPointSize(max(font.pointSize() - 2, 7))
        self._sync_label.setFont(font)
        self._sync_label.setStyleSheet("color:#888;")
        self._sync_label.setToolTip("Zuletzt aktiv")
        layout.addWidget(self._sync_label)

    def set_status(self, status: SourceStatus, detail: str = "") -> None:
        self.button.set_status(status, detail)
        if status == SourceStatus.ACTIVE:
            self._last_active = datetime.now(timezone.utc)
            self._refresh_label()

    def refresh_timestamp(self) -> None:
        """Called periodically by the panel timer to update relative time."""
        self._refresh_label()

    def _refresh_label(self) -> None:
        if self._last_active is None:
            self._sync_label.setText("")
            return
        txt = _ago(self._last_active)
        self._sync_label.setText(txt)
        self._sync_label.setToolTip(
            f"Zuletzt aktiv: {self._last_active.astimezone().strftime('%H:%M:%S')}"
        )


class SourceStatusPanel(QWidget):
    """Panel with one toggle button per registered source/output."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(3)
        self._rows: dict[str, _SourceRow] = {}
        self._has_local = False
        self._has_remote = False

        # Refresh relative timestamps every 60 s
        self._timer = QTimer(self)
        self._timer.setInterval(60_000)
        self._timer.timeout.connect(self._refresh_all_timestamps)
        self._timer.start()

    def add_source(self, source_id: str, label: str, remote: bool = False,
                   on_toggle: Callable[[bool], None] | None = None,
                   on_export: Callable[[], None] | None = None,
                   initially_enabled: bool = True) -> None:
        if remote and not self._has_remote:
            self._has_remote = True
            self._layout.addWidget(_SectionHeader("Online"))
        elif not remote and not self._has_local:
            self._has_local = True
            self._layout.addWidget(_SectionHeader("Lokal"))

        row = _SourceRow(source_id, label, remote=remote, on_toggle=on_toggle,
                         on_export=on_export, initially_enabled=initially_enabled)
        self._rows[source_id] = row
        self._layout.addWidget(row)

    def update_source(self, source_id: str, status: SourceStatus,
                      detail: str = "") -> None:
        if source_id in self._rows:
            self._rows[source_id].set_status(status, detail)

    def _refresh_all_timestamps(self) -> None:
        for row in self._rows.values():
            row.refresh_timestamp()
