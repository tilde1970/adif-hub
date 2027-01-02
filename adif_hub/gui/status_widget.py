"""Source/output toggle button widget for the PyQt6 GUI."""

from __future__ import annotations

import re

from datetime import datetime, timedelta, timezone
from typing import Callable

from PyQt6.QtCore import Qt, QRectF, QTimer
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (
    QAbstractButton, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton,
    QGridLayout,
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

_STATUS_TEXT: dict[SourceStatus, str] = {
    SourceStatus.INACTIVE:   "Aus",
    SourceStatus.CONNECTING: "Arbeitet…",
    SourceStatus.ACTIVE:     "Aktiv",
    SourceStatus.ERROR:      "Fehler",
    SourceStatus.THROTTLED:  "Wartet bis zum nächsten Abruf",
}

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
        self.setToolTip(detail or _STATUS_TEXT[status])

    # ------------------------------------------------------------------

    def _on_clicked(self, checked: bool) -> None:
        self._apply_style()
        if self._on_toggle_cb is not None:
            self._on_toggle_cb(checked)

    def restyle(self) -> None:
        """Resolve the palette colours again after a design change."""
        self.setStyleSheet("")
        self._apply_style()

    def _apply_style(self) -> None:
        self.setText(self._name)
        self.setMinimumHeight(24)
        if self.isChecked():
            self.setStyleSheet(
                "QPushButton {"
                "  background:transparent; color:palette(window-text);"
                "  border:none; padding:2px 2px; text-align:left;"
                "}"
                "QPushButton:hover { text-decoration:underline; }"
            )
        else:
            self.setStyleSheet(
                "QPushButton {"
                "  background:transparent; color:#888888;"
                "  border:none; padding:2px 2px; text-align:left;"
                "}"
                "QPushButton:hover { text-decoration:underline; }"
            )


class _Switch(QAbstractButton):
    """Sliding switch showing and clicking *button*."""

    def __init__(self, button: QPushButton) -> None:
        super().__init__()
        self._button = button
        self.setFixedSize(38, 22)
        self.clicked.connect(lambda _=False: button.click())
        button.toggled.connect(lambda _: self.update())

    def paintEvent(self, _event) -> None:
        on = self._button.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#2a7ab8" if on else "#a8b0ba"))
        painter.drawRoundedRect(QRectF(2, 2, 34, 18), 9, 9)
        painter.setBrush(QColor("white"))
        painter.drawEllipse(QRectF(20 if on else 4, 4, 14, 14))
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QColor("#2a7ab8"))
            painter.drawRoundedRect(QRectF(0.5, 0.5, 37, 21), 10, 10)


_DONE_RE = re.compile(r"[1-9]\d* (hochgeladen|gesendet|QSO)")


class _StatusView:
    """Dot and time display shared by the panel rows and the service cells.

    Users set ``_dot``, ``button``, ``_sync_label``, ``_last_active`` and
    ``_throttle_until``.
    """

    def _on_toggle_wrapper(self, cb: Callable[[bool], None] | None
                           ) -> Callable[[bool], None]:
        """Wrap the toggle callback to also update the dot when toggled."""
        def _wrapped(checked: bool) -> None:
            self._update_dot_for_enabled(checked)
            if cb is not None:
                cb(checked)
        return _wrapped

    def _update_dot_for_enabled(self, enabled: bool) -> None:
        if not enabled:
            self._dot.setStyleSheet(_dot_style(_DISABLED_DOT_COLOR))
            self._last_active = self._throttle_until = None
            self._refresh_label()

    def set_checked(self, enabled: bool) -> None:
        """Move the switch without calling its callback."""
        self.button.setChecked(enabled)
        self.button._apply_style()
        self._update_dot_for_enabled(enabled)

    def set_status(self, status: SourceStatus, detail: str = "") -> None:
        self.button.set_status(status, detail)
        if self.button.isChecked():
            color = _STATUS_DOT.get(status, "#888888")
        else:
            color = _DISABLED_DOT_COLOR
        self._dot.setStyleSheet(_dot_style(color))
        self._dot.setToolTip(detail)
        if (status == SourceStatus.ACTIVE and self.button.isChecked()
                and not self._stamp_on_receive
                and (not self._stamp_on_count or _DONE_RE.search(detail))):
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

    #: local sources: "active" only means listening, not that a QSO came
    _stamp_on_receive = False
    #: outputs: "active" means ready, only a count says that something went out
    _stamp_on_count = False

    def mark_received(self) -> None:
        self._last_active = datetime.now(timezone.utc)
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

class _SourceRow(_StatusView, QWidget):
    """Dot indicator + button + optional export button + timestamp in one row."""

    def __init__(self, source_id: str, label: str, remote: bool = False,
                 on_toggle: Callable[[bool], None] | None = None,
                 on_export: Callable[[], None] | None = None,
                 export_icon: str = "▶",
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

        self.switch = _Switch(self.button)
        layout.addWidget(self.switch)


class SourceStatusPanel(QWidget):
    """Panel with one row per registered source/output."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(3)
        self._rows: dict[str, _SourceRow] = {}

        # Refresh relative timestamps every 60 s
        self._timer = QTimer(self)
        self._timer.setInterval(60_000)
        self._timer.timeout.connect(self._refresh_all_timestamps)
        self._timer.start()

    def add_source(self, source_id: str, label: str, remote: bool = False,
                   on_toggle: Callable[[bool], None] | None = None,
                   on_export: Callable[[], None] | None = None,
                   export_icon: str = "▶",
                   export_tooltip: str = "Jetzt in Datei schreiben",
                   initially_enabled: bool = True,
                   stamp_on_receive: bool = False,
                   counts_only: bool = False) -> None:
        row = _SourceRow(source_id, label, remote=remote, on_toggle=on_toggle,
                         on_export=on_export, export_icon=export_icon,
                         export_tooltip=export_tooltip,
                         initially_enabled=initially_enabled)
        row._stamp_on_receive = stamp_on_receive
        row._stamp_on_count = counts_only
        self._rows[source_id] = row
        self._layout.addWidget(row)

    def mark_received(self, source_id: str) -> None:
        if source_id in self._rows:
            self._rows[source_id].mark_received()

    def update_source(self, source_id: str, status: SourceStatus,
                      detail: str = "") -> None:
        if source_id in self._rows:
            self._rows[source_id].set_status(status, detail)

    def set_checked(self, source_id: str, enabled: bool) -> None:
        if source_id in self._rows:
            self._rows[source_id].set_checked(enabled)

    def _refresh_all_timestamps(self) -> None:
        for row in self._rows.values():
            row.refresh_timestamp()


# Online services in display order: name, can be fetched, can be uploaded to
_SERVICES: tuple[tuple[str, bool, bool], ...] = (
    ("QRZ.com", True, True),
    ("Wavelog", True, True),
    ("LoTW", True, True),
    ("eQSL", True, True),
    ("HamQTH", False, True),
    ("HRDLog", False, True),
)
SOURCE_SERVICES = {"qrz_logbook": "QRZ.com", "wavelog": "Wavelog",
                   "lotw": "LoTW", "eqsl": "eQSL"}
OUTPUT_SERVICES = {"qrz_upload": "QRZ.com", "wavelog": "Wavelog",
                   "lotw_upload": "LoTW", "hamqth_upload": "HamQTH",
                   "hrdlog_upload": "HRDLog", "eqsl_upload": "eQSL"}


class DirectionButton(SourceButton):
    """Small arrow switch: filled = on, outlined = off."""

    def _apply_style(self) -> None:
        self.setText(self._name)
        colors = ("#2a7ab8", "white", "#2a7ab8") if self.isChecked() else (
            "transparent", "#888888", "#888888")
        self.setStyleSheet(
            "QPushButton {{ background:{}; color:{}; border:1px solid {};"
            " border-radius:11px; font-weight:bold; }}".format(*colors)
            + "QPushButton:disabled { color:rgba(128,128,128,130);"
              " border:1px dashed rgba(128,128,128,110);"
              " background:transparent; }")


class _Cell(_StatusView):
    """One direction of one service: dot, switch and time."""

    def __init__(self, item_id: str, arrow: str, label: str,
                 on_toggle: Callable[[bool], None] | None,
                 initially_enabled: bool) -> None:
        self._last_active: datetime | None = None
        self._throttle_until: datetime | None = None
        self._dot = QLabel()
        self._dot.setFixedSize(10, 10)
        self._dot.setStyleSheet(_dot_style(
            _STATUS_DOT[SourceStatus.INACTIVE]
            if initially_enabled else _DISABLED_DOT_COLOR))
        self.button = DirectionButton(
            item_id, arrow, on_toggle=self._on_toggle_wrapper(on_toggle),
            initially_enabled=initially_enabled)
        self.button.setMinimumWidth(0)
        self.button.setFixedSize(28, 22)
        self._label = label
        self._what = "Abrufen" if arrow == "↓" else "Hochladen"
        self._stamp_on_count = arrow == "↑"
        self._detail = ""
        self._describe()
        self.button.clicked.connect(lambda _on: self._describe())
        self._sync_label = QLabel()
        self._sync_label.setFixedWidth(34)
        font = self._sync_label.font()
        font.setPointSize(max(font.pointSize() - 2, 7))
        self._sync_label.setFont(font)
        self._sync_label.setStyleSheet("color:#888;")

    def set_checked(self, enabled: bool) -> None:
        super().set_checked(enabled)
        self._describe()

    def set_status(self, status: SourceStatus, detail: str = "") -> None:
        super().set_status(status, detail)
        self._detail = detail or _STATUS_TEXT[status]
        self._describe()

    def _describe(self) -> None:
        state = ("ein – Klick schaltet aus" if self.button.isChecked()
                 else "aus – Klick schaltet ein")
        lines = (self._label, f"{self._what} ist {state}", self._detail)
        self.button.setToolTip("\n".join(filter(None, lines)))


class OnlinePanel(QWidget):
    """One row per online service, with a switch for ↓ fetch and ↑ upload."""

    # grid columns of a direction: dot, switch, time
    _COLUMNS = {"down": (1, 2, 3), "up": (6, 7, 8)}
    _FETCH_COLUMN = 4

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(3)
        self._grid.setVerticalSpacing(3)
        self._grid.setColumnStretch(0, 1)
        self._grid.setColumnMinimumWidth(5, 6)
        self._cells: dict[tuple[str, str], _Cell] = {}
        self._placeholders: dict[tuple[str, str], QWidget] = {}
        self._names: dict[str, QLabel] = {}
        self._empty = QLabel("Noch kein Dienst eingerichtet "
                             "(Datei → Konfigurieren…).")
        self._empty.setWordWrap(True)
        self._empty.setStyleSheet("color:#888;")
        self._grid.addWidget(self._empty, len(_SERVICES), 0, 1, 9)

        self._timer = QTimer(self)
        self._timer.setInterval(60_000)
        self._timer.timeout.connect(
            lambda: [c.refresh_timestamp() for c in self._cells.values()])
        self._timer.start()

    def is_empty(self) -> bool:
        return not self._names

    def _add_row(self, service: str) -> int:
        row, can_down, can_up = next(
            (i, down, up) for i, (name, down, up) in enumerate(_SERVICES)
            if name == service)
        if service in self._names:
            return row
        self._empty.hide()
        self._names[service] = QLabel(service)
        self._grid.addWidget(self._names[service], row, 0)
        for direction, possible in (("down", can_down), ("up", can_up)):
            if possible:
                widget = DirectionButton("", "↓" if direction == "down" else "↑",
                                         initially_enabled=False)
                widget.setMinimumWidth(0)
                widget.setFixedSize(28, 22)
                widget.setEnabled(False)
                widget.setToolTip("Unter Datei → Konfigurieren… einrichten")
            else:
                widget = QLabel("–")
                widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
                widget.setFixedSize(28, 22)
                widget.setStyleSheet("color:#888;")
                widget.setToolTip("Bietet der Dienst bzw. ADIF Hub nicht an")
            self._placeholders[service, direction] = widget
            self._grid.addWidget(widget, row, self._COLUMNS[direction][1])
        return row

    def add(self, service: str, direction: str, item_id: str, label: str,
            on_toggle: Callable[[bool], None] | None = None,
            on_fetch: Callable[[], None] | None = None,
            initially_enabled: bool = True) -> None:
        """Add the switch for *direction* ("down" or "up") of *service*."""
        row = self._add_row(service)
        cell = _Cell(item_id, "↓" if direction == "down" else "↑", label,
                     on_toggle, initially_enabled)
        old = self._placeholders.pop((service, direction))
        self._grid.removeWidget(old)
        old.hide()
        old.deleteLater()
        dot, button, time_label = self._COLUMNS[direction]
        self._grid.addWidget(cell._dot, row, dot)
        self._grid.addWidget(cell.button, row, button)
        self._grid.addWidget(cell._sync_label, row, time_label)
        self._cells[direction, item_id] = cell
        if on_fetch is not None:
            fetch = QPushButton("↻")
            fetch.setFixedSize(22, 22)
            fetch.setToolTip(
                "Jetzt alle Bestätigungen seit Beginn abrufen"
                if service in ("LoTW", "eQSL")
                else "Jetzt abrufen (Drosselung überspringen)")
            fetch.clicked.connect(on_fetch)
            self._grid.addWidget(fetch, row, self._FETCH_COLUMN)

    def add_hint(self, service: str, text: str) -> None:
        """Show why the upload of *service* is not available."""
        row = self._add_row(service)
        old = self._placeholders.pop((service, "up"))
        self._grid.removeWidget(old)
        old.hide()
        old.deleteLater()
        hint = QLabel(text)
        hint.setStyleSheet("color:#d08a20;")
        hint.setToolTip("Unter Datei → Konfigurieren… ergänzen")
        dot, _button, time_label = self._COLUMNS["up"]
        self._placeholders[service, "up"] = hint
        self._grid.addWidget(hint, row, dot, 1, time_label - dot + 1)

    def set_checked(self, direction: str, item_id: str, enabled: bool) -> None:
        cell = self._cells.get((direction, item_id))
        if cell:
            cell.set_checked(enabled)

    def update_status(self, direction: str, item_id: str,
                      status: SourceStatus, detail: str = "") -> None:
        cell = self._cells.get((direction, item_id))
        if cell:
            cell.set_status(status, detail)
