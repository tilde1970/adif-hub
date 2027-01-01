"""Log viewer and the handler that feeds it."""

from __future__ import annotations
import collections
import logging
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QPushButton, QApplication, QDialog,
)


_LOG_COLORS = {
    logging.DEBUG:    "#888888",
    logging.INFO:     "#cccccc",
    logging.WARNING:  "#ffaa00",
    logging.ERROR:    "#ff5555",
    logging.CRITICAL: "#ff2222",
}


_LOG_MAX_LINES = 2000   # lines kept in the rolling buffer


class LogViewerDialog(QDialog):
    """Non-modal, scrollable log window.  Stays open while the user works."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ADIF Hub — Log")
        self.setMinimumSize(860, 480)
        self.resize(1000, 560)
        self.setWindowFlags(
            Qt.WindowType.Window |
            Qt.WindowType.WindowMinimizeButtonHint |
            Qt.WindowType.WindowCloseButtonHint)

        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        from PyQt6.QtWidgets import QTextEdit, QCheckBox
        from PyQt6.QtGui import QFont

        self._text = QTextEdit()
        self._text.setReadOnly(True)
        font = QFont("Monospace")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(9)
        self._text.setFont(font)
        self._text.setStyleSheet(
            "QTextEdit { background:#1a1a1a; color:#cccccc; border:none; }")
        layout.addWidget(self._text)

        btn_row = QHBoxLayout()
        self._auto_scroll = QCheckBox("Auto-Scroll")
        self._auto_scroll.setChecked(True)
        btn_row.addWidget(self._auto_scroll)
        btn_row.addStretch()

        copy_btn = QPushButton("Kopieren")
        copy_btn.setFixedWidth(90)
        copy_btn.clicked.connect(self._copy_all)
        btn_row.addWidget(copy_btn)

        clear_btn = QPushButton("Löschen")
        clear_btn.setFixedWidth(90)
        clear_btn.clicked.connect(self._text.clear)
        btn_row.addWidget(clear_btn)


        layout.addLayout(btn_row)

    def append_record(self, html_line: str) -> None:
        """Append one pre-formatted HTML line (called from main-thread timer only)."""
        self._text.append(html_line)
        if self._auto_scroll.isChecked():
            sb = self._text.verticalScrollBar()
            sb.setValue(sb.maximum())

    def load_file_content(self, text: str) -> None:
        """Populate the viewer with the full content of the log file at once."""
        import html as _html
        parts: list[str] = []
        for line in text.splitlines():
            if not line:
                continue
            levelno = logging.INFO
            for lvl, no in (("DEBUG", logging.DEBUG), ("INFO", logging.INFO),
                            ("WARNING", logging.WARNING), ("ERROR", logging.ERROR),
                            ("CRITICAL", logging.CRITICAL)):
                if lvl in line:
                    levelno = no
                    break
            color = _LOG_COLORS.get(levelno, "#cccccc")
            parts.append(
                f'<div style="color:{color};margin:0;padding:0;">'
                f'{_html.escape(line)}</div>')
        # Set all content in one call — avoids per-line document change signals
        self._text.setHtml(
            '<html><body style="background:#1a1a1a;font-family:monospace;'
            'font-size:9pt;white-space:pre;">'
            + "".join(parts) + "</body></html>"
        )
        sb = self._text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _copy_all(self) -> None:
        QApplication.clipboard().setText(self._text.toPlainText())


class _GuiLogHandler(logging.Handler):
    """Logging handler that appends formatted records to a thread-safe deque.

    Using a deque + QTimer poll instead of cross-thread signal emission
    avoids PyQt6 threading pitfalls when records arrive from background threads.
    """

    _FMT = logging.Formatter(
        "%(asctime)s %(levelname)-8s %(name)-28s %(message)s",
        datefmt="%H:%M:%S",
    )

    def __init__(self, buffer: "collections.deque") -> None:
        super().__init__()
        self.setFormatter(self._FMT)
        self._buffer = buffer

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            self._buffer.append((msg, record.levelno))
        except Exception:
            pass
