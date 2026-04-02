"""Main PyQt6 window for the ADIF Hub."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from PyQt6.QtCore import Qt, pyqtSignal, QObject, QTimer
from PyQt6.QtGui import QAction, QIcon, QColor
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGroupBox, QTableWidget, QTableWidgetItem,
    QLabel, QStatusBar, QSplitter, QPushButton,
    QHeaderView, QAbstractItemView, QMenuBar, QMenu,
    QSystemTrayIcon, QApplication,
)

from ..core.hub import AdifHub, SourceStatus
from ..core.qso import QSO
from .status_widget import SourceStatusPanel

if TYPE_CHECKING:
    from ..sources.base import BaseSource

log = logging.getLogger(__name__)

_CONFIG_PATH = Path.home() / ".config" / "adif_hub" / "config.yaml"

_QSO_COLUMNS = [
    ("Date",      "qso_date"),
    ("Time",      "time_on"),
    ("Call",      "call"),
    ("Band",      "band"),
    ("Mode",      "mode"),
    ("Freq",      "freq"),
    ("RST Sent",  "rst_sent"),
    ("RST Rcvd",  "rst_rcvd"),
    ("Grid",      "gridsquare"),
    ("Name",      "name"),
    ("Country",   "country"),
    ("DXCC",      "dxcc"),
    ("CQ",        "cqz"),
    ("ITU",       "ituz"),
    ("State",     "state"),
    ("QTH",       "qth"),
    ("IOTA",      "iota"),
    ("SOTA",      "sota_ref"),
    ("WWFF",      "wwff_ref"),
    ("POTA",      "pota_ref"),
    ("Comment",   "comment"),
    ("Source",    "_source"),
]


class _HubSignalBridge(QObject):
    """Bridges thread-safe hub callbacks to Qt signals."""
    qso_received    = pyqtSignal(object)        # QSO
    status_changed  = pyqtSignal(str, object, str)  # source_id, SourceStatus, detail


class MainWindow(QMainWindow):
    """ADIF Hub main window."""

    def __init__(self, hub: AdifHub,
                 sources: list["BaseSource"] | None = None,
                 config: dict | None = None,
                 config_path: Path = _CONFIG_PATH) -> None:
        super().__init__()
        self.hub = hub
        self.sources = sources or []
        self._config = config or {}
        self._config_path = config_path
        self._bridge = _HubSignalBridge()
        self._qso_count = 0
        self._pending: list[QSO] = []   # batch buffer for history imports
        self._flush_timer = QTimer(self)
        self._flush_timer.setInterval(100)  # flush every 100 ms
        self._flush_timer.timeout.connect(self._flush_pending)
        self._flush_timer.start()

        self.setWindowTitle("ADIF Hub")
        self.setMinimumSize(960, 620)
        self._build_ui()
        self._build_menu()
        self._build_tray()
        self._connect_signals()
        self._register_with_hub()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 8)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter)

        # Left: source status panel
        left = QGroupBox("Sources")
        self._left_layout = QVBoxLayout(left)
        self._status_panel = SourceStatusPanel()
        self._left_layout.addWidget(self._status_panel)
        self._left_layout.addStretch()
        left.setFixedWidth(290)
        splitter.addWidget(left)

        # Right: QSO table
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)

        self._table = QTableWidget(0, len(_QSO_COLUMNS))
        self._table.setHorizontalHeaderLabels([c[0] for c in _QSO_COLUMNS])
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive)
        self._table.horizontalHeader().setStretchLastSection(False)
        # Fixed-width columns for known-small fields
        for _col_idx, (_col_hdr, _col_attr) in enumerate(_QSO_COLUMNS):
            if _col_attr in ("qso_date", "time_on"):
                self._table.setColumnWidth(_col_idx, 90)
            elif _col_attr in ("band", "mode", "cqz", "ituz", "dxcc"):
                self._table.setColumnWidth(_col_idx, 55)
            elif _col_attr in ("freq", "rst_sent", "rst_rcvd"):
                self._table.setColumnWidth(_col_idx, 70)
            elif _col_attr in ("call", "gridsquare"):
                self._table.setColumnWidth(_col_idx, 80)
            elif _col_attr == "_source":
                self._table.setColumnWidth(_col_idx, 120)
            else:
                self._table.setColumnWidth(_col_idx, 100)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        right_layout.addWidget(self._table)

        toolbar = QHBoxLayout()
        self._clear_btn = QPushButton("Clear log")
        self._clear_btn.clicked.connect(self._on_clear)
        toolbar.addWidget(self._clear_btn)
        toolbar.addStretch()
        self._count_label = QLabel("0 QSOs")
        toolbar.addWidget(self._count_label)
        right_layout.addLayout(toolbar)

        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)

        self.setStatusBar(QStatusBar())

    def _build_menu(self) -> None:
        bar = self.menuBar()

        # File menu
        file_menu = bar.addMenu("&File")
        cfg_action = QAction("&Configure…", self)
        cfg_action.setShortcut("Ctrl+,")
        cfg_action.triggered.connect(self._on_configure)
        file_menu.addAction(cfg_action)

        file_menu.addSeparator()

        quit_action = QAction("&Quit", self)
        quit_action.setShortcut("Ctrl+Q")
        quit_action.triggered.connect(QApplication.quit)
        file_menu.addAction(quit_action)

        # Sources menu
        src_menu = bar.addMenu("&Sources")
        start_all = QAction("Start &all", self)
        start_all.triggered.connect(self._on_start_all_sources)
        src_menu.addAction(start_all)
        stop_all = QAction("Stop a&ll", self)
        stop_all.triggered.connect(self._on_stop_all_sources)
        src_menu.addAction(stop_all)

        # Help menu
        help_menu = bar.addMenu("&Help")
        about_action = QAction("&About", self)
        about_action.triggered.connect(self._on_about)
        help_menu.addAction(about_action)

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = None
            return

        self._tray = QSystemTrayIcon(self)
        # Generate a simple coloured icon programmatically
        from PyQt6.QtGui import QPixmap, QPainter, QBrush
        pix = QPixmap(22, 22)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QBrush(QColor("#00CC44")))
        p.setPen(QColor("#008833"))
        p.drawEllipse(2, 2, 18, 18)
        p.end()
        self._tray.setIcon(QIcon(pix))
        self._tray.setToolTip("ADIF Hub")

        tray_menu = QMenu()
        show_action = QAction("Show", self)
        show_action.triggered.connect(self.show)
        tray_menu.addAction(show_action)
        tray_menu.addSeparator()
        quit_tray = QAction("Quit", self)
        quit_tray.triggered.connect(QApplication.quit)
        tray_menu.addAction(quit_tray)

        self._tray.setContextMenu(tray_menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    # ------------------------------------------------------------------
    # Signal wiring
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        self._bridge.qso_received.connect(self._on_qso)
        self._bridge.status_changed.connect(self._on_status_changed)

    def _register_with_hub(self) -> None:
        self.hub.add_output(self._bridge.qso_received.emit)
        self.hub.add_status_listener(self._bridge.status_changed.emit)

        for source in self.sources:
            self._status_panel.add_source(source.source_id, source.label)
            status, detail = self.hub.get_source_status(source.source_id)
            self._status_panel.update_source(source.source_id, status, detail)

        # Pre-populate table from persistent store (non-blocking via timer)
        stored = self.hub.store.get_all()
        for qso in stored:
            qso._live = False
            self._pending.append(qso)
        log.info("Store: %d QSOs vorgeladen", len(stored))

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    def _on_qso(self, qso: QSO) -> None:
        if qso._live:
            # Live QSOs: flush any pending history first, then insert immediately
            self._flush_pending()
            self._insert_rows([qso])
            self._table.scrollToBottom()
            self.statusBar().showMessage(f"Last: {qso}", 5000)
            if self._tray:
                self._tray.showMessage(
                    "New QSO",
                    f"{qso.call}  {qso.band}  {qso.mode}",
                    QSystemTrayIcon.MessageIcon.Information,
                    3000,
                )
        else:
            # Historical QSOs: buffer and flush in batches via timer
            self._pending.append(qso)

    def _flush_pending(self) -> None:
        if not self._pending:
            return
        batch, self._pending = self._pending, []
        self._insert_rows(batch)
        self.statusBar().showMessage(
            f"Lade History... {self._qso_count} QSOs", 0)

    def _insert_rows(self, qsos: list) -> None:
        """Insert QSOs into the table efficiently (batch-safe)."""
        if not qsos:
            return
        self._table.setUpdatesEnabled(False)
        self._table.setSortingEnabled(False)
        start_row = self._table.rowCount()
        self._table.setRowCount(start_row + len(qsos))
        for i, qso in enumerate(qsos):
            row = start_row + i
            for col, (_, attr) in enumerate(_QSO_COLUMNS):
                val = qso._source if attr == "_source" else (
                    getattr(qso, attr, "") or qso.extra.get(attr, ""))
                if hasattr(val, "strftime"):
                    val = val.strftime("%H:%M:%S") if hasattr(val, "hour") \
                        else val.strftime("%Y-%m-%d")
                elif isinstance(val, float):
                    val = f"{val:.4f}"
                self._table.setItem(row, col,
                                    QTableWidgetItem(str(val) if val else ""))
        self._table.setUpdatesEnabled(True)
        self._table.setSortingEnabled(True)
        self._qso_count += len(qsos)
        self._count_label.setText(f"{self._qso_count} QSOs")

    def _on_status_changed(self, source_id: str,
                           status: SourceStatus, detail: str) -> None:
        self._status_panel.update_source(source_id, status, detail)

    def _on_clear(self) -> None:
        self._table.setRowCount(0)
        self._qso_count = 0
        self._count_label.setText("0 QSOs")

    def _on_configure(self) -> None:
        from .config_dialog import ConfigDialog
        dlg = ConfigDialog(self._config, parent=self)
        if dlg.exec():
            self._config = dlg.get_config()
            self._save_config()
            self._apply_config(self._config)

    def _on_start_all_sources(self) -> None:
        for src in self.sources:
            src.start()

    def _on_stop_all_sources(self) -> None:
        for src in self.sources:
            src.stop()

    def _on_about(self) -> None:
        from PyQt6.QtWidgets import QMessageBox
        QMessageBox.about(
            self, "ADIF Hub",
            "<b>ADIF Hub</b> v0.1.0<br>"
            "Central aggregator for amateur radio logging sources.<br><br>"
            "Sources: WSJT-X · FLdigi · CQRLOG · QLog · ADIF files · LoTW · eQSL<br>"
            "Outputs: ADIF file · UDP feed · UAAC export · LoTW upload",
        )

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.setVisible(not self.isVisible())

    # ------------------------------------------------------------------
    # Config persistence + live reload
    # ------------------------------------------------------------------

    def _save_config(self) -> None:
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        with self._config_path.open("w", encoding="utf-8") as fh:
            yaml.dump(self._config, fh, default_flow_style=False,
                      allow_unicode=True)
        log.info("Config saved to %s", self._config_path)

    def _apply_config(self, cfg: dict) -> None:
        """Stop all current sources, rebuild from new config, start them."""
        from ..builder import build_sources

        # Stop and remove existing sources
        for src in self.sources:
            src.stop()
        self.sources = []

        # Rebuild status panel in-place
        self._left_layout.removeWidget(self._status_panel)
        self._status_panel.deleteLater()
        self._status_panel = SourceStatusPanel()
        self._left_layout.insertWidget(0, self._status_panel)

        # Build and start new sources
        self.sources = build_sources(cfg, self.hub)
        for src in self.sources:
            self._status_panel.add_source(src.source_id, src.label)
            status, detail = self.hub.get_source_status(src.source_id)
            self._status_panel.update_source(src.source_id, status, detail)
            src.start()

        log.info("Sources reloaded: %s", [s.source_id for s in self.sources])

    # ------------------------------------------------------------------
    # Window behaviour
    # ------------------------------------------------------------------

    def closeEvent(self, event) -> None:
        """Minimise to tray instead of quitting, if tray is available."""
        if self._tray and self._tray.isVisible():
            self.hide()
            event.ignore()
        else:
            self._shutdown()
            event.accept()

    def _shutdown(self) -> None:
        self._flush_timer.stop()
        self.hub.remove_output(self._bridge.qso_received.emit)
        for source in self.sources:
            source.stop()
        self.hub.stop()
        QApplication.quit()
