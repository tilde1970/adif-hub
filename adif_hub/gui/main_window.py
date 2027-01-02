"""Main PyQt6 window for the ADIF Hub."""

from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timezone
import re
from functools import partial
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from PyQt6.QtCore import Qt, pyqtSignal, QObject, QTimer
from PyQt6.QtGui import (
    QColor, QFontMetrics,
    QKeySequence, QShortcut, QAction, QActionGroup, QPalette,
)
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QTableView,
    QLabel, QStatusBar, QSplitter, QPushButton, QHeaderView, QAbstractItemView,
    QMenu, QSystemTrayIcon, QApplication, QLineEdit, QToolButton,
)

from ..core import wavelog_v2
from ..core.hub import AdifHub, SourceStatus
from ..core import search
from ..core.qso import QSO
from ..core.merge_rules import _source_tier
from . import theme
from .qso_table import (
    QsoTableModel, qso_key, _SourceBadgeDelegate, _badge_sources,
    _SOURCE_BADGE_MAP, _ATTR_TO_LABEL, _DEFAULT_VISIBLE_ATTRS, _COL_WIDTHS,
)
from .upload_queue_dialog import UploadQueueDialog
from .plain_errors import plain_error
from . import design
from .dashboard import ChipBar, KpiBar, figures
from .sidebar import MovableBox, box_order
from .status_widget import (
    SourceButton,
    OUTPUT_SERVICES, SOURCE_SERVICES, OnlinePanel, SourceStatusPanel)
from .column_picker import (
    ColumnPickerDialog,
)
from .help_viewer import (
    HelpViewerDialog,
)
from .log_viewer import (
    LogViewerDialog,
    _GuiLogHandler,
)
from .window_database import (
    DatabaseActions,
)
from .window_delete import (
    DeleteActions,
)
from .window_help import (
    HelpActions,
)
from .window_online import (
    OnlineActions,
)
from .window_records import (
    RecordActions,
)

if TYPE_CHECKING:
    from ..sources.base import BaseSource

log = logging.getLogger(__name__)


















def _is_confirmed(qso: QSO) -> bool:
    """Confirmed anywhere: LoTW, eQSL, QRZ.com, DCL or by card."""
    return any(value.upper() in ("Y", "V") for value in (
        qso.lotw_qsl_rcvd, qso.eqsl_qsl_rcvd, qso.qsl_rcvd, qso.qrz_qsl_rcvd,
        qso.dcl_qsl_rcvd))


def _band_order(band: str) -> float:
    """Sort key: longest wavelength first ("160m" … "2m", "70cm")."""
    for suffix, factor in (("mm", 0.001), ("cm", 0.01), ("m", 1.0)):
        if band.endswith(suffix):
            try:
                return -float(band[:-len(suffix)]) * factor
            except ValueError:
                break
    return 0.0





_CONFIG_PATH = Path.home() / ".config" / "adif_hub" / "config.yaml"








def _add_qrz_column(config: dict) -> None:
    """Show the new QRZR column once, next to QRZS in a saved column list."""
    columns, ui = config.get("columns"), config.setdefault("ui", {})
    if ui.get("qrz_rcvd_column_added"):
        return
    ui["qrz_rcvd_column_added"] = True
    if (columns and "qrzcom_qso_upload_status" in columns
            and "qrz_qsl_rcvd" not in columns):
        columns.insert(columns.index("qrzcom_qso_upload_status") + 1,
                       "qrz_qsl_rcvd")


# ---------------------------------------------------------------------------
# Column-picker dialog
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# Merge dialog
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# Log viewer
# ---------------------------------------------------------------------------













# ---------------------------------------------------------------------------
# Signal bridge
# ---------------------------------------------------------------------------

class _HubSignalBridge(QObject):
    """Bridges thread-safe hub callbacks to Qt signals."""
    qso_received           = pyqtSignal(object)            # QSO
    status_changed         = pyqtSignal(str, object, str)  # source_id, SourceStatus, detail
    output_status_changed  = pyqtSignal(str, object, str)  # output_id, SourceStatus, detail
    live_qso_posted        = pyqtSignal(str)               # _source of the sender
    lookup_results_ready   = pyqtSignal(object)            # list[tuple[key, QSO]]
    sync_result            = pyqtSignal(str)               # result message string
    loading_progress       = pyqtSignal(int, int)          # (done, total)
    store_preloaded        = pyqtSignal(list)               # list[QSO] — initial store contents
    update_checked         = pyqtSignal(object, str, bool)  # (version|None, error, manual)
    lotw_uploaded          = pyqtSignal(bool, str)          # (ok, message)
    wavelog_planned        = pyqtSignal(object, str)        # (changes, error)
    wavelog_progress       = pyqtSignal(int, int)           # (done, total)
    wavelog_applied        = pyqtSignal(int, object, str)   # (done, errors, file)
    fill_updated           = pyqtSignal(object)             # QSO
    fill_progress          = pyqtSignal(int, int)           # (done, total) calls
    fill_done              = pyqtSignal(str)                # error or ""
    delete_progress        = pyqtSignal(str, int, int)      # (verb, done, total)
    delete_planned         = pyqtSignal(object, object, object)  # (qsos, services, items)
    delete_done            = pyqtSignal(object, int, object, str)  # (qsos, done, errors, file)


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class MainWindow(RecordActions, DeleteActions, OnlineActions, DatabaseActions, HelpActions, QMainWindow):
    """ADIF Hub main window."""

    def __init__(self, hub: AdifHub,
                 sources: list["BaseSource"] | None = None,
                 outputs: list | None = None,
                 config: dict | None = None,
                 config_path: Path = _CONFIG_PATH,
                 log_file: Path | None = None) -> None:
        super().__init__()
        self.hub = hub
        self.sources = sources or []
        self.outputs = outputs or []
        self._config = config or {}
        theme.apply(self._config.get("ui", {}).get("theme", "system"))
        self._log_file = log_file
        self._config_path = config_path
        self._bridge = _HubSignalBridge()
        self._pending: list[QSO] = []   # batch buffer for history imports

        # Log viewer — deque buffer captures records from all threads; a QTimer
        # drains it into the viewer widget every 500 ms on the main thread.
        import collections
        self._log_buffer: collections.deque = collections.deque(maxlen=5000)
        self._log_viewer: LogViewerDialog | None = None
        self._help_viewer: HelpViewerDialog | None = None
        self._log_handler = _GuiLogHandler(self._log_buffer)
        logging.getLogger().addHandler(self._log_handler)
        self._log_drain_timer = QTimer(self)
        self._log_drain_timer.setInterval(500)
        self._log_drain_timer.timeout.connect(self._drain_log_buffer)
        self._log_drain_timer.start()

        # Active column list derived from config (or defaults)
        _add_qrz_column(self._config)
        visible_attrs = self._config.get("columns", _DEFAULT_VISIBLE_ATTRS)
        self._active_cols: list[tuple[str, str]] = self._attrs_to_cols(visible_attrs)

        self._flush_timer = QTimer(self)
        self._flush_timer.setInterval(100)
        self._flush_timer.timeout.connect(self._flush_pending)
        self._flush_timer.start()

        from ..resources.icon import make_icon
        self._app_icon = make_icon(256)

        self.setWindowTitle("ADIF Hub")
        self.setWindowIcon(self._app_icon)
        self.setMinimumSize(960, 620)
        self._sync_server = None      # PeerSyncServer instance (if enabled)

        import time as _time
        _t = _time.monotonic()
        self._build_ui()
        log.debug("_build_ui(): %.2fs", _time.monotonic() - _t)
        _t = _time.monotonic()
        self._build_menu()
        log.debug("_build_menu(): %.2fs", _time.monotonic() - _t)
        self._tray = None
        # QSOs reported before the store preload arrived (startup catch-up)
        self._preloaded = False
        self._early: dict[tuple, QSO] = {}
        self._connect_signals()
        _t = _time.monotonic()
        self._register_with_hub()
        log.debug("_register_with_hub(): %.2fs", _time.monotonic() - _t)
        self._start_sync_server()
        # QSystemTrayIcon.isSystemTrayAvailable() does a synchronous D-Bus
        # probe that can block for several seconds on some Linux desktops —
        # deferred so it never delays the window's first paint.
        QTimer.singleShot(0, self._build_tray)
        QTimer.singleShot(200, self._show_first_run_warning)
        self._update_label = None
        if self._config.get("ui", {}).get("check_updates", True):
            QTimer.singleShot(3000, self._check_for_updates)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _shade_table_rows(self) -> None:
        """Table colours of the current design."""
        # from the application: the table's own palette is the previous theme
        palette = QPalette(QApplication.palette())
        c = design.colors()
        palette.setColor(QPalette.ColorRole.Base, QColor(c["card"]))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor(c["stripe"]))
        # a soft selection, so that the pills keep their colours
        palette.setColor(QPalette.ColorRole.Highlight, QColor(design.mix(
            QColor(c["card"]), QColor(design.BLUE), 0.22)))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(c["text"]))
        self._table.setPalette(palette)
        self._search_box.setStyleSheet(
            f"QLineEdit {{ background:{c['card']}; border:1px solid {c['line']};"
            " border-radius:8px; padding:6px 10px; }"
            f"QLineEdit:focus {{ border-color:{design.BLUE}; }}")
        self._table.horizontalHeader().setStyleSheet(
            f"QHeaderView::section {{ background:{c['card']}; color:{c['muted']};"
            f" border:none; border-bottom:1px solid {c['line']};"
            " padding:6px 4px; font-weight:bold; }")

    def _set_theme(self, name: str) -> None:
        theme.apply(name)
        self._shade_table_rows()
        self._table.viewport().update()     # cell colours follow the theme
        self._kpis.restyle()
        self._mark_chips()
        for box in self._sidebar.findChildren(MovableBox):
            box.restyle()
        for button in self.findChildren(SourceButton):
            button.restyle()
        self._config.setdefault("ui", {})["theme"] = name
        self._save_config()


    @staticmethod
    def _attrs_to_cols(attrs: list[str]) -> list[tuple[str, str]]:
        """Convert a list of attr names to (label, attr) pairs."""
        return [(_ATTR_TO_LABEL.get(a, a), a) for a in attrs]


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

        # Left: sources + outputs status panels
        left = self._sidebar = QWidget()
        self._left_layout = QVBoxLayout(left)
        self._left_layout.setContentsMargins(0, 0, 0, 0)
        self._left_layout.setSpacing(4)
        self._start_hint = QLabel(
            "Noch keine Quelle eingeschaltet. Auf den Namen einer lokalen "
            "Quelle oder bei einem Online-Dienst auf ↓ klicken.")
        self._start_hint.setWordWrap(True)
        self._start_hint.setStyleSheet("color:#b07800;")
        self._left_layout.addWidget(self._start_hint)

        self._online_panel = OnlinePanel()
        self._status_panel = SourceStatusPanel()
        self._output_panel = SourceStatusPanel()
        boxes = {
            "sources": ("Lokale Quellen", self._status_panel),
            "outputs": ("Lokale Ausgaben", self._output_panel),
            "online": ("Online-Dienste  (↓ abrufen, ↑ hochladen)",
                       self._online_panel),
        }
        saved = self._config.get("ui", {}).get("sidebar_order") or []
        for key in dict.fromkeys([*saved, *boxes]):     # unsaved ones last
            if key in boxes:
                box = MovableBox(key, *boxes[key])
                box.moved.connect(self._on_sidebar_moved)
                self._left_layout.addWidget(box)

        self._left_layout.addStretch()
        left.setFixedWidth(300)
        splitter.addWidget(left)

        # Right: figures, search, chips, QSO table
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self._kpis = KpiBar()
        self._kpis.setVisible(self._config.get("ui", {}).get("show_figures", True))
        right_layout.addWidget(self._kpis)

        # Search bar
        search_row = QHBoxLayout()
        self._search_box = QLineEdit()
        self._search_box.setPlaceholderText(
            "Suchen…  z. B. DL1ABC, band:40m, datum:2026-12, -quelle:lotw  (Strg+F)")
        self._search_box.setToolTip(
            "Alle Begriffe müssen zutreffen.\n"
            "krefeld – in allen Feldern\n"
            "band:40m, mode:ft8, call:dl, grid:jo31, land:japan – in einem Feld\n"
            "-ft8 – ohne · \"bad bentheim\" – genau so\n"
            "datum:2026-12 oder datum:2026-01..2026-06\n"
            "quelle:qrz, -quelle:lotw – liegt (nicht) dort")
        self._search_box.setClearButtonEnabled(True)
        self._search_box.textChanged.connect(self._on_search_changed)

        # Escape clears search and returns focus to table
        def _on_search_key(event):
            from PyQt6.QtCore import Qt as _Qt
            if event.key() == _Qt.Key.Key_Escape:
                self._search_box.clear()
                self._table.setFocus()
            else:
                QLineEdit.keyPressEvent(self._search_box, event)

        self._search_box.keyPressEvent = _on_search_key  # type: ignore[assignment]
        # Collapses the sidebar; the arrow shows which way it will move.
        self._sidebar_btn = QToolButton()
        self._sidebar_btn.setToolTip("Seitenleiste ein-/ausblenden (F9)")
        search_row.insertWidget(0, self._sidebar_btn)
        search_row.addWidget(self._search_box)
        right_layout.addLayout(search_row)
        self._chips = ChipBar()
        self._chips.clicked.connect(self._on_chip)
        right_layout.addWidget(self._chips)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self._apply_search_filter)
        self._search_text = ""
        self._only_unconfirmed = False

        self._model = QsoTableModel(self._active_cols, self)
        self._table = QTableView()
        self._table.setModel(self._model)
        self._table.setShowGrid(False)
        self._table.setFrameShape(QTableView.Shape.NoFrame)
        self._table.verticalHeader().setDefaultSectionSize(32)
        # figures and chips follow the records, a moment after changes
        self._figures_timer = QTimer(self)
        self._figures_timer.setSingleShot(True)
        self._figures_timer.setInterval(300)
        self._figures_timer.timeout.connect(self._refresh_dashboard)
        for signal in (self._model.rowsInserted, self._model.rowsRemoved,
                       self._model.modelReset, self._model.dataChanged):
            signal.connect(lambda *_: self._figures_timer.start())
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.doubleClicked.connect(self._on_show_card)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        # Selected rows must not turn the labels bold (and too wide).
        self._table.horizontalHeader().setHighlightSections(False)
        self._table.horizontalHeader().setMinimumSectionSize(20)
        self._table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive)
        self._table.horizontalHeader().setStretchLastSection(False)
        self._table.horizontalHeader().setSectionsMovable(True)
        self._table.horizontalHeader().sectionMoved.connect(self._on_column_moved)
        # Dragging emits many resizes; save once the mouse comes to rest.
        self._applying_widths = False
        self._width_timer = QTimer(self)
        self._width_timer.setSingleShot(True)
        self._width_timer.setInterval(500)
        self._width_timer.timeout.connect(self._save_config)
        self._table.horizontalHeader().sectionResized.connect(self._on_column_resized)
        self._apply_column_widths()
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._shade_table_rows()
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_table_context_menu)
        self._apply_default_sort()
        self._table.setSortingEnabled(True)     # header clicks call model.sort
        # Sorting is held off while rows are updated, then applied once.
        self._resort_timer = QTimer(self)
        self._resort_timer.setSingleShot(True)
        self._resort_timer.setInterval(200)
        self._resort_timer.timeout.connect(self._model.resort)
        self._badge_delegate = _SourceBadgeDelegate(self._table)
        self._table.setItemDelegate(self._badge_delegate)
        self._badge_delegate.source_col = next(
            (i for i, (_, a) in enumerate(self._active_cols) if a == "_source"), -1)
        right_layout.addWidget(self._table)
        delete_key = QShortcut(QKeySequence(Qt.Key.Key_Delete), self._table)
        delete_key.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete_key.activated.connect(self._delete_selected)

        toolbar = QHBoxLayout()
        self._clear_btn = QPushButton("Anzeige leeren")
        self._clear_btn.setToolTip(
            "Leert nur die Tabelle, die Daten bleiben gespeichert")
        self._clear_btn.clicked.connect(self._on_clear_view)
        toolbar.addWidget(self._clear_btn)
        self._cols_btn = QPushButton("Spalten…")
        self._cols_btn.clicked.connect(self._on_select_columns)
        toolbar.addWidget(self._cols_btn)
        self._export_btn = QPushButton("ADIF exportieren…")
        self._export_btn.clicked.connect(self._on_export_adif)
        toolbar.addWidget(self._export_btn)
        self._dedup_btn = QPushButton("Duplikate bereinigen…")
        self._dedup_btn.clicked.connect(self._on_deduplicate)
        toolbar.addWidget(self._dedup_btn)
        toolbar.addStretch()
        self._count_label = QLabel("0 QSOs")
        toolbar.addWidget(self._count_label)
        right_layout.addLayout(toolbar)

        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)

        sb = QStatusBar()
        self.setStatusBar(sb)
        from PyQt6.QtWidgets import QProgressBar
        self._load_progress = QProgressBar()
        self._load_progress.setFixedHeight(14)
        self._load_progress.setFixedWidth(200)
        self._load_progress.setTextVisible(True)
        self._load_progress.setFormat("Lade… %v / %m")
        self._load_progress.hide()
        sb.addPermanentWidget(self._load_progress)

        # Stays as long as something is wrong; messages in the bar do not.
        self._errors: dict[tuple[str, str], str] = {}
        self._error_btn = QPushButton()
        self._error_btn.setFlat(True)
        self._error_btn.setStyleSheet("color:#cc3333; font-weight:bold;")
        self._error_btn.clicked.connect(self._on_show_errors)
        self._error_btn.hide()
        sb.addPermanentWidget(self._error_btn)

        # Timer that hides the progress bar a few seconds after loading completes
        # so the "✓ Bereit" state stays visible long enough to read.
        self._load_hide_timer = QTimer(self)
        self._load_hide_timer.setSingleShot(True)
        self._load_hide_timer.setInterval(10_000)
        self._load_hide_timer.timeout.connect(self._load_progress.hide)
        self._refresh_dashboard()

    # -- figures and chips ---------------------------------------------

    def _refresh_dashboard(self) -> None:
        records = self._model.records()
        self._kpis.show_figures(figures(records, _is_confirmed))
        chips = [("all", "Alle"), ("today", "Heute"),
                 ("unconfirmed", "Ohne Bestätigung")]
        for field in ("band", "mode"):
            # the two in most use
            common = Counter(getattr(q, field) for q in records
                             if getattr(q, field)).most_common(2)
            chips += [(f"{field}:{value.lower()}", value) for value, _ in common]
        self._chips.set_chips(chips + [("filter", "+ Filter…")])
        self._mark_chips()

    def _today_term(self) -> str:
        return f"datum:{datetime.now(timezone.utc):%Y-%m-%d}"

    def _mark_chips(self) -> None:
        words = self._search_box.text().lower().split()
        active = {key for key in self._chips.chips if key in words}
        if self._today_term() in words:
            active.add("today")
        if self._only_unconfirmed:
            active.add("unconfirmed")
        if not words and not self._only_unconfirmed:
            active.add("all")
        self._chips.set_active(active)

    def _on_chip(self, key: str) -> None:
        """A chip writes its term into the search box, or takes it out."""
        if key == "filter":
            self._on_filter_dialog()
            return
        if key == "unconfirmed":
            self._unconfirmed_action.toggle()
            return
        if key == "all":
            self._search_box.clear()
            self._unconfirmed_action.setChecked(False)
            return
        term = self._today_term() if key == "today" else key
        group = term.split(":")[0] + ":"     # one band, one mode, one date
        words = self._search_box.text().split()
        on = term in [w.lower() for w in words]
        words = [w for w in words if not w.lower().startswith(group)]
        self._search_box.setText(" ".join(words + ([] if on else [term])))

    def _on_toggle_figures(self, visible: bool) -> None:
        self._kpis.setVisible(visible)
        self._config.setdefault("ui", {})["show_figures"] = visible
        self._save_config()

    def _apply_column_widths(self) -> None:
        saved = self._config.get("column_widths") or {}
        self._applying_widths = True
        for col_idx, (_, attr) in enumerate(self._active_cols):
            width = saved.get(attr) or _COL_WIDTHS.get(attr, 100)
            self._table.setColumnWidth(
                col_idx, max(width, self._min_column_width(col_idx)))
        self._applying_widths = False

    def _min_column_width(self, col: int) -> int:
        """Width needed to show the column's header label completely.

        Not sectionSizeHint(): that reserves room for the sort arrow in every
        column, which would keep the status columns wide.
        """
        header = self._table.horizontalHeader()
        text = self._model.headerData(col, Qt.Orientation.Horizontal)
        bold = header.font()
        bold.setBold(True)
        width = QFontMetrics(bold).horizontalAdvance(text) + 14
        if header.sortIndicatorSection() == col:
            width += 18
        return width


    def _on_column_resized(self, col: int, _old: int, width: int) -> None:
        """Remember a column width the user has changed."""
        if self._applying_widths or width <= 0 or col >= len(self._active_cols):
            return
        minimum = self._min_column_width(col)
        if width < minimum:          # emits this signal again with the minimum
            self._table.setColumnWidth(col, minimum)
            return
        widths = self._config.get("column_widths") or {}
        widths[self._active_cols[col][1]] = width
        self._config["column_widths"] = widths
        self._width_timer.start()

    def _apply_default_sort(self) -> None:
        """Set sort indicator to the Date column, ascending (date+time order)."""
        date_col = next(
            (i for i, (_, a) in enumerate(self._active_cols) if a == "qso_date"), 0)
        self._table.horizontalHeader().setSortIndicator(
            date_col, Qt.SortOrder.DescendingOrder)





    # ------------------------------------------------------------------
    # Search / filter
    # ------------------------------------------------------------------

    def _focus_search(self) -> None:
        self._search_box.setFocus()
        self._search_box.selectAll()

    def _on_search_changed(self, text: str) -> None:
        self._search_text = text.strip()
        self._search_timer.start()
        self._mark_chips()

    def _search_record(self, qso: QSO) -> search.Record:
        record = qso.__dict__.get("_search_record")
        if record is None:
            names = [n for n in _badge_sources(qso).split("+") if n]
            record = search.Record(qso, [
                (n, _SOURCE_BADGE_MAP.get(n, ("", ""))[0]) for n in names])
            qso.__dict__["_search_record"] = record
        return record

    def _apply_search_filter(self) -> None:
        terms = search.parse(self._search_text)
        total = self._model.rowCount()
        visible = 0
        self._table.setUpdatesEnabled(False)
        for row in range(total):
            show = True
            if terms or self._only_unconfirmed:
                qso = self._model.record(row)
                show = not (
                    self._only_unconfirmed and _is_confirmed(qso)
                ) and (not terms or self._search_record(qso).matches(terms))
            self._table.setRowHidden(row, not show)
            visible += show
        self._table.setUpdatesEnabled(True)
        if self._only_unconfirmed:
            self._count_label.setText(
                f"{visible} / {total} QSOs (ohne Bestätigung)")
        elif terms:
            self._count_label.setText(f"{visible} / {total} QSOs")
        else:
            self._count_label.setText(f"{total} QSOs")
        hints = search.problems(self._search_text)
        if terms and not visible and not hints:
            hints = ["Nichts gefunden"]
        if hints:
            self._count_label.setText(
                f"{self._count_label.text()} – {hints[0]}")

    def _on_filter_dialog(self) -> None:
        from .filter_dialog import FilterDialog

        qsos = self._model.records()
        bands = {q.band.lower() for q in qsos if q.band}
        choices = {
            "band": sorted(bands, key=_band_order),
            "mode": sorted({q.mode for q in qsos if q.mode}),
            "land": sorted({q.country for q in qsos if q.country}, key=str.lower),
            "source": list(_SOURCE_BADGE_MAP),
        }
        dialog = FilterDialog(self._search_box.text(), choices, parent=self)
        if dialog.exec():
            self._search_box.setText(dialog.query())

    def _on_toggle_unconfirmed(self, only: bool) -> None:
        self._only_unconfirmed = only
        self._apply_search_filter()
        self._mark_chips()

    def _show_sidebar(self, visible: bool) -> None:
        self._sidebar.setVisible(visible)
        self._sidebar_btn.setText("◀" if visible else "▶")

    def _on_toggle_sidebar(self, visible: bool) -> None:
        self._show_sidebar(visible)
        self._config.setdefault("ui", {})["sidebar_visible"] = visible
        self._save_config()

    def _on_sidebar_moved(self) -> None:
        order = box_order(self._left_layout)
        self._config.setdefault("ui", {})["sidebar_order"] = order
        self._save_config()

    def _build_menu(self) -> None:
        bar = self.menuBar()

        # File menu
        file_menu = bar.addMenu("&Datei")
        cfg_action = QAction("&Konfigurieren…", self)
        cfg_action.setShortcut("Ctrl+,")
        cfg_action.triggered.connect(self._on_configure)
        file_menu.addAction(cfg_action)
        file_menu.addSeparator()
        quit_action = QAction("&Beenden", self)
        quit_action.setShortcut("Ctrl+Q")
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        # View menu
        view_menu = bar.addMenu("&Ansicht")
        cols_action = QAction("&Spalten auswählen…", self)
        cols_action.setShortcut("Ctrl+Shift+C")
        cols_action.triggered.connect(self._on_select_columns)
        view_menu.addAction(cols_action)
        search_action = QAction("&Suchen…", self)
        search_action.setShortcut("Ctrl+F")
        search_action.triggered.connect(self._focus_search)
        view_menu.addAction(search_action)
        filter_action = QAction("&Filter…", self)
        filter_action.setShortcut("Ctrl+Shift+F")
        filter_action.triggered.connect(self._on_filter_dialog)
        view_menu.addAction(filter_action)
        figures_action = QAction("&Kennzahlen anzeigen", self)
        figures_action.setCheckable(True)
        figures_action.setChecked(
            self._config.get("ui", {}).get("show_figures", True))
        figures_action.toggled.connect(self._on_toggle_figures)
        view_menu.addAction(figures_action)
        unconfirmed_action = self._unconfirmed_action = QAction(
            "Nur ohne &Bestätigung", self)
        unconfirmed_action.setShortcut("Ctrl+Shift+B")
        unconfirmed_action.setCheckable(True)
        unconfirmed_action.toggled.connect(self._on_toggle_unconfirmed)
        view_menu.addAction(unconfirmed_action)
        sidebar_action = QAction("Seiten&leiste anzeigen", self)
        sidebar_action.setShortcut("F9")
        sidebar_action.setCheckable(True)
        sidebar_action.setChecked(
            self._config.get("ui", {}).get("sidebar_visible", True))
        sidebar_action.toggled.connect(self._on_toggle_sidebar)
        view_menu.addAction(sidebar_action)
        self._sidebar_btn.clicked.connect(sidebar_action.trigger)
        self._show_sidebar(sidebar_action.isChecked())
        theme_menu = view_menu.addMenu("&Design")
        group = QActionGroup(self)
        current = self._config.get("ui", {}).get("theme", "system")
        for name, label in theme.THEMES.items():
            action = QAction(label, self, checkable=True)
            action.setChecked(name == (current if current in theme.THEMES
                                       else "system"))
            action.triggered.connect(lambda _on, n=name: self._set_theme(n))
            group.addAction(action)
            theme_menu.addAction(action)

        # Sources menu
        src_menu = bar.addMenu("&Quellen")
        start_all = QAction("Alle Quellen &starten", self)
        start_all.triggered.connect(self._on_start_all_sources)
        src_menu.addAction(start_all)
        stop_all = QAction("Alle Quellen s&toppen", self)
        stop_all.triggered.connect(self._on_stop_all_sources)
        src_menu.addAction(stop_all)

        # Tools menu
        tools_menu = bar.addMenu("&Werkzeuge")
        restore_action = QAction("Gelöschte oder geänderte QSOs &wiederherstellen…", self)
        restore_action.triggered.connect(self._on_restore_deleted)
        tools_menu.addAction(restore_action)
        export_now_action = QAction("Lokale Ausgaben jetzt &schreiben", self)
        export_now_action.setShortcut("Ctrl+E")
        export_now_action.setToolTip(
            "ADIF- und UAAC-Dateien sofort schreiben (auch im manuellen Modus)")
        export_now_action.triggered.connect(self._on_export_now)
        tools_menu.addAction(export_now_action)
        rebuild_action = QAction("Datenbank &neu aufbauen…", self)
        rebuild_action.triggered.connect(self._on_rebuild_db)
        tools_menu.addAction(rebuild_action)
        fill_action = QAction("Fehlende Namen/Q&TH ergänzen…", self)
        fill_action.setToolTip(
            "Name und QTH aller QSOs ohne diese Angaben bei QRZ.com nachschlagen")
        fill_action.triggered.connect(self._on_fill_names)
        tools_menu.addAction(fill_action)
        cabrillo_action = QAction("Markierte QSOs als &Cabrillo exportieren…", self)
        cabrillo_action.triggered.connect(self._on_export_cabrillo)
        tools_menu.addAction(cabrillo_action)
        queue_action = QAction("Wartende &Uploads…", self)
        queue_action.triggered.connect(
            lambda: UploadQueueDialog(self.outputs, self).exec())
        tools_menu.addAction(queue_action)
        tools_menu.addSeparator()
        wl_baseline_action = QAction("Wavelog &ADIF-Baseline einspielen…", self)
        wl_baseline_action.setToolTip(
            "ADIF-Export aus Wavelog importieren, um die lokale Tracking-Datenbank\n"
            "zu initialisieren. Danach werden nur noch fehlende QSOs hochgeladen.")
        wl_baseline_action.triggered.connect(self._on_wavelog_baseline)
        tools_menu.addAction(wl_baseline_action)
        wl_reset_action = QAction("Wavelog Tracking-DB &zurücksetzen…", self)
        wl_reset_action.setToolTip(
            "Löscht die lokale Upload-Tracking-Datenbank und lädt alle QSOs neu hoch.\n"
            "Vorher bitte alle QSOs in der Wavelog-Weboberfläche löschen.")
        wl_reset_action.triggered.connect(self._on_wavelog_reset_tracking)
        tools_menu.addAction(wl_reset_action)
        wl_fix_action = QAction("Wavelog: &falsch kodierte Einträge suchen…", self)
        wl_fix_action.triggered.connect(lambda: self._plan_wavelog(
            lambda client: wavelog_v2.plan_encoding_fixes(client.list_qsos())))
        tools_menu.addAction(wl_fix_action)
        qlog_fix_action = QAction("QLog: falsch kodierte Einträge &suchen…", self)
        qlog_fix_action.triggered.connect(self._on_qlog_fix_encoding)
        tools_menu.addAction(qlog_fix_action)
        tools_menu.addSeparator()

        hrdlog_sync_action = QAction("HRDLog.net — Ausstehende QSOs hochladen…", self)
        hrdlog_sync_action.setToolTip(
            "Lädt alle QSOs hoch, die noch nicht an HRDLog.net übermittelt wurden.\n"
            "Bereits hochgeladene QSOs werden übersprungen.")
        hrdlog_sync_action.triggered.connect(self._on_hrdlog_sync)
        tools_menu.addAction(hrdlog_sync_action)
        tools_menu.addSeparator()

        qlog_backup_action = QAction("Alle QSOs → &QLog schreiben (mit Backup)…", self)
        qlog_backup_action.setToolTip(
            "Schreibt alle QSOs aus dem Hub in die QLog-Datenbank.\n"
            "Erstellt vorher eine Sicherungskopie der Datei.")
        qlog_backup_action.triggered.connect(self._on_export_all_to_qlog_backup)
        tools_menu.addAction(qlog_backup_action)

        # Sync menu
        sync_menu = bar.addMenu("&Sync")
        sync_now_action = QAction("&Jetzt synchronisieren…", self)
        sync_now_action.setShortcut("Ctrl+Shift+S")
        sync_now_action.setToolTip("QSOs mit dem konfigurierten Peer abgleichen")
        sync_now_action.triggered.connect(self._on_sync_now)
        sync_menu.addAction(sync_now_action)

        # Help menu
        help_menu = bar.addMenu("&Hilfe")
        hilfe_action = QAction("&Bedienungsanleitung…", self)
        hilfe_action.setShortcut("F1")
        hilfe_action.triggered.connect(self._on_show_help)
        help_menu.addAction(hilfe_action)
        help_menu.addSeparator()
        log_action = QAction("&Log anzeigen…", self)
        log_action.setShortcut("Ctrl+L")
        log_action.triggered.connect(self._on_show_log)
        help_menu.addAction(log_action)
        help_menu.addSeparator()
        update_action = QAction("Nach &Updates suchen…", self)
        update_action.triggered.connect(
            lambda: self._check_for_updates(manual=True))
        help_menu.addAction(update_action)
        auto_update_action = QAction("Beim &Start nach Updates suchen", self)
        auto_update_action.setCheckable(True)
        auto_update_action.setChecked(
            self._config.get("ui", {}).get("check_updates", True))
        auto_update_action.toggled.connect(self._set_auto_update_check)
        help_menu.addAction(auto_update_action)
        help_menu.addSeparator()
        about_action = QAction("Ü&ber ADIF Hub", self)
        about_action.triggered.connect(self._on_about)
        help_menu.addAction(about_action)

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self._tray = None
            return

        QApplication.instance().setQuitOnLastWindowClosed(False)  # tray click may hide the window

        self._tray = QSystemTrayIcon(self)
        self._tray.setIcon(self._app_icon)
        self._tray.setToolTip("ADIF Hub")

        tray_menu = QMenu()
        show_action = QAction("Anzeigen", self)
        show_action.triggered.connect(self.show)
        tray_menu.addAction(show_action)
        tray_menu.addSeparator()
        quit_tray = QAction("Beenden", self)
        quit_tray.triggered.connect(self.close)
        tray_menu.addAction(quit_tray)

        self._tray.setContextMenu(tray_menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    # ------------------------------------------------------------------
    # Signal wiring
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        self._bridge.qso_received.connect(self._on_qso)
        self._bridge.live_qso_posted.connect(self._mark_received)
        self._bridge.status_changed.connect(self._on_status_changed)
        self._bridge.output_status_changed.connect(self._on_output_status_changed)
        self._bridge.lookup_results_ready.connect(self._on_lookup_results)
        self._bridge.sync_result.connect(
            lambda msg: self.statusBar().showMessage(msg, 8000)
        )
        self._bridge.loading_progress.connect(self._on_loading_progress)
        self._bridge.store_preloaded.connect(self._on_store_preloaded)
        self._bridge.update_checked.connect(self._on_update_checked)
        self._bridge.lotw_uploaded.connect(self._on_lotw_uploaded)
        self._wavelog_busy = False
        self._fill_stop = None    # threading.Event while filling name/QTH
        self._bridge.wavelog_planned.connect(self._on_wavelog_planned)
        self._bridge.wavelog_progress.connect(self._on_wavelog_progress)
        self._bridge.wavelog_applied.connect(self._on_wavelog_applied)
        self._delete_busy = self._delete_running = False
        self._delete_search = None
        self._bridge.fill_updated.connect(self._on_fill_updated)
        self._bridge.fill_progress.connect(self._on_fill_progress)
        self._bridge.fill_done.connect(self._on_fill_done)
        self._bridge.delete_progress.connect(self._on_delete_progress)
        self._bridge.delete_planned.connect(self._on_delete_planned)
        self._bridge.delete_done.connect(self._on_delete_done)

    def _register_with_hub(self) -> None:
        # Keep the object: every `.emit` access creates a new, unequal one,
        # so remove_output() needs exactly this reference.
        self._qso_callback = self._bridge.qso_received.emit
        self.hub.add_output(self._qso_callback)
        self.hub.add_status_listener(self._bridge.status_changed.emit)
        self.hub.add_received_listener(self._bridge.live_qso_posted.emit)
        self.hub.add_output_status_listener(
            self._bridge.output_status_changed.emit)
        self.hub.on_loading_progress(self._bridge.loading_progress.emit)

        import time as _time
        _t = _time.monotonic()
        self._add_to_panels(self._config.get("ui", {}))
        log.debug("outputs loop: %.2fs", _time.monotonic() - _t)
        # Reading + converting the full store (CPU-bound, pure Python) can take
        # a second or more on large logs, and under the GIL it competes with
        # whatever other startup work (source polling, other get_all() callers)
        # is running concurrently. Done off-thread so it never delays the
        # window's first paint; the table fills in a moment after showing.
        threading.Thread(target=self._preload_store, daemon=True,
                         name="store-preload").start()

    def _add_to_panels(self, ui_cfg: dict) -> None:
        """Show all sources/outputs and start the ones enabled in *ui_cfg*."""
        from ..builder import missing_output_settings

        enabled_sources = set(ui_cfg.get("enabled_sources", []))
        enabled_outputs = set(ui_cfg.get("enabled_outputs", []))
        self._start_hint.setVisible(
            not any(s.source_id in enabled_sources for s in self.sources))
        online = any(s.source_id in SOURCE_SERVICES for s in self.sources)
        self._start_hint.setText(
            "Noch keine Quelle eingeschaltet. Zum Empfangen auf den Namen einer "
            "lokalen Quelle" + (" oder bei einem Online-Dienst auf ↓" if online else "")
            + " klicken. Neue Quellen: Datei → Konfigurieren….".removesuffix("."))

        # radio software first, then logbooks, then online services
        for source in sorted(self.sources,
                             key=lambda s: _source_tier(s.source_id)):
            initially_enabled = source.source_id in enabled_sources

            def _src_toggle(enabled: bool, src=source) -> None:
                src.start() if enabled else src.stop()
                self._update_enabled_list("enabled_sources", src.source_id, enabled)

            service = SOURCE_SERVICES.get(source.source_id)
            if service:
                self._online_panel.add(
                    service, "down", source.source_id, source.label,
                    on_toggle=_src_toggle,
                    on_fetch=getattr(source, "fetch_now", None),
                    initially_enabled=initially_enabled)
            else:
                self._status_panel.add_source(
                    source.source_id, source.label, remote=source.remote,
                    on_toggle=_src_toggle,
                    initially_enabled=initially_enabled,
                    stamp_on_receive=True)
            status, detail = self.hub.get_source_status(source.source_id)
            self._show_source_status(source.source_id, status, detail)

            if initially_enabled:
                source.start()

        for output in self.outputs:
            initially_enabled = output.output_id in enabled_outputs

            def _out_toggle(enabled: bool, out=output) -> None:
                if enabled:
                    self.hub.add_output(out.handle)
                else:
                    self.hub.remove_output(out.handle)
                out.set_enabled(enabled)
                self._update_enabled_list("enabled_outputs", out.output_id, enabled)

            service = OUTPUT_SERVICES.get(output.output_id)
            if service:
                self._online_panel.add(
                    service, "up", output.output_id, output.label,
                    on_toggle=_out_toggle, initially_enabled=initially_enabled)
            else:
                self._output_panel.add_source(
                    output.output_id, output.label, remote=output.remote,
                    on_toggle=_out_toggle,
                    on_export=(partial(self._write_output, output)
                               if hasattr(output, "write_now") else None),
                    counts_only=True,
                    initially_enabled=initially_enabled)
            status, detail = self.hub.get_output_status(output.output_id)
            self._show_output_status(output.output_id, status, detail)

            if initially_enabled:
                output.set_enabled(True)   # triggers deferred initial sync (e.g. Wavelog)
            else:
                try:
                    self.hub.remove_output(output.handle)
                except ValueError:
                    pass
                output.set_enabled(False)

        for output_id, hint in missing_output_settings(self._config).items():
            self._online_panel.add_hint(OUTPUT_SERVICES[output_id], hint)

    def _preload_store(self) -> None:
        import time as _time
        _t = _time.monotonic()
        stored = self.hub.store.get_all()
        log.debug("store.get_all() (background): %.2fs", _time.monotonic() - _t)
        try:
            self._bridge.store_preloaded.emit(stored)
        except RuntimeError:        # window closed while we were loading
            log.debug("store preload finished after the window was closed")

    def _on_store_preloaded(self, stored: list) -> None:
        # A caught-up QSO may be in the snapshot *and* have been signalled;
        # show it once, preferring the stored record (it carries the db id).
        stored_keys = {qso_key(q) for q in stored}
        stored_ids = {q._db_id for q in stored}
        early_ids = {q._db_id: q for q in self._early.values()
                     if q._db_id is not None}
        rows = [early_ids.get(q._db_id) or self._early.get(qso_key(q), q)
                for q in stored]
        # (a signalled record without db id is older than the stored one)
        rows = [new if new._db_id is not None else old
                for new, old in zip(rows, stored)]
        rows += [q for k, q in self._early.items()
                 if k not in stored_keys and q._db_id not in stored_ids]
        self._early.clear()
        self._preloaded = True
        for qso in rows:
            if self._model.find(qso) is None:
                qso._live = False
                self._pending.append(qso)
        # Flush now so later updates find their rows.
        self._flush_pending()
        log.info("Store: %d QSOs vorgeladen", len(stored))

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    def _on_qso(self, qso: QSO) -> None:
        if qso._live:
            self._flush_pending()
            self._insert_rows([qso])
            self._table.scrollToTop()
            self.statusBar().showMessage(
                f"Neues QSO: {qso.call}  {qso.band}  {qso.mode}", 5000)
        else:
            if self._model.find(qso) is not None:
                # Merged update — refresh the existing row in-place
                self._update_row(qso)
            elif not self._preloaded:
                self._early[qso_key(qso)] = qso
            else:
                # Historical load — buffer for batch insert
                self._pending.append(qso)

    def _mark_received(self, sender: str) -> None:
        """Note the time at the sidebar row of the source that sent *qso*."""
        def plain(name: str) -> str:
            return re.sub(r"[^a-z0-9.]", "", name.lower().removeprefix("adif:"))

        senders = {plain(part) for part in sender.split("+")}
        for source in self.sources:
            if plain(source.source_id) in senders:
                self._status_panel.mark_received(source.source_id)

    def _flush_pending(self) -> None:
        if not self._pending:
            return
        batch, self._pending = self._pending, []
        # A record updated before its row exists is buffered twice; keep the
        # latest state only.
        latest = {q._db_id or qso_key(q): q for q in batch}
        self._insert_rows(list(latest.values()))
        self.statusBar().showMessage(f"Lade… {self._model.rowCount()} QSOs", 1500)


    def _update_row(self, qso: QSO) -> None:
        """Refresh the row showing *qso*."""
        # before the model repaints, so the search sees the new values
        qso.__dict__.pop("_search_record", None)
        if not self._model.update(qso):
            return
        if self._search_text or self._only_unconfirmed:   # may (not) match now
            self._search_timer.start()
        if not self._resort_timer.isActive():
            self._resort_timer.start()

    def _insert_rows(self, qsos: list) -> None:
        """Insert QSOs into the table (batch-safe)."""
        if not qsos:
            return
        self._model.add(qsos)
        # If a filter is active, apply it to newly inserted rows
        if self._search_text or self._only_unconfirmed:
            self._search_timer.start()
        else:
            self._show_count()

    def _show_count(self) -> None:
        self._count_label.setText(f"{self._model.rowCount()} QSOs")

    def _on_show_card(self, index) -> None:
        """Double click: the essentials of this QSO on one card."""
        from .qso_card import QsoCard

        qso = self._model.record(index.row())
        sources = [s for s in _badge_sources(qso).split("+") if s]
        QsoCard(qso, sources, parent=self).exec()






    def _selected_rows(self) -> list[int]:
        """The marked rows the user can see; rows hidden by the search stay
        marked in the selection model but must never be acted on."""
        rows = {i.row() for i in
                self._table.selectionModel().selectedIndexes()}
        return sorted(r for r in rows if not self._table.isRowHidden(r))





    # ------------------------------------------------------------------
    # Delete here and at the online services
    # ------------------------------------------------------------------









    def _on_loading_progress(self, done: int, total: int) -> None:
        if total == 0:
            return
        self._load_hide_timer.stop()
        self._load_progress.setMaximum(total)
        self._load_progress.setValue(done)
        self._load_progress.show()
        if done < total:
            self._load_progress.setFormat("Lade… %v / %m")
        else:
            # All sources finished — show a clear "done" state for 10 s.
            self._load_progress.setFormat(self._done_text())
            self._load_hide_timer.start()
            loaded = "Laden beendet" if self._errors else "Alle Quellen geladen"
            self.statusBar().showMessage(
                f"{loaded} — {self._model.rowCount()} QSOs", 0)

    def _done_text(self) -> str:
        return "Geladen, mit Fehlern" if self._errors else "✓ Bereit"

    # "wavelog" is both a source and an output id, so the direction matters
    def _show_source_status(self, source_id: str, status: SourceStatus,
                            detail: str) -> None:
        if status == SourceStatus.ERROR:
            detail = plain_error(detail)
        self._status_panel.update_source(source_id, status, detail)
        self._online_panel.update_status("down", source_id, status, detail)
        self._note_status("source", source_id, status, detail)

    def _show_output_status(self, output_id: str, status: SourceStatus,
                            detail: str) -> None:
        if status == SourceStatus.ERROR:
            detail = plain_error(detail)
        self._output_panel.update_source(output_id, status, detail)
        self._online_panel.update_status("up", output_id, status, detail)
        self._note_status("output", output_id, status, detail)

    def _note_status(self, kind: str, item_id: str,
                     status: SourceStatus, detail: str) -> None:
        """Keep the list of current errors and its button up to date."""
        if status == SourceStatus.CONNECTING:   # a retry: not yet known better
            return
        if status == SourceStatus.ERROR:
            self._errors[kind, item_id] = detail or "Fehler"
        elif self._errors.pop((kind, item_id), None) is None:
            return
        self._error_btn.setVisible(bool(self._errors))
        self._error_btn.setText(f"⚠ {len(self._errors)} Fehler")
        self._error_btn.setToolTip("\n".join(self._error_lines()))
        if self._load_progress.value() >= self._load_progress.maximum():
            self._load_progress.setFormat(self._done_text())

    def _error_lines(self) -> list[str]:
        lines = []
        for (kind, item_id), detail in self._errors.items():
            items = self.sources if kind == "source" else self.outputs
            name = next((i.label for i in items
                         if getattr(i, f"{kind}_id") == item_id), item_id)
            lines.append(f"{name}: {detail}")
        return lines

    def _on_show_errors(self) -> None:
        from PyQt6.QtWidgets import QMessageBox
        QMessageBox.warning(
            self, "Aktuelle Fehler",
            "\n\n".join(self._error_lines())
            + "\n\nDie technischen Meldungen stehen im Log (Strg+L).")

    def _on_status_changed(self, source_id: str,
                           status: SourceStatus, detail: str) -> None:
        self._show_source_status(source_id, status, detail)
        if status == SourceStatus.ERROR and detail:
            self._show_error(self.sources, "source_id", source_id, detail)

    def _on_output_status_changed(self, output_id: str,
                                  status: SourceStatus, detail: str) -> None:
        self._show_output_status(output_id, status, detail)
        if status == SourceStatus.ERROR and detail:
            self._show_error(self.outputs, "output_id", output_id, detail)

    def _show_error(self, items: list, attr: str, item_id: str,
                    detail: str) -> None:
        name = next((i.label for i in items if getattr(i, attr) == item_id),
                    item_id)
        self.statusBar().showMessage(f"{name}: {plain_error(detail)}", 15000)

    def _write_output(self, output) -> None:
        """The ▶ button of a file output: write, and say what happened."""
        output.write_now()
        status, detail = self.hub.get_output_status(output.output_id)
        if status == SourceStatus.ERROR:
            self._show_error(self.outputs, "output_id", output.output_id, detail)
        else:
            self.statusBar().showMessage(
                f"{output.label} geschrieben: {detail}", 8000)

    def _on_export_now(self) -> None:
        """Trigger write_now() on all local file outputs (Ctrl+E)."""
        triggered = []
        for out in self.outputs:
            fn = getattr(out, "write_now", None)
            if fn is not None and out._enabled:
                fn()
                triggered.append(out.label)
        if triggered:
            self.statusBar().showMessage(
                "Exportiert: " + ", ".join(triggered), 4000)
        else:
            self.statusBar().showMessage(
                "Keine lokalen Datei-Ausgaben aktiv", 3000)

    def _on_clear_view(self) -> None:
        """Empty the table, or load it again."""
        if self._clear_btn.text() == "Neu laden":
            self._reload_table()
            return
        self._on_clear()
        self._clear_btn.setText("Neu laden")
        self.statusBar().showMessage(
            "Nur die Anzeige ist leer, deine QSOs bleiben gespeichert.", 10_000)

    def _reload_table(self) -> None:
        self._on_clear()
        self._pending.clear()
        for qso in self.hub.store.get_all():
            qso._live = False
            self._pending.append(qso)
        self._flush_pending()

    def _on_clear(self) -> None:
        self._clear_btn.setText("Anzeige leeren")
        self._model.clear()
        self._show_count()















    def _on_select_columns(self) -> None:
        current_attrs = [attr for _, attr in self._active_cols]
        dlg = ColumnPickerDialog(current_attrs, parent=self)
        if not dlg.exec():
            return
        selected = dlg.selected_attrs()
        if not selected:
            return  # refuse empty selection
        self._active_cols = self._attrs_to_cols(selected)
        self._config["columns"] = selected
        self._save_config()
        self._rebuild_columns()

    def _on_column_moved(self, _logical: int, _old: int, _new: int) -> None:
        """Persist column order after a drag-and-drop reorder."""
        hdr = self._table.horizontalHeader()
        new_attrs = [
            self._active_cols[hdr.logicalIndex(vis)][1]
            for vis in range(hdr.count())
        ]
        self._config["columns"] = new_attrs
        self._save_config()

    def _rebuild_columns(self) -> None:
        """Show the chosen columns; the rows stay."""
        header = self._table.horizontalHeader()
        self._applying_widths = True
        # the new column list is already in the order to show
        header.blockSignals(True)
        for position in range(header.count()):
            header.moveSection(header.visualIndex(position), position)
        header.blockSignals(False)
        self._model.set_columns(self._active_cols)
        self._applying_widths = False
        self._badge_delegate.source_col = next(
            (i for i, (_, a) in enumerate(self._active_cols) if a == "_source"), -1)
        self._apply_column_widths()
        # the indicator may not change, so sort explicitly as well
        self._apply_default_sort()
        self._model.sort(header.sortIndicatorSection(),
                         header.sortIndicatorOrder())
        if self._search_text or self._only_unconfirmed:   # reset unhid all rows
            self._apply_search_filter()

    def _on_configure(self) -> None:
        from ..core import secrets
        from .config_dialog import ConfigDialog
        dlg = ConfigDialog(self._config, parent=self)
        if dlg.exec():
            old = self._config
            self._config = dlg.get_config()
            secrets.forget_cleared(old, self._config)
            self._enable_new_sources(old, self._config)
            self._save_config()
            # Apply new log level immediately (no restart needed)
            from main import setup_logging
            setup_logging(self._config)
            self._apply_config(self._config)

    @staticmethod
    def _enable_new_sources(old: dict, new: dict) -> None:
        """Switch on the sources that were just activated in the dialog.

        Outputs stay off: switching one on may start uploading right away.
        """
        def activated(cfg: dict) -> set[str]:
            sources = cfg.get("sources") or {}
            ids = {name for name, value in sources.items()
                   if isinstance(value, dict) and value.get("enabled")}
            ids |= {f"adif:{Path(e['path']).name}"
                    for e in sources.get("adif_files") or []
                    if e.get("enabled", True) and e.get("path")}
            return ids

        enabled = new.setdefault("ui", {}).setdefault("enabled_sources", [])
        enabled.extend(sorted(activated(new) - activated(old) - set(enabled)))

    def _on_start_all_sources(self) -> None:
        self._switch_all_sources(True)

    def _on_stop_all_sources(self) -> None:
        self._switch_all_sources(False)

    def _switch_all_sources(self, enabled: bool) -> None:
        for src in self.sources:
            # the switch first: the status dot follows it
            self._status_panel.set_checked(src.source_id, enabled)
            self._online_panel.set_checked("down", src.source_id, enabled)
            src.start() if enabled else src.stop()
            self._show_source_status(
                src.source_id, *self.hub.get_source_status(src.source_id))
            self._update_enabled_list("enabled_sources", src.source_id, enabled)


    def _start_sync_server(self) -> None:
        """(Re-)start the peer sync HTTP server based on current config."""
        if self._sync_server:
            self._sync_server.stop()
            self._sync_server = None
        from ..builder import build_sync_server
        self._sync_server = build_sync_server(self._config, self.hub)

    def _show_first_run_warning(self) -> None:
        """Show a one-time beta warning on first ever start."""
        flag = self._config_path.parent / ".beta_warning_shown"
        if flag.exists():
            return
        from PyQt6.QtWidgets import QMessageBox
        dlg = QMessageBox(self)
        dlg.setWindowTitle("Beta-Software — Wichtiger Hinweis")
        dlg.setIcon(QMessageBox.Icon.Warning)
        dlg.setText(
            "<b>ADIF Hub befindet sich in der Beta-Phase.</b>"
        )
        dlg.setInformativeText(
            "Bitte erstelle <b>vor der ersten Verwendung</b> ein Backup "
            "deiner bestehenden Logbuch-Datenbank(en) "
            "(QLog, Log4OM, CQRLOG usw.).<br><br>"
            "ADIF Hub liest Logbücher grundsätzlich nur lesend aus — "
            "Schreibzugriffe erfolgen ausschließlich über explizit "
            "aktivierte Export-Funktionen. Dennoch wird ein Backup "
            "dringend empfohlen."
        )
        dlg.setStandardButtons(QMessageBox.StandardButton.Ok)
        dlg.exec()
        try:
            flag.touch()
        except OSError:
            pass

    def _on_sync_now(self) -> None:
        """Trigger a manual sync with the configured peer (runs in background thread)."""
        from PyQt6.QtWidgets import QMessageBox
        from ..sync.peer import PeerSyncClient, load_or_create_key
        sync_cfg = self._config.get("sync", {})
        host = sync_cfg.get("peer_host", "").strip()
        port = sync_cfg.get("peer_port", 7373)
        if not host:
            QMessageBox.warning(
                self, "Peer Sync",
                "Kein Peer konfiguriert.\n"
                "Bitte unter Datei → Konfigurieren… → Peer Sync den Peer-Host eintragen."
            )
            return

        key = load_or_create_key()
        client = PeerSyncClient(self.hub, key=key)

        def _run():
            try:
                sent, received = client.sync(host, port)
                self._bridge.sync_result.emit(
                    f"Sync mit {host}:{port} abgeschlossen — "
                    f"gesendet: {sent}, empfangen: {received}"
                )
            except Exception as exc:
                self._bridge.sync_result.emit(f"Sync fehlgeschlagen: {exc}")

        threading.Thread(target=_run, name="peer-sync-client", daemon=True).start()




    # ------------------------------------------------------------------
    # Update check
    # ------------------------------------------------------------------





    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.setVisible(not self.isVisible())

    # ------------------------------------------------------------------
    # Config persistence + live reload
    # ------------------------------------------------------------------

    def _update_enabled_list(self, key: str, item_id: str, enabled: bool) -> None:
        """Add or remove *item_id* from the ui.<key> enabled list and save."""
        ui = self._config.setdefault("ui", {})
        lst = ui.setdefault(key, [])
        if enabled:
            if item_id not in lst:
                lst.append(item_id)
        else:
            if item_id in lst:
                lst.remove(item_id)
        if key == "enabled_sources":
            self._start_hint.setVisible(not lst)
        self._save_config()

    def _save_config(self) -> None:
        from ..core import secrets

        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        # Split secrets into the OS keyring; write only the scrubbed dict to
        # disk.  When the keyring is unavailable, strip_and_persist returns
        # the cfg unchanged and we fall back to the plaintext YAML path.
        scrubbed, _ = secrets.strip_and_persist(self._config)
        with self._config_path.open("w", encoding="utf-8") as fh:
            yaml.dump(scrubbed, fh, default_flow_style=False,
                      allow_unicode=True)
        log.info("Config saved to %s", self._config_path)

    def _apply_config(self, cfg: dict) -> None:
        """Stop all current sources/outputs, rebuild from new config, start."""
        from ..builder import build_sources, build_outputs

        for src in self.sources:
            src.stop()
        # Detach the previous outputs, or every QSO would be handled twice.
        for old in self.outputs:
            try:
                self.hub.remove_output(old.handle)
            except ValueError:
                pass
            old.set_enabled(False)

        # Rebuild both panels
        for attr in ("_online_panel", "_status_panel", "_output_panel"):
            panel = getattr(self, attr)
            layout = panel.parent().layout()
            layout.removeWidget(panel)
            panel.deleteLater()
            setattr(self, attr, type(panel)())
            layout.addWidget(getattr(self, attr))

        self._errors.clear()
        self._error_btn.hide()
        self.sources = build_sources(cfg, self.hub)
        self.outputs = build_outputs(cfg, self.hub)
        self._add_to_panels(cfg.get("ui", {}))
        log.info("Sources reloaded: %s", [s.source_id for s in self.sources])
        log.info("Outputs reloaded: %s", [o.output_id for o in self.outputs])
        self._start_sync_server()

    # ------------------------------------------------------------------
    # Window behaviour
    # ------------------------------------------------------------------

    def closeEvent(self, event) -> None:
        """Closing the window quits the application."""
        if getattr(self, "_delete_running", False):
            from PyQt6.QtWidgets import QMessageBox
            if QMessageBox.question(
                    self, "Online löschen läuft",
                    "Es wird gerade gelöscht. Beim Beenden bleibt ein Teil online "
                    "gelöscht und alles lokal stehen.\n\nTrotzdem beenden?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self._shutdown()
        event.accept()

    def _shutdown(self) -> None:
        logging.getLogger().removeHandler(self._log_handler)
        self._log_drain_timer.stop()
        self._flush_timer.stop()
        if self._width_timer.isActive():   # resized just before quitting
            self._width_timer.stop()
            self._save_config()
        if self._sync_server:
            self._sync_server.stop()
        self.hub.remove_output(self._qso_callback)
        self._stop_filling()
        for source in self.sources:
            source.stop()
        self.hub.stop()
        QApplication.quit()
