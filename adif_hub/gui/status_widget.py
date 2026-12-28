"""Source/output toggle button widget for the PyQt6 GUI."""

from __future__ import annotations

import re

from datetime import datetime, timedelta, timezone
from typing import Callable

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QLabel, QFrame, QPushButton,
)

from ..core.hub import SourceStatus

# Status indicator dot colours
_STATUS_DOT: dict[SourceStatus, str] = {
    SourceStatus.INACTIVE:   "#888888",
    SourceStatus.CONNECTING: "#cc9900",
    SourceStatus.ACTIVE:     "#22aa44",
    SourceStatus.ERROR:      "#cc3333",
    SourceStatus.THROTTLED:  "#3a7abf",
}

_DISABLED_DOT_COLOR = "#444444"

# Extracts the minute count from detail strings like "Nächster Abruf in 12 Min."
_THROTTLE_MINS_RE = re.compile(r"(\d+)\s*Min")


def _dot_style(color: str) -> str:
    return f"QLabel {{ background:{color}; border-radius:5px; min-width:10px; max-width:10px; min-height:10px; max-height:10px; }}"


def _ago(ts: datetime) -> str:
    """Return a compact relative time string."""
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
    """Flat checkable button showing source/output name.

    Checked (default) = enabled — bright text.
    Unchecked = manually disabled — dim text.
    Status is shown via the sibling dot indicator in _SourceRow.
    The optional *on_toggle* callable is called with ``True``/``False``
    when the button is clicked by the user.
    """

    def __init__(self, source_id: str, label: str, remote: bool = False,
                 on_toggle: Callable[[bool], None] | None = None,
                 initially_enabled: bool = True,
                 parent: QWidget | None = None) -> None:
        super().__init__(label, parent)
        self._name = label
        self.source_id = source_id
        self._status = SourceStatus.INACTIVE
        self._on_toggle_cb = on_toggle
        self.setCheckable(True)
        self.setChecked(initially_enabled)
        self.setMinimumWidth(100)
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
        # A visible box, so that the name is recognised as a switch.
        self.setText(("☑ " if self.isChecked() else "☐ ") + self._name)
        if self.isChecked():
            self.setStyleSheet(
                "QPushButton {"
                "  background:transparent; color:#e0e0e0;"
                "  border:none; padding:2px 2px; text-align:left;"
                "}"
                "QPushButton:hover { color:#ffffff; }"
            )
        else:
            self.setStyleSheet(
                "QPushButton {"
                "  background:transparent; color:#666666;"
                "  border:none; padding:2px 2px; text-align:left;"
                "}"
                "QPushButton:hover { color:#888888; }"
            )


class _SourceRow(QWidget):
    """Dot indicator + button + optional export button + timestamp in one row."""

    def __init__(self, source_id: str, label: str, remote: bool = False,
                 on_toggle: Callable[[bool], None] | None = None,
                 on_export: Callable[[], None] | None = None,
                 export_icon: str = "↓",
                 export_tooltip: str = "Jetzt in Datei schreiben",
                 initially_enabled: bool = True,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._last_active: datetime | None = None
        self._throttle_until: datetime | None = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        # Status dot
        self._dot = QLabel()
        self._dot.setFixedSize(10, 10)
        self._dot.setStyleSheet(_dot_style(
            _STATUS_DOT.get(SourceStatus.INACTIVE, "#888888")
            if initially_enabled else _DISABLED_DOT_COLOR
        ))
        layout.addWidget(self._dot)

        self.button = SourceButton(
            source_id, label, remote=remote,
            on_toggle=self._on_toggle_wrapper(on_toggle),
            initially_enabled=initially_enabled,
        )
        layout.addWidget(self.button, stretch=1)

        if on_export is not None:
            export_btn = QPushButton(export_icon)
            export_btn.setFixedSize(22, 22)
            export_btn.setToolTip(export_tooltip)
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

    def _on_toggle_wrapper(self, cb: Callable[[bool], None] | None
                           ) -> Callable[[bool], None] | None:
        """Wrap the toggle callback to also update the dot when toggled."""
        if cb is None:
            def _update_only(checked: bool) -> None:
                self._update_dot_for_enabled(checked)
            return _update_only

        def _wrapped(checked: bool) -> None:
            self._update_dot_for_enabled(checked)
            cb(checked)
        return _wrapped

    def _update_dot_for_enabled(self, enabled: bool) -> None:
        if not enabled:
            self._dot.setStyleSheet(_dot_style(_DISABLED_DOT_COLOR))
            self._last_active = self._throttle_until = None
            self._refresh_label()

    def set_status(self, status: SourceStatus, detail: str = "") -> None:
        self.button.set_status(status, detail)
        if self.button.isChecked():
            color = _STATUS_DOT.get(status, "#888888")
        else:
            color = _DISABLED_DOT_COLOR
        self._dot.setStyleSheet(_dot_style(color))
        if status == SourceStatus.ACTIVE and self.button.isChecked():
            self._last_active = datetime.now(timezone.utc)
        if status == SourceStatus.THROTTLED:
            m = _THROTTLE_MINS_RE.search(detail)
            self._throttle_until = (
                datetime.now(timezone.utc) + timedelta(minutes=int(m.group(1)))
                if m else None
            )
        else:
            self._throttle_until = None
        self._refresh_label()

    def refresh_timestamp(self) -> None:
        """Called periodically by the panel timer to update relative time/countdown."""
        self._refresh_label()

    def _refresh_label(self) -> None:
        if self._throttle_until is not None:
            remaining = int((self._throttle_until - datetime.now(timezone.utc))
                            .total_seconds() / 60)
            if remaining > 0:
                self._sync_label.setText(f"⏳{remaining}m")
                self._sync_label.setToolTip(
                    f"Gedrosselt — nächster Abruf in {remaining} Min."
                )
                return
            self._throttle_until = None
        if self._last_active is None:
            self._sync_label.setText("")
            return
        txt = _ago(self._last_active)
        self._sync_label.setText(txt)
        self._sync_label.setToolTip(
            f"Zuletzt aktiv: {self._last_active.astimezone().strftime('%H:%M:%S')}"
        )


class SourceStatusPanel(QWidget):
    """Panel with one row per registered source/output."""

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
                   export_icon: str = "↓",
                   export_tooltip: str = "Jetzt in Datei schreiben",
                   initially_enabled: bool = True) -> None:
        if remote and not self._has_remote:
            self._has_remote = True
            self._layout.addWidget(_SectionHeader("Online"))
        elif not remote and not self._has_local:
            self._has_local = True
            self._layout.addWidget(_SectionHeader("Lokal"))

        row = _SourceRow(source_id, label, remote=remote, on_toggle=on_toggle,
                         on_export=on_export, export_icon=export_icon,
                         export_tooltip=export_tooltip,
                         initially_enabled=initially_enabled)
        self._rows[source_id] = row
        self._layout.addWidget(row)

    def update_source(self, source_id: str, status: SourceStatus,
                      detail: str = "") -> None:
        if source_id in self._rows:
            self._rows[source_id].set_status(status, detail)

    def _refresh_all_timestamps(self) -> None:
        for row in self._rows.values():
            row.refresh_timestamp()
