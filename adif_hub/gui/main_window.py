"""Main PyQt6 window for the ADIF Hub."""

from __future__ import annotations

import html
import logging
from datetime import date
import re
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from PyQt6.QtCore import Qt, pyqtSignal, QObject, QTimer, QRectF, QSize, QEvent
from PyQt6.QtGui import QKeySequence, QShortcut, QAction, QActionGroup, QColor, QPalette, QPainter
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGroupBox, QTableWidget, QTableWidgetItem,
    QLabel, QStatusBar, QSplitter, QPushButton,
    QHeaderView, QAbstractItemView, QMenu,
    QSystemTrayIcon, QApplication,
    QDialog, QTreeWidget, QTreeWidgetItem, QDialogButtonBox,
    QListWidget, QListWidgetItem, QLineEdit,
    QButtonGroup, QRadioButton,
    QStyledItemDelegate, QStyleOptionViewItem, QStyle, QToolButton, QToolTip,
)

from ..core.adif_parser import AdifParser
from ..core import backup, online_delete, wavelog_v2
from ..core.hub import AdifHub, SourceStatus
from ..core import search
from ..core.qso import QSO, upload_key
from ..core.store import _source_tier
from . import theme
from .file_dialog import ask_path
from .qlog_overwrite_dialog import QlogOverwriteDialog
from .upload_queue_dialog import UploadQueueDialog
from .plain_errors import plain_error
from .status_widget import (
    SourceButton,
    OUTPUT_SERVICES, SOURCE_SERVICES, OnlinePanel, SourceStatusPanel)

if TYPE_CHECKING:
    from ..sources.base import BaseSource

log = logging.getLogger(__name__)

# QSL status fields that get traffic-light background colours
_QSL_STATUS_ATTRS = frozenset({
    "qsl_sent", "qsl_rcvd",
    "lotw_qsl_sent", "lotw_qsl_rcvd",
    "eqsl_qsl_sent", "eqsl_qsl_rcvd",
    "dcl_qsl_sent",  "dcl_qsl_rcvd",
    "wavelog_qso_upload_status",
    "clublog_qso_upload_status",
    "hrdlog_qso_upload_status",
    "qrzcom_qso_upload_status",
    "qrz_qsl_rcvd",
    "hamqth_qso_upload_status",
})

# ADIF QSL status value → (background, foreground), per design
_QSL_COLORS_DARK: dict[str, tuple] = {
    "Y": (QColor(60,  140,  60), QColor(255, 255, 255)),  # green  — confirmed
    "V": (QColor(20,   90,  20), QColor(255, 255, 255)),  # dark green — verified
    "R": (QColor(200, 150,   0), QColor(  0,   0,   0)),  # amber  — requested
    "N": (QColor( 90,  90,  90), QColor(210, 210, 210)),  # grey   — not sent/rcvd
    "I": (QColor(160,  40,  40), QColor(255, 255, 255)),  # red    — invalid
}
_QSL_COLORS_LIGHT: dict[str, tuple] = {       # clear fill, "N" stays quiet
    "Y": (QColor("#8fd28f"), QColor("#0b3d0b")),
    "V": (QColor("#5cb85c"), QColor("#062606")),
    "R": (QColor("#ffd24d"), QColor("#4a3500")),
    "N": (QColor("#f4f4f4"), QColor("#9a9a9a")),
    "I": (QColor("#f09090"), QColor("#4a0a0a")),
}


# Source label → (badge abbreviation, background colour hex)
_SOURCE_BADGE_MAP: dict[str, tuple[str, str]] = {
    "WSJT-X":      ("WX", "#1a7a2a"),  # tier-1 radio/modem
    "WSJT-X ADIF": ("WA", "#1a7a2a"),
    "MSHV":        ("MH", "#1a7a2a"),
    "MSHV ADIF":   ("MA", "#1a7a2a"),
    "FLdigi":      ("FL", "#1a6a3a"),
    "QLog":        ("QL", "#1a4a8a"),  # tier-2 logbook programs
    "Log4OM":      ("L4", "#1a4a8a"),
    "CQRLOG":      ("CQ", "#1a4a8a"),
    "LoTW":        ("LT", "#8a5a1a"),  # tier-3 online services
    "eQSL":        ("EQ", "#7a6a1a"),
    "QRZ.com":     ("QR", "#7a1a4a"),
    "Wavelog":     ("WL", "#1a6a7a"),
    "HamQTH":      ("HQ", "#4a3a7a"),
    "HRDLog":      ("HR", "#7a3a1a"),
    "Club Log":    ("CL", "#3a5a6a"),
}
_SOURCE_ORDER = {name: i for i, name in enumerate(_SOURCE_BADGE_MAP)}


def _sorted_sources(source: str) -> str:
    """Badges in the same order in every row, as in _SOURCE_BADGE_MAP.

    Radio software first, then logbooks, then online services; sources
    without a badge of their own (file imports) follow by name.
    """
    parts = (s.strip() for s in source.split("+") if s.strip())
    return "+".join(sorted(
        parts, key=lambda s: (_SOURCE_ORDER.get(s, len(_SOURCE_ORDER)), s)))


# Online services: badge → upload status field.  "Y" = uploaded, "M" = changed
# since the upload; either way the QSO is there.
_UPLOAD_FIELDS = {
    "LoTW":     "lotw_qsl_sent",
    "eQSL":     "eqsl_qsl_sent",
    "QRZ.com":  "qrzcom_qso_upload_status",
    "Wavelog":  "wavelog_qso_upload_status",
    "HamQTH":   "hamqth_qso_upload_status",
    "HRDLog":   "hrdlog_qso_upload_status",
    "Club Log": "clublog_qso_upload_status",
}
# Fetched from one's own logbook there, so the QSO is in it.  Not so for LoTW
# and eQSL: what they send is about the other station's upload.
_OWN_LOGBOOKS = {"QRZ.com", "Wavelog", "HamQTH"}


def _badge_sources(qso: QSO) -> str:
    """Where the QSO is stored — whether it is confirmed plays no role."""
    parts = {s.strip() for s in (qso._source or "").split("+") if s.strip()}
    held = {s for s in parts if s not in _UPLOAD_FIELDS or s in _OWN_LOGBOOKS}
    held |= {service for service, attr in _UPLOAD_FIELDS.items()
             if str(getattr(qso, attr, "")).upper() in ("Y", "M")}
    # LoTW only confirms what was uploaded
    if qso.lotw_qsl_rcvd.upper() in ("Y", "V"):
        held.add("LoTW")
    return _sorted_sources("+".join(held))


_BADGE_H        = 14   # badge height in pixels
_BADGE_PAD_X    = 4    # horizontal text padding inside badge
_BADGE_GAP      = 3    # gap between badges
_BADGE_MARGIN_X = 2    # left margin inside cell
_BADGE_RADIUS   = 3    # corner radius


# Free-text columns whose cut-off content is shown as a tooltip.
_TOOLTIP_ATTRS = {"name", "qth", "country", "comment"}


class _SourceBadgeDelegate(QStyledItemDelegate):
    """Paints coloured mini-badges for each contributing source in the Source column."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.source_col: int = -1  # updated by _rebuild_columns

    def paint(self, painter: QPainter, option, index) -> None:
        if index.column() != self.source_col or self.source_col < 0:
            super().paint(painter, option, index)
            return

        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        if not text:
            super().paint(painter, option, index)
            return

        # Draw standard Qt background (selection highlight, alternating rows, hover)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)

        parts = [s.strip() for s in text.split("+") if s.strip()]
        x = option.rect.left() + _BADGE_MARGIN_X
        cy = option.rect.top() + (option.rect.height() - _BADGE_H) // 2

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = painter.font()
        font.setPointSize(max(font.pointSize() - 2, 6))
        font.setBold(True)
        painter.setFont(font)
        fm = painter.fontMetrics()

        for part in parts:
            abbr, bg_hex = _SOURCE_BADGE_MAP.get(part, (part[:2].upper(), "#5a5a5a"))
            w = fm.horizontalAdvance(abbr) + _BADGE_PAD_X * 2
            rect = QRectF(x, cy, w, _BADGE_H)
            painter.setBrush(QColor(bg_hex))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, _BADGE_RADIUS, _BADGE_RADIUS)
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, abbr)
            x += w + _BADGE_GAP
            if x > option.rect.right() - _BADGE_MARGIN_X:
                break

        painter.restore()

    def helpEvent(self, event, view, option, index) -> bool:
        """Show the full text of a free-text cell that is cut off."""
        if event.type() == QEvent.Type.ToolTip and index.isValid():
            header = view.horizontalHeaderItem(index.column())
            if header.data(Qt.ItemDataRole.UserRole) in _TOOLTIP_ATTRS:
                text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
                # Not sizeHint(): it already wraps the text to the cell width.
                style = view.style()
                margin = style.pixelMetric(
                    QStyle.PixelMetric.PM_FocusFrameHMargin, None, view) + 1
                needed = view.fontMetrics().horizontalAdvance(text) + 2 * margin
                if text and needed > view.columnWidth(index.column()):
                    # <qt> wraps long comments; escape so "<" stays text.
                    QToolTip.showText(
                        event.globalPos(), f"<qt>{html.escape(text)}</qt>", view)
                else:
                    QToolTip.hideText()
                return True
        return super().helpEvent(event, view, option, index)

    def sizeHint(self, option, index) -> QSize:
        if index.column() != self.source_col or self.source_col < 0:
            return super().sizeHint(option, index)
        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        n = max(len([s for s in text.split("+") if s.strip()]), 1)
        return QSize(n * (34 + _BADGE_GAP) + _BADGE_MARGIN_X * 2, 20)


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


def _date_sort_key(qso: QSO) -> str:
    d = qso.qso_date.strftime("%Y%m%d") if qso.qso_date else "00000000"
    return d + (qso.time_on.strftime("%H%M%S") if qso.time_on else "000000")


class _DateTimeItem(QTableWidgetItem):
    """QTableWidgetItem for the Date column that sorts by date+time combined.

    The sort key is ``YYYYMMDDHHMMSS`` so that secondary sort by time_on
    is automatic whenever the user sorts by the Date column.
    """

    def __init__(self, text: str, sort_key: str) -> None:
        super().__init__(text)
        self._sort_key = sort_key

    def set_sort_key(self, sort_key: str) -> None:
        self._sort_key = sort_key

    def __lt__(self, other: "QTableWidgetItem") -> bool:  # type: ignore[override]
        if isinstance(other, _DateTimeItem):
            return self._sort_key < other._sort_key
        return self.text() < other.text()

_CONFIG_PATH = Path.home() / ".config" / "adif_hub" / "config.yaml"

# ---------------------------------------------------------------------------
# Column catalogue — all ADIF fields grouped by category.
# Each entry: (category_label, [(column_label, qso_attr), ...])
# ---------------------------------------------------------------------------
_COLUMN_CATEGORIES: list[tuple[str, list[tuple[str, str]]]] = [
    ("Core", [
        ("Datum",        "qso_date"),
        ("Zeit",         "time_on"),
        ("Ende",         "time_off"),
        ("Date Off",     "qso_date_off"),
        ("Rufzeichen",   "call"),
        ("Band",         "band"),
        ("Mode",         "mode"),
        ("Submode",      "submode"),
        ("Freq (MHz)",   "freq"),
        ("Freq RX",      "freq_rx"),
        ("Band RX",      "band_rx"),
        ("RST Sent",     "rst_sent"),
        ("RST Rcvd",     "rst_rcvd"),
    ]),
    ("DX Station", [
        ("Name",         "name"),
        ("QTH",          "qth"),
        ("Grid",         "gridsquare"),
        ("Grid Ext",     "gridsquare_ext"),
        ("Country",      "country"),
        ("DXCC",         "dxcc"),
        ("Continent",    "cont"),
        ("CQ Zone",      "cqz"),
        ("ITU Zone",     "ituz"),
        ("State",        "state"),
        ("County",       "cnty"),
        ("County Alt",   "cnty_alt"),
        ("Region",       "region"),
        ("ARRL Sect",    "arrl_sect"),
        ("VE Prov",      "ve_prov"),
        ("IOTA",         "iota"),
        ("IOTA Island",  "iota_island_id"),
        ("Pfx",          "pfx"),
        ("Lat",          "lat"),
        ("Lon",          "lon"),
        ("Altitude",     "altitude"),
        ("Distance",     "distance"),
        ("Age",          "age"),
        ("Address",      "address"),
        ("Email",        "email"),
        ("Web",          "web"),
    ]),
    ("My Station", [
        ("My Grid",      "my_gridsquare"),
        ("My Grid Ext",  "my_gridsquare_ext"),
        ("My City",      "my_city"),
        ("My County",    "my_cnty"),
        ("My Country",   "my_country"),
        ("My DXCC",      "my_dxcc"),
        ("My CQ Zone",   "my_cq_zone"),
        ("My ITU Zone",  "my_itu_zone"),
        ("My State",     "my_state"),
        ("My IOTA",      "my_iota"),
        ("My ARRL Sect", "my_arrl_sect"),
        ("My POTA",      "my_pota_ref"),
        ("My SOTA",      "my_sota_ref"),
        ("My WWFF",      "my_wwff_ref"),
        ("My SIG",       "my_sig"),
        ("My SIG Info",  "my_sig_info"),
        ("My Rig",       "my_rig"),
        ("My Name",      "my_name"),
        ("My Postal",    "my_postal_code"),
        ("My Street",    "my_street"),
        ("My Lat",       "my_lat"),
        ("My Lon",       "my_lon"),
        ("My Altitude",  "my_altitude"),
        ("My FISTS",     "my_fists"),
        ("My USACA",     "my_usaca_counties"),
        ("My VUCC",      "my_vucc_grids"),
    ]),
    ("Station Info", [
        ("Operator",     "operator"),
        ("Station Call", "station_callsign"),
        ("Owner Call",   "owner_callsign"),
        ("TX Power",     "tx_pwr"),
        ("RX Power",     "rx_pwr"),
        ("Rig",          "rig"),
        ("Ant Path",     "ant_path"),
        ("Ant Az",       "ant_az"),
        ("Ant El",       "ant_el"),
    ]),
    ("QSL", [
        ("QSL Sent",     "qsl_sent"),
        ("QSL Rcvd",     "qsl_rcvd"),
        ("QSL Via",      "qsl_via"),
        ("QSL Sent Via", "qsl_sent_via"),
        ("QSL Rcvd Via", "qsl_rcvd_via"),
        ("QSL S-Date",   "qsl_sdate"),
        ("QSL R-Date",   "qsl_rdate"),
        ("QSL Msg",      "qslmsg"),
        ("QSL Msg Rcvd", "qslmsg_rcvd"),
        ("LoTW Sent",    "lotw_qsl_sent"),
        ("LoTW Rcvd",    "lotw_qsl_rcvd"),
        ("LoTW S-Date",  "lotw_qslsdate"),
        ("LoTW R-Date",  "lotw_qslrdate"),
        ("eQSL Sent",    "eqsl_qsl_sent"),
        ("eQSL Rcvd",    "eqsl_qsl_rcvd"),
        ("eQSL S-Date",  "eqsl_qslsdate"),
        ("eQSL R-Date",  "eqsl_qslrdate"),
        ("eQSL AG",      "eqsl_ag"),
        ("DCL Sent",     "dcl_qsl_sent"),
        ("DCL Rcvd",     "dcl_qsl_rcvd"),
        ("DCL S-Date",   "dcl_qslsdate"),
        ("DCL R-Date",   "dcl_qslrdate"),
        ("QRZ.com Rcvd", "qrz_qsl_rcvd"),
    ]),
    ("Upload Status", [
        ("ClubLog",          "clublog_qso_upload_status"),
        ("ClubLog Date",     "clublog_qso_upload_date"),
        ("HRDLog",           "hrdlog_qso_upload_status"),
        ("HRDLog Date",      "hrdlog_qso_upload_date"),
        ("QRZ.com Up",       "qrzcom_qso_upload_status"),
        ("QRZ.com Up-Date",  "qrzcom_qso_upload_date"),
        ("QRZ.com Down",     "qrzcom_qso_download_status"),
        ("QRZ.com Dl-Date",  "qrzcom_qso_download_date"),
        ("HamQTH",           "hamqth_qso_upload_status"),
        ("HamQTH Date",      "hamqth_qso_upload_date"),
        ("Wavelog",          "wavelog_qso_upload_status"),
    ]),
    ("Awards", [
        ("SOTA",              "sota_ref"),
        ("WWFF",              "wwff_ref"),
        ("POTA",              "pota_ref"),
        ("SIG",               "sig"),
        ("SIG Info",          "sig_info"),
        ("DARC DOK",          "darc_dok"),
        ("FISTS",             "fists"),
        ("FISTS CC",          "fists_cc"),
        ("SKCC",              "skcc"),
        ("10-10",             "ten_ten"),
        ("UKSMG",             "uksmg"),
        ("USACA",             "usaca_counties"),
        ("VUCC Grids",        "vucc_grids"),
        ("Credit Submitted",  "credit_submitted"),
        ("Credit Granted",    "credit_granted"),
        ("Award Submitted",   "award_submitted"),
        ("Award Granted",     "award_granted"),
    ]),
    ("Propagation", [
        ("Prop Mode",    "prop_mode"),
        ("Sat Name",     "sat_name"),
        ("Sat Mode",     "sat_mode"),
        ("MS Shower",    "ms_shower"),
        ("Max Bursts",   "max_bursts"),
        ("Nr Bursts",    "nr_bursts"),
        ("Nr Pings",     "nr_pings"),
    ]),
    ("Contest", [
        ("Contest ID",   "contest_id"),
        ("SRX",          "srx"),
        ("STX",          "stx"),
        ("SRX String",   "srx_string"),
        ("STX String",   "stx_string"),
        ("Check",        "check"),
        ("Precedence",   "precedence"),
        ("Class",        "class_"),
    ]),
    ("Space Weather", [
        ("A-Index",      "a_index"),
        ("K-Index",      "k_index"),
        ("SFI",          "sfi"),
    ]),
    ("Logging", [
        ("Comment",      "comment"),
        ("Notes",        "notes"),
        ("QSO Complete", "qso_complete"),
        ("QSO Random",   "qso_random"),
        ("SWL",          "swl"),
        ("Silent Key",   "silent_key"),
        ("Eq Call",      "eq_call"),
        ("Contacted Op", "contacted_op"),
        ("Guest Op",     "guest_op"),
    ]),
    ("Meta", [
        ("Source",       "_source"),
        ("LoTW Grid",    "app_lotw_mygrid"),
    ]),
]

# Flat lookup: attr -> display label
_ATTR_TO_LABEL: dict[str, str] = {
    attr: label
    for _, cols in _COLUMN_CATEGORIES
    for label, attr in cols
}

# Default columns shown on first start (attrs in order)
_DEFAULT_VISIBLE_ATTRS: list[str] = [
    "qso_date", "time_on", "call", "band", "mode", "freq",
    "rst_sent", "rst_rcvd", "gridsquare", "name", "country",
    "dxcc", "cqz", "ituz", "state", "qth", "iota",
    "sota_ref", "wwff_ref", "pota_ref", "comment", "_source",
]

# Preferred pixel widths per attr (everything else gets 100 px)
# Header abbreviations for the narrow status columns; the full name is the tooltip.
_SHORT_LABELS: dict[str, str] = {
    "cqz": "CQ",            "ituz": "ITU",
    "qsl_sent": "QSS",      "qsl_rcvd": "QSR",
    "lotw_qsl_sent": "LoS", "lotw_qsl_rcvd": "LoR",
    "eqsl_qsl_sent": "eQS", "eqsl_qsl_rcvd": "eQR",
    "dcl_qsl_sent": "DCS",  "dcl_qsl_rcvd": "DCR",
    "clublog_qso_upload_status": "CL",
    "hrdlog_qso_upload_status": "HRD",
    "qrzcom_qso_upload_status": "QRZS",
    "qrz_qsl_rcvd": "QRZR",
    "qrzcom_qso_download_status": "QRZd",
    "hamqth_qso_upload_status": "HQTH",
    "wavelog_qso_upload_status": "WL",
}

_COLUMN_LABELS = {attr: label for _, cols in _COLUMN_CATEGORIES
                  for label, attr in cols}

_COL_WIDTHS: dict[str, int] = {
    "qso_date": 90,  "qso_date_off": 90,
    "time_on": 75,   "time_off": 75,
    "band": 55,      "band_rx": 55,
    "mode": 60,      "submode": 60,
    "cqz": 45,       "ituz": 45,
    "dxcc": 55,      "cont": 45,
    "freq": 75,      "freq_rx": 75,
    "rst_sent": 65,  "rst_rcvd": 65,
    "call": 85,
    "gridsquare": 75,    "gridsquare_ext": 80,
    "my_gridsquare": 75, "my_gridsquare_ext": 80,
    "qsl_sent": 65,      "qsl_rcvd": 65,
    "qsl_sdate": 80,     "qsl_rdate": 80,
    "lotw_qsl_sent": 75, "lotw_qsl_rcvd": 75,
    "lotw_qslsdate": 80, "lotw_qslrdate": 80,
    "eqsl_qsl_sent": 75, "eqsl_qsl_rcvd": 75,
    "eqsl_qslsdate": 80, "eqsl_qslrdate": 80,
    "dcl_qsl_sent": 65,  "dcl_qsl_rcvd": 65,
    "dcl_qslsdate": 80,  "dcl_qslrdate": 80,
    "clublog_qso_upload_status": 70,
    "clublog_qso_upload_date": 80,
    "hrdlog_qso_upload_status": 65,
    "hrdlog_qso_upload_date": 80,
    "qrzcom_qso_upload_status": 70,
    "qrzcom_qso_upload_date": 80,
    "qrzcom_qso_download_status": 80,
    "qrzcom_qso_download_date": 80,
    "hamqth_qso_upload_status": 65,
    "hamqth_qso_upload_date": 80,
    "wavelog_qso_upload_status": 65,
    "tx_pwr": 65,   "rx_pwr": 65,
    "srx": 45,      "stx": 45,
    "a_index": 55,  "k_index": 55,  "sfi": 45,
    "_source": 120,
    **dict.fromkeys(_SHORT_LABELS, 40),   # overrides the entries above
}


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

class ColumnPickerDialog(QDialog):
    """Tree-based dialog for selecting which QSO columns appear in the table."""

    def __init__(self, active_attrs: list[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Spalten auswählen")
        self.setMinimumSize(380, 560)
        self._active_set = set(active_attrs)

        layout = QVBoxLayout(self)

        self._tree = QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.setColumnCount(1)

        for cat_label, cols in _COLUMN_CATEGORIES:
            cat_item = QTreeWidgetItem([cat_label])
            cat_item.setFlags(
                cat_item.flags() | Qt.ItemFlag.ItemIsAutoTristate
            )
            font = cat_item.font(0)
            font.setBold(True)
            cat_item.setFont(0, font)
            for col_label, attr in cols:
                child = QTreeWidgetItem([col_label])
                child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                child.setCheckState(
                    0,
                    Qt.CheckState.Checked if attr in self._active_set
                    else Qt.CheckState.Unchecked,
                )
                child.setData(0, Qt.ItemDataRole.UserRole, attr)
                cat_item.addChild(child)
            self._tree.addTopLevelItem(cat_item)

        self._tree.expandAll()
        layout.addWidget(self._tree)

        btn_row = QHBoxLayout()
        for label, slot in [
            ("Alle",      self._check_all),
            ("Keine",     self._check_none),
            ("Standard",  self._check_defaults),
        ]:
            b = QPushButton(label)
            b.clicked.connect(slot)
            btn_row.addWidget(b)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        bbox = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel
        )
        bbox.accepted.connect(self.accept)
        bbox.rejected.connect(self.reject)
        layout.addWidget(bbox)

    # ------------------------------------------------------------------

    def _set_all_checks(self, state: Qt.CheckState) -> None:
        for i in range(self._tree.topLevelItemCount()):
            cat = self._tree.topLevelItem(i)
            for j in range(cat.childCount()):
                cat.child(j).setCheckState(0, state)

    def _check_all(self) -> None:
        self._set_all_checks(Qt.CheckState.Checked)

    def _check_none(self) -> None:
        self._set_all_checks(Qt.CheckState.Unchecked)

    def _check_defaults(self) -> None:
        defaults = set(_DEFAULT_VISIBLE_ATTRS)
        for i in range(self._tree.topLevelItemCount()):
            cat = self._tree.topLevelItem(i)
            for j in range(cat.childCount()):
                child = cat.child(j)
                attr = child.data(0, Qt.ItemDataRole.UserRole)
                child.setCheckState(
                    0,
                    Qt.CheckState.Checked if attr in defaults
                    else Qt.CheckState.Unchecked,
                )

    def selected_attrs(self) -> list[str]:
        """Return checked attrs in category order."""
        result: list[str] = []
        for i in range(self._tree.topLevelItemCount()):
            cat = self._tree.topLevelItem(i)
            for j in range(cat.childCount()):
                child = cat.child(j)
                if child.checkState(0) == Qt.CheckState.Checked:
                    result.append(child.data(0, Qt.ItemDataRole.UserRole))
        return result


# ---------------------------------------------------------------------------
# Merge dialog
# ---------------------------------------------------------------------------

class MergeDialog(QDialog):
    """Side-by-side dialog for manually merging two QSO rows.

    The user picks:
      1. Which row is the *keeper* (the other is deleted).
      2. For each field that differs between the two QSOs: which value to keep.

    Key/identity fields (call, band, mode, date, time) are always taken from
    the keeper and cannot be overridden to avoid breaking the store key lookup.
    """

    # Fields that form the store dedup key — locked to the keeper.
    _KEY_FIELDS = frozenset({"call", "band", "qso_date", "time_on", "mode"})

    def __init__(self, qso_a: QSO, qso_b: QSO, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("QSOs zusammenführen")
        self.setMinimumSize(740, 560)
        self.resize(900, 660)

        self._qso_a = qso_a
        self._qso_b = qso_b
        # fname → QButtonGroup (button id 0 = A, 1 = B)
        self._groups: dict[str, QButtonGroup] = {}

        layout = QVBoxLayout(self)

        # --- Keeper choice --------------------------------------------------
        id_a = self._qso_label(qso_a, "A")
        id_b = self._qso_label(qso_b, "B")

        keeper_box = QGroupBox("Welchen Datensatz behalten? (Der andere wird gelöscht)")
        keeper_row = QHBoxLayout(keeper_box)
        self._rb_keep_a = QRadioButton(id_a)
        self._rb_keep_a.setChecked(True)
        self._rb_keep_b = QRadioButton(id_b)
        self._keep_group = QButtonGroup(self)
        self._keep_group.addButton(self._rb_keep_a, 0)
        self._keep_group.addButton(self._rb_keep_b, 1)
        keeper_row.addWidget(self._rb_keep_a)
        keeper_row.addWidget(self._rb_keep_b)
        layout.addWidget(keeper_box)

        if qso_a.call.upper() != qso_b.call.upper():
            warning = QLabel(
                f"⚠ Verschiedene Rufzeichen ({qso_a.call} und {qso_b.call}): "
                "Das sind vermutlich zwei verschiedene Kontakte.")
            warning.setStyleSheet("color:#ff8800; font-weight:bold;")
            layout.addWidget(warning)

        layout.addWidget(QLabel(
            "Grau hinterlegte Zeilen sind Schlüsselfelder (immer aus dem behaltenen Datensatz).\n"
            "Bei abweichenden Werten die gewünschte Seite per Radio-Button wählen."
        ))

        # --- Field table ----------------------------------------------------
        fields = self._collect_fields()

        tbl = QTableWidget(len(fields), 3)
        tbl.setHorizontalHeaderLabels(["Feld", id_a, id_b])
        hdr = tbl.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        tbl.verticalHeader().setVisible(False)
        tbl.setAlternatingRowColors(True)

        dim = QColor(128, 128, 128)
        key_bg = QColor(60, 60, 80)

        for r, (fname, label, va, vb) in enumerate(fields):
            name_item = QTableWidgetItem(label)
            tbl.setItem(r, 0, name_item)

            if fname in self._KEY_FIELDS:
                # Locked — shown but not selectable
                for item, val in [(name_item, None),
                                  (QTableWidgetItem(va), va),
                                  (QTableWidgetItem(vb), vb)]:
                    item.setBackground(key_bg)
                    item.setForeground(dim)
                    item.setToolTip("Schlüsselfeld — aus dem behaltenen Datensatz")
                tbl.setItem(r, 1, QTableWidgetItem(va))
                tbl.setItem(r, 2, QTableWidgetItem(vb))
                for col in range(3):
                    it = tbl.item(r, col)
                    if it:
                        it.setBackground(key_bg)
                        it.setForeground(dim)
                        it.setToolTip("Schlüsselfeld — aus dem behaltenen Datensatz")

            elif va == vb:
                # Same value — no choice needed
                item_a = QTableWidgetItem(va or "—")
                item_b = QTableWidgetItem("(gleich)")
                item_a.setForeground(dim)
                item_b.setForeground(dim)
                tbl.setItem(r, 1, item_a)
                tbl.setItem(r, 2, item_b)

            else:
                # Different values — radio buttons
                grp = QButtonGroup(self)
                rb_a = QRadioButton(va if va else "—")
                rb_b = QRadioButton(vb if vb else "—")
                grp.addButton(rb_a, 0)
                grp.addButton(rb_b, 1)
                # Default: prefer non-empty; if both non-empty default to A
                if not va and vb:
                    rb_b.setChecked(True)
                else:
                    rb_a.setChecked(True)
                tbl.setCellWidget(r, 1, self._wrap_radio(rb_a))
                tbl.setCellWidget(r, 2, self._wrap_radio(rb_b))
                self._groups[fname] = grp

        tbl.resizeRowsToContents()
        layout.addWidget(tbl)

        # --- OK / Cancel ----------------------------------------------------
        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _wrap_radio(rb: QRadioButton) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.addWidget(rb)
        lay.addStretch()
        return w

    @staticmethod
    def _qso_label(qso: QSO, letter: str) -> str:
        date_str = qso.qso_date.strftime("%Y-%m-%d") if qso.qso_date else "?"
        time_str = qso.time_on.strftime("%H:%M") if qso.time_on else "?"
        return (f"QSO {letter}:  {qso.call or '?'}  "
                f"{date_str} {time_str}  {qso.band or '?'}  {qso.mode or '?'}")

    def _collect_fields(self) -> list[tuple[str, str, str, str]]:
        """Return [(fname, display_label, val_a, val_b)] for all relevant fields."""
        from dataclasses import fields as dc_fields

        def _fmt(val) -> str:
            if val is None or val == "":
                return ""
            if hasattr(val, "strftime"):
                if hasattr(val, "hour"):
                    return val.strftime("%H:%M:%S")
                return val.strftime("%Y-%m-%d")
            if isinstance(val, float):
                return f"{val:.4f}"
            return str(val)

        result: list[tuple[str, str, str, str]] = []

        for f in dc_fields(self._qso_a):
            if f.name.startswith("_") or f.name == "extra":
                continue
            va = _fmt(getattr(self._qso_a, f.name))
            vb = _fmt(getattr(self._qso_b, f.name))
            if va or vb:
                label = _COLUMN_LABELS.get(f.name, f.name.replace("_", " "))
                result.append((f.name, label, va, vb))

        # Extra (non-standard) fields from either QSO
        for k in sorted(set(self._qso_a.extra) | set(self._qso_b.extra)):
            va = self._qso_a.extra.get(k, "")
            vb = self._qso_b.extra.get(k, "")
            if va or vb:
                result.append((f"extra:{k}", f"{k} (extra)", va, vb))

        return result

    def result_choices(self) -> tuple[str, dict[str, str]]:
        """Return (keeper: 'a'|'b', {fname: 'a'|'b'}) for user-selectable fields."""
        keeper = "a" if self._keep_group.checkedId() == 0 else "b"
        choices = {
            fname: ("a" if grp.checkedId() == 0 else "b")
            for fname, grp in self._groups.items()
        }
        return keeper, choices


# ---------------------------------------------------------------------------
# Log viewer
# ---------------------------------------------------------------------------

_LOG_COLORS = {
    logging.DEBUG:    "#888888",
    logging.INFO:     "#cccccc",
    logging.WARNING:  "#ffaa00",
    logging.ERROR:    "#ff5555",
    logging.CRITICAL: "#ff2222",
}
_LOG_MAX_LINES = 2000   # lines kept in the rolling buffer


def _hilfe_path() -> Path | None:
    """Locate HILFE.md in dev tree and PyInstaller bundles."""
    import sys as _sys
    if hasattr(_sys, "_MEIPASS"):          # PyInstaller extraction dir
        p = Path(_sys._MEIPASS) / "HILFE.md"
        if p.exists():
            return p
    # Development: this file lives at adif_hub/gui/main_window.py
    p = Path(__file__).resolve().parent.parent.parent / "HILFE.md"
    if p.exists():
        return p
    return None


def _md_to_html(md: str) -> str:
    """Convert the Markdown subset used in HILFE.md to styled HTML."""
    import re
    import html as _h

    def esc(t: str) -> str:
        return _h.escape(t, quote=False)

    def inline(t: str) -> str:
        t = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', t)
        t = re.sub(r'`([^`]+)`',
                   r'<code style="background:#2d2d2d;padding:1px 4px;'
                   r'border-radius:3px;font-family:monospace;">\1</code>', t)
        t = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', r'<a href="\2">\1</a>', t)
        return t

    lines = md.splitlines()
    out: list[str] = []
    i = 0
    list_stack: list[str] = []

    def close_lists() -> None:
        while list_stack:
            out.append(f'</{list_stack.pop()}>')

    while i < len(lines):
        line = lines[i]

        # Fenced code block
        if line.startswith('```'):
            close_lists()
            code_lines: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].startswith('```'):
                code_lines.append(esc(lines[i]))
                i += 1
            i += 1
            out.append(
                '<pre style="background:#2d2d2d;color:#e0e0e0;padding:10px 14px;'
                'border-radius:4px;overflow-x:auto;font-family:monospace;'
                'font-size:12px;margin:6px 0;">'
                '<code>' + '\n'.join(code_lines) + '</code></pre>'
            )
            continue

        # Horizontal rule
        if re.match(r'^-{3,}\s*$', line) or re.match(r'^={3,}\s*$', line):
            close_lists()
            out.append('<hr style="border:none;border-top:1px solid #444;margin:10px 0;">')
            i += 1
            continue

        # Blockquote
        if line.startswith('>'):
            close_lists()
            content = line[1:].strip()
            out.append(
                '<blockquote style="border-left:4px solid #555;margin:6px 0;'
                'padding:4px 12px;color:#aaa;">'
                + inline(esc(content)) + '</blockquote>'
            )
            i += 1
            continue

        # ATX header
        m = re.match(r'^(#{1,4})\s+(.+?)(?:\s+#+)?$', line)
        if m:
            close_lists()
            level = len(m.group(1))
            text = m.group(2)
            anchor = re.sub(r'[\s]+', '-', re.sub(r'[^\w\s-]', '', text.lower()).strip())
            sizes = {1: '1.5em', 2: '1.25em', 3: '1.05em', 4: '1.0em'}
            margins = {1: '18px 0 6px', 2: '14px 0 5px', 3: '10px 0 3px', 4: '8px 0 2px'}
            border = 'border-bottom:1px solid #3a3a3a;padding-bottom:3px;' if level <= 2 else ''
            out.append(
                f'<h{level} id="{anchor}" style="font-size:{sizes[level]};'
                f'color:#d4d4d4;margin:{margins[level]};{border}">'
                f'{inline(esc(text))}</h{level}>'
            )
            i += 1
            continue

        # GFM table (look-ahead: next line is a separator)
        if '|' in line and i + 1 < len(lines) and re.match(r'^[\s|:\-]+$', lines[i + 1]):
            close_lists()
            headers = [c.strip() for c in line.strip().strip('|').split('|')]
            out.append(
                '<table style="border-collapse:collapse;width:100%;'
                'margin:8px 0;font-size:12px;">'
                '<thead><tr>'
            )
            for h in headers:
                out.append(
                    f'<th style="border:1px solid #444;padding:4px 10px;'
                    f'text-align:left;background:#2a2a2a;color:#ccc;">'
                    f'{inline(esc(h))}</th>'
                )
            out.append('</tr></thead><tbody>')
            i += 2
            while i < len(lines) and '|' in lines[i] and lines[i].strip():
                cells = [c.strip() for c in lines[i].strip().strip('|').split('|')]
                bg = '#1e1e1e' if (i % 2 == 0) else '#232323'
                out.append('<tr>')
                for c in cells:
                    out.append(
                        f'<td style="border:1px solid #444;padding:3px 10px;'
                        f'background:{bg};">{inline(esc(c))}</td>'
                    )
                out.append('</tr>')
                i += 1
            out.append('</tbody></table>')
            continue

        # Unordered list
        m = re.match(r'^\s*[-*+]\s+(.+)$', line)
        if m:
            if not list_stack or list_stack[-1] != 'ul':
                if list_stack:
                    out.append(f'</{list_stack.pop()}>')
                out.append('<ul style="margin:4px 0;padding-left:1.6em;">')
                list_stack.append('ul')
            out.append(f'<li style="margin:2px 0;">{inline(esc(m.group(1)))}</li>')
            i += 1
            continue

        # Ordered list
        m = re.match(r'^\s*\d+[.)]\s+(.+)$', line)
        if m:
            if not list_stack or list_stack[-1] != 'ol':
                if list_stack:
                    out.append(f'</{list_stack.pop()}>')
                out.append('<ol style="margin:4px 0;padding-left:1.6em;">')
                list_stack.append('ol')
            out.append(f'<li style="margin:2px 0;">{inline(esc(m.group(1)))}</li>')
            i += 1
            continue

        # Empty line
        if not line.strip():
            close_lists()
            i += 1
            continue

        # Paragraph
        close_lists()
        out.append(f'<p style="margin:2px 0;">{inline(esc(line))}</p>')
        i += 1

    close_lists()
    return '\n'.join(out)


class HelpViewerDialog(QDialog):
    """Non-modal, scrollable help viewer for HILFE.md."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ADIF Hub — Bedienungsanleitung")
        self.setMinimumSize(820, 600)
        self.resize(980, 720)
        self.setWindowFlags(
            Qt.WindowType.Window |
            Qt.WindowType.WindowMinimizeButtonHint |
            Qt.WindowType.WindowCloseButtonHint
        )

        from PyQt6.QtWidgets import QTextBrowser
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._browser = QTextBrowser()
        self._browser.setOpenExternalLinks(True)
        self._browser.setStyleSheet(
            "QTextBrowser { background:#1e1e1e; color:#d4d4d4; "
            "font-family: sans-serif; font-size: 13px; "
            "padding: 16px; border: none; }"
        )
        layout.addWidget(self._browser)

        md_path = _hilfe_path()
        if md_path:
            try:
                md = md_path.read_text(encoding="utf-8", errors="replace")
                html_body = _md_to_html(md)
                self._browser.setHtml(
                    '<html><head><style>'
                    'body{background:#1e1e1e;color:#d4d4d4;font-family:sans-serif;'
                    'font-size:13px;line-height:1.5;}'
                    'a{color:#4a9eff;}'
                    'code{font-family:monospace;}'
                    '</style></head><body>'
                    + html_body +
                    '</body></html>'
                )
            except OSError as exc:
                self._browser.setPlainText(
                    f"Hilfedatei konnte nicht geladen werden:\n{exc}"
                )
        else:
            self._browser.setPlainText("Hilfedatei (HILFE.md) nicht gefunden.")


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
    delete_progress        = pyqtSignal(str, int, int)      # (verb, done, total)
    delete_planned         = pyqtSignal(object, object, object)  # (qsos, services, items)
    delete_done            = pyqtSignal(object, int, object, str)  # (qsos, done, errors, file)


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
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
        self._qso_count = 0
        self._pending: list[QSO] = []   # batch buffer for history imports
        self._all_qsos: list[QSO] = []  # full list mirroring table rows
        # The first cell of each row, by (call,band,mode,date,time) and by db id.
        # Items, not row numbers: rows move whenever the table sorts.
        self._row_by_key: dict[tuple, QTableWidgetItem] = {}
        self._row_by_id: dict[int, QTableWidgetItem] = {}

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
        """Alternating row colour that is visible in light and dark."""
        # from the application: the table's own palette is the previous theme
        palette = QPalette(QApplication.palette())
        base = palette.color(QPalette.ColorRole.Base)
        palette.setColor(QPalette.ColorRole.AlternateBase,
                         base.lighter(130) if base.lightness() < 128
                         else base.darker(103))
        self._table.setPalette(palette)

    def _recolor_qsl_cells(self) -> None:
        for column, (_, attr) in enumerate(self._active_cols):
            if attr not in _QSL_STATUS_ATTRS:
                continue
            for row in range(self._table.rowCount()):
                item = self._table.item(row, column)
                if item is not None:
                    self._apply_qsl_color(item, attr, item.text())

    def _set_theme(self, name: str) -> None:
        theme.apply(name)
        self._shade_table_rows()
        self._recolor_qsl_cells()
        for button in self.findChildren(SourceButton):
            button.restyle()
        self._config.setdefault("ui", {})["theme"] = name
        self._save_config()

    @staticmethod
    def _qso_key(qso: QSO) -> tuple:
        """Stable dedup key matching the store's duplicate logic."""
        return (
            (qso.call or "").upper(),
            (qso.band or "").upper(),
            (qso.mode or "").upper(),
            str(qso.qso_date),
            # The store keeps whole seconds, so fractions must not count.
            str(qso.time_on)[:8],
        )

    @staticmethod
    def _attrs_to_cols(attrs: list[str]) -> list[tuple[str, str]]:
        """Convert a list of attr names to (label, attr) pairs."""
        return [(_ATTR_TO_LABEL.get(a, a), a) for a in attrs]

    @staticmethod
    def _apply_qsl_color(item: QTableWidgetItem, attr: str, text: str) -> None:
        """Apply traffic-light background to QSL status cells."""
        if attr in _SHORT_LABELS:
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if attr not in _QSL_STATUS_ATTRS:
            return
        dark = QApplication.palette().color(QPalette.ColorRole.Base).lightness() < 128
        palette = _QSL_COLORS_DARK if dark else _QSL_COLORS_LIGHT
        colors = palette.get(text.strip().upper())
        if colors:
            item.setBackground(colors[0])
            item.setForeground(colors[1])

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

        def _box(title: str, panel: QWidget) -> None:
            box = QGroupBox(title)
            inner = QVBoxLayout(box)
            inner.setContentsMargins(4, 4, 4, 4)
            inner.addWidget(panel)
            self._left_layout.addWidget(box)

        self._online_panel = OnlinePanel()
        self._status_panel = SourceStatusPanel()
        self._output_panel = SourceStatusPanel()
        _box("Lokale Quellen", self._status_panel)
        _box("Lokale Ausgaben", self._output_panel)
        _box("Online-Dienste  (↓ abrufen, ↑ hochladen)", self._online_panel)

        self._left_layout.addStretch()
        left.setFixedWidth(300)
        splitter.addWidget(left)

        # Right: QSO table
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)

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
        filter_btn = QToolButton()
        filter_btn.setText("Filter…")
        filter_btn.setToolTip("Zeitraum, Band, Mode, Land, Quelle (Strg+Umschalt+F)")
        filter_btn.clicked.connect(self._on_filter_dialog)
        search_row.addWidget(filter_btn)
        right_layout.addLayout(search_row)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self._apply_search_filter)
        self._search_text = ""
        self._only_unconfirmed = False

        self._table = QTableWidget(0, len(self._active_cols))
        self._set_header_labels()
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.itemDoubleClicked.connect(self._on_show_card)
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
        self._table.horizontalHeader().sortIndicatorChanged.connect(
            lambda _col, _order: self._rebuild_row_by_key())
        self._apply_column_widths()
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
        self._shade_table_rows()
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_table_context_menu)
        self._apply_default_sort()
        # Sorting is held off while rows are updated, then applied once.
        self._resort_timer = QTimer(self)
        self._resort_timer.setSingleShot(True)
        self._resort_timer.setInterval(200)
        self._resort_timer.timeout.connect(self._resort)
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

        # Timer that hides the progress bar a few seconds after loading completes
        # so the "✓ Bereit" state stays visible long enough to read.
        self._load_hide_timer = QTimer(self)
        self._load_hide_timer.setSingleShot(True)
        self._load_hide_timer.setInterval(10_000)
        self._load_hide_timer.timeout.connect(self._load_progress.hide)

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
        text = self._table.horizontalHeaderItem(col).text()
        width = header.fontMetrics().horizontalAdvance(text) + 14
        if header.sortIndicatorSection() == col:
            width += 18
        return width

    def _set_header_labels(self) -> None:
        for col, (label, attr) in enumerate(self._active_cols):
            item = QTableWidgetItem(_SHORT_LABELS.get(attr, label))
            item.setToolTip(label)
            item.setData(Qt.ItemDataRole.UserRole, attr)
            self._table.setHorizontalHeaderItem(col, item)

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

    def _rebuild_row_by_key(self) -> None:
        """Rebuild the row maps after rows were added or removed.

        Also keeps _all_qsos in sync with visual order so that
        _rebuild_columns() repopulates from correct data.
        """
        self._row_by_key.clear()
        self._row_by_id.clear()
        new_all: list = []
        for r in range(self._table.rowCount()):
            item = self._table.item(r, 0)
            if item:
                qso = item.data(Qt.ItemDataRole.UserRole)
                if qso:
                    self._register_row(item, qso)
                    new_all.append(qso)
        self._all_qsos = new_all

    def _register_row(self, item: QTableWidgetItem, qso: QSO) -> None:
        self._row_by_key[self._qso_key(qso)] = item
        if qso._db_id is not None:
            self._row_by_id[qso._db_id] = item

    def _find_row(self, qso: QSO) -> QTableWidgetItem | None:
        """The row showing *qso*, even if a merge changed its call or mode."""
        if qso._db_id is not None and qso._db_id in self._row_by_id:
            return self._row_by_id[qso._db_id]
        item = self._row_by_key.get(self._qso_key(qso))
        if item is not None and qso._db_id is not None:
            shown = item.data(Qt.ItemDataRole.UserRole)
            if shown._db_id is not None:
                return None      # another record that looks the same
        return item

    def _resort(self) -> None:
        self._table.setSortingEnabled(True)

    # ------------------------------------------------------------------
    # Search / filter
    # ------------------------------------------------------------------

    def _focus_search(self) -> None:
        self._search_box.setFocus()
        self._search_box.selectAll()

    def _on_search_changed(self, text: str) -> None:
        self._search_text = text.strip()
        self._search_timer.start()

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
        total = self._table.rowCount()
        visible = 0
        self._table.setUpdatesEnabled(False)
        for row in range(total):
            show = True
            if terms or self._only_unconfirmed:
                first = self._table.item(row, 0)
                qso = first.data(Qt.ItemDataRole.UserRole) if first else None
                show = qso is not None and not (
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
            self._count_label.setText(f"{self._qso_count} QSOs")
        hints = search.problems(self._search_text)
        if terms and not visible and not hints:
            hints = ["Nichts gefunden"]
        if hints:
            self._count_label.setText(
                f"{self._count_label.text()} – {hints[0]}")

    def _on_filter_dialog(self) -> None:
        from .filter_dialog import FilterDialog

        qsos = []
        for row in range(self._table.rowCount()):
            item = self._table.item(row, 0)
            if item:
                qsos.append(item.data(Qt.ItemDataRole.UserRole))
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

    def _show_sidebar(self, visible: bool) -> None:
        self._sidebar.setVisible(visible)
        self._sidebar_btn.setText("◀" if visible else "▶")

    def _on_toggle_sidebar(self, visible: bool) -> None:
        self._show_sidebar(visible)
        self._config.setdefault("ui", {})["sidebar_visible"] = visible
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
        unconfirmed_action = QAction("Nur ohne &Bestätigung", self)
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
        restore_action = QAction("Gelöschte QSOs &wiederherstellen…", self)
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
        self._bridge.wavelog_planned.connect(self._on_wavelog_planned)
        self._bridge.wavelog_progress.connect(self._on_wavelog_progress)
        self._bridge.wavelog_applied.connect(self._on_wavelog_applied)
        self._delete_busy = self._delete_running = False
        self._delete_search = None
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
                    on_export=getattr(output, "write_now", None),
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
        stored_keys = {self._qso_key(q) for q in stored}
        stored_ids = {q._db_id for q in stored}
        early_ids = {q._db_id: q for q in self._early.values()
                     if q._db_id is not None}
        rows = [early_ids.get(q._db_id) or self._early.get(self._qso_key(q), q)
                for q in stored]
        # (a signalled record without db id is older than the stored one)
        rows = [new if new._db_id is not None else old
                for new, old in zip(rows, stored)]
        rows += [q for k, q in self._early.items()
                 if k not in stored_keys and q._db_id not in stored_ids]
        self._early.clear()
        self._preloaded = True
        for qso in rows:
            if self._find_row(qso) is None:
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
            if self._find_row(qso) is not None:
                # Merged update — refresh the existing row in-place
                self._update_row(qso)
            elif not self._preloaded:
                self._early[self._qso_key(qso)] = qso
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
        latest = {q._db_id or self._qso_key(q): q for q in batch}
        self._insert_rows(list(latest.values()))
        self.statusBar().showMessage(f"Lade… {self._qso_count} QSOs", 1500)

    def _cell_text(self, qso: QSO, attr: str) -> str:
        val = _badge_sources(qso) if attr == "_source" else (
            getattr(qso, attr, "") or qso.extra.get(attr, ""))
        if hasattr(val, "strftime"):
            val = val.strftime("%H:%M:%S") if hasattr(val, "hour") \
                else val.strftime("%Y-%m-%d")
        elif isinstance(val, float):
            val = f"{val:.4f}"
        return str(val) if val else ""

    def _update_row(self, qso: QSO) -> None:
        """Refresh all cells of the row showing *qso*."""
        first = self._find_row(qso)
        if first is None:
            return
        # With sorting on, the row would move away between two cells and the
        # rest would be written into its neighbour.
        self._table.setSortingEnabled(False)
        row = first.row()
        old = first.data(Qt.ItemDataRole.UserRole)
        if self._row_by_key.get(self._qso_key(old)) is first:
            del self._row_by_key[self._qso_key(old)]
        self._register_row(first, qso)
        self._all_qsos = [qso if q is old else q for q in self._all_qsos]
        for col, (_, attr) in enumerate(self._active_cols):
            text = self._cell_text(qso, attr)
            item = self._table.item(row, col)
            if item:
                item.setText(text)
                if isinstance(item, _DateTimeItem):
                    item.set_sort_key(_date_sort_key(qso))
                self._apply_qsl_color(item, attr, text)
                if attr == "_source" and text:
                    item.setToolTip(text.replace("+", "  +  "))
                if col == 0:
                    # Keep the UserRole QSO reference in sync — this is what
                    # the context menu reads for exports / lookups.
                    item.setData(Qt.ItemDataRole.UserRole, qso)
            else:
                new_item = QTableWidgetItem(text)
                self._apply_qsl_color(new_item, attr, text)
                if attr == "_source" and text:
                    new_item.setToolTip(text.replace("+", "  +  "))
                if col == 0:
                    new_item.setData(Qt.ItemDataRole.UserRole, qso)
                self._table.setItem(row, col, new_item)
        qso.__dict__.pop("_search_record", None)
        if self._search_text or self._only_unconfirmed:   # may (not) match now
            self._search_timer.start()
        if not self._resort_timer.isActive():
            self._resort_timer.start()

    def _insert_rows(self, qsos: list) -> None:
        """Insert QSOs into the table efficiently (batch-safe)."""
        if not qsos:
            return
        self._all_qsos.extend(qsos)
        # Logical column index for qso_date (used for combined date+time sort)
        date_col = next(
            (i for i, (_, a) in enumerate(self._active_cols) if a == "qso_date"), None)
        self._table.setUpdatesEnabled(False)
        self._table.setSortingEnabled(False)
        start_row = self._table.rowCount()
        self._table.setRowCount(start_row + len(qsos))
        for i, qso in enumerate(qsos):
            row = start_row + i
            for col, (_, attr) in enumerate(self._active_cols):
                text = self._cell_text(qso, attr)
                if col == date_col:
                    item = _DateTimeItem(text, _date_sort_key(qso))
                else:
                    item = QTableWidgetItem(text)
                    self._apply_qsl_color(item, attr, text)
                    if attr == "_source" and text:
                        item.setToolTip(text.replace("+", "  +  "))
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, qso)
                self._table.setItem(row, col, item)
        self._table.setUpdatesEnabled(True)
        # Re-enabling sorting triggers Qt's internal re-sort using the
        # current sort indicator (date column, ascending).
        self._table.setSortingEnabled(True)
        # Sorting is in-place in QTableWidget — rebuild the index map so
        # _update_row() finds the correct row after the implicit re-sort.
        self._rebuild_row_by_key()
        self._qso_count += len(qsos)
        # If a filter is active, apply it to newly inserted rows
        if self._search_text or self._only_unconfirmed:
            self._search_timer.start()
        else:
            self._count_label.setText(f"{self._qso_count} QSOs")

    def _on_show_card(self, item: QTableWidgetItem) -> None:
        """Double click: the essentials of this QSO on one card."""
        from .qso_card import QsoCard

        first = self._table.item(item.row(), 0)
        qso = first.data(Qt.ItemDataRole.UserRole) if first else None
        if qso is None:
            return
        sources = [s for s in _badge_sources(qso).split("+") if s]
        QsoCard(qso, sources, parent=self).exec()

    def _on_table_context_menu(self, pos) -> None:
        """Right-click context menu on the QSO table."""
        rows = sorted({idx.row() for idx in self._table.selectedIndexes()})
        if not rows:
            return

        udp = next(
            (o for o in self.outputs if o.output_id == "udp_feed"), None)

        qlog_cfg = self._config.get("sources", {}).get("qlog", {})
        qlog_enabled = qlog_cfg.get("enabled", False)

        menu = QMenu(self)
        n = len(rows)
        suffix = f"  ({n} QSO{'s' if n != 1 else ''})"

        udp_action = None
        if udp is not None:
            udp_action = menu.addAction("Via UDP senden" + suffix)

        qlog_action = None
        if qlog_enabled:
            qlog_action = menu.addAction("In QLog schreiben" + suffix)

        lotw = next(
            (o for o in self.outputs if o.output_id == "lotw_upload"), None)
        lotw_action = None
        if lotw is not None:
            lotw_action = menu.addAction("Zu LoTW hochladen" + suffix)

        wl_update_action = None
        if self._config.get("outputs", {}).get("wavelog", {}).get("v2_token"):
            wl_update_action = menu.addAction("In Wavelog aktualisieren" + suffix)

        if udp_action or qlog_action or lotw_action or wl_update_action:
            menu.addSeparator()

        # Callsign lookup actions
        qrz_cfg = self._config.get("sources", {}).get("qrz_logbook", {})
        qrz_lookup_action = None
        if qrz_cfg.get("username") and qrz_cfg.get("password"):
            qrz_lookup_action = menu.addAction(
                "Rufzeichen nachschlagen → QRZ.com" + suffix)

        hq_cfg = self._config.get("outputs", {}).get("hamqth_upload", {})
        hq_lookup_action = None
        if hq_cfg.get("username") and hq_cfg.get("password"):
            hq_lookup_action = menu.addAction(
                "Rufzeichen nachschlagen → HamQTH" + suffix)

        # QRZ.ru — always available, no credentials required
        qrzru_action = menu.addAction("Rufzeichen nachschlagen → QRZ.ru" + suffix)

        if qrz_lookup_action or hq_lookup_action or qrzru_action:
            menu.addSeparator()

        # Merge only available for exactly 2 selected rows
        merge_action = None
        if n == 2:
            merge_action = menu.addAction("Zeilen zusammenführen…")

        clear_fields_action = menu.addAction("Felder löschen…" + suffix)
        delete_action = menu.addAction("Löschen" + suffix)
        online_delete_action = menu.addAction("Löschen (auch online)…" + suffix)

        # Taken before the menu opens: rows move while it is open.
        qsos = []
        for row in rows:
            item = self._table.item(row, 0)
            if item:
                qso = item.data(Qt.ItemDataRole.UserRole)
                if qso:
                    qsos.append((row, qso))

        chosen = menu.exec(self._table.viewport().mapToGlobal(pos))
        if chosen is None:
            return

        if chosen == udp_action and udp is not None:
            for _, qso in qsos:
                udp.handle(qso)

        elif chosen == lotw_action and lotw is not None:
            self._upload_to_lotw(lotw, [q for _, q in qsos])

        elif chosen == wl_update_action and wl_update_action is not None:
            ids = [q._db_id for _, q in qsos if q._db_id is not None]
            selected = self.hub.store.get_by_ids(ids)
            self._plan_wavelog(
                lambda client: wavelog_v2.plan_from_hub(client, selected))

        elif chosen == qlog_action:
            self._write_to_qlog([q for _, q in qsos], do_backup=True,
                                offer_overwrite=True)

        elif chosen == qrz_lookup_action:
            self._run_callsign_lookup([q for _, q in qsos], "qrz")

        elif chosen == hq_lookup_action:
            self._run_callsign_lookup([q for _, q in qsos], "hamqth")

        elif chosen == qrzru_action:
            self._run_callsign_lookup([q for _, q in qsos], "qrzru")

        elif chosen == merge_action and len(qsos) == 2:
            self._merge_two_qsos(qsos[0][0], qsos[0][1], qsos[1][0], qsos[1][1])

        elif chosen == clear_fields_action:
            self._clear_qso_fields([q for _, q in qsos])

        elif chosen == delete_action:
            self._delete_qsos(rows, [q for _, q in qsos])

        elif chosen == online_delete_action:
            self._delete_online([q for _, q in qsos])

    def _upload_to_lotw(self, lotw, qsos: list) -> None:
        """Manual LoTW upload of the selected rows, after confirmation."""
        from PyQt6.QtWidgets import QMessageBox

        # Latest stored data; row objects can be stale after merges.
        ids = [q._db_id for q in qsos if q._db_id is not None]
        qsos = self.hub.store.get_by_ids(ids) + [
            q for q in qsos if q._db_id is None]
        todo = [q for q in qsos if q.lotw_qsl_sent.upper() != "Y"]
        sent = len(qsos) - len(todo)
        if not todo:
            QMessageBox.information(
                self, "LoTW", "Alle ausgewählten QSOs sind schon als an LoTW "
                "gesendet markiert.")
            return
        text = f"{len(todo)} QSO(s) zu LoTW hochladen?"
        if sent:
            text += f"\n{sent} bereits als gesendet markierte werden übersprungen."
        if QMessageBox.question(self, "LoTW", text) != QMessageBox.StandardButton.Yes:
            return
        self.statusBar().showMessage(f"LoTW: lade {len(todo)} QSO(s) hoch…")
        lotw.upload_now(todo, on_done=self._bridge.lotw_uploaded.emit)

    def _on_lotw_uploaded(self, ok: bool, message: str) -> None:
        from PyQt6.QtWidgets import QMessageBox
        self.statusBar().clearMessage()
        if ok:
            QMessageBox.information(self, "LoTW", message)
        else:
            QMessageBox.warning(self, "LoTW", f"Upload fehlgeschlagen:\n{message}")

    def _write_to_qlog(self, qsos: list, do_backup: bool = False,
                       offer_overwrite: bool = False) -> None:
        """Write QSOs directly into QLog's SQLite contacts table."""
        from PyQt6.QtWidgets import QMessageBox
        from ..core.qlog_writer import (
            write_qsos_to_qlog, plan_overwrites, apply_overwrites, _DEFAULT_DB)

        # Re-fetch QSOs from the store by db_id to guarantee we use the latest
        # merged data (the in-memory UserRole reference can be stale after
        # multiple merge cycles update different GUI rows).
        db_ids = [q._db_id for q in qsos if q._db_id is not None]
        fresh = self.hub.store.get_by_ids(db_ids)
        # Keep any QSOs without a db_id as-is (shouldn't happen in practice)
        orphans = [q for q in qsos if q._db_id is None]
        qsos = fresh + orphans

        qlog_cfg = self._config.get("sources", {}).get("qlog", {})
        db_path = Path(qlog_cfg.get("db_path", str(_DEFAULT_DB))).expanduser()

        overwrite: list[dict] = []
        overwritten = 0
        try:
            if offer_overwrite:
                changes = plan_overwrites(qsos, db_path)
                if changes:
                    dialog = QlogOverwriteDialog(
                        changes, self, lookups=self._lookup_services())
                    if not dialog.exec():
                        return
                    overwrite = dialog.selected()
            inserted, merged, skipped, max_id, backup_path = \
                write_qsos_to_qlog(qsos, db_path, backup=do_backup)
            if overwrite:   # after the backup above
                overwritten = apply_overwrites(overwrite, db_path)
        except FileNotFoundError as exc:
            QMessageBox.warning(self, "QLog", str(exc))
            return
        except Exception as exc:
            QMessageBox.critical(self, "QLog – Fehler", str(exc))
            return

        # Tell the QLog poller to skip the newly inserted rows so they don't
        # come back through the hub as live QSOs and appear as duplicates.
        if max_id:
            from ..sources.qlog import QlogSource
            for src in self.sources:
                if isinstance(src, QlogSource):
                    src.advance_past(max_id)
                    break

        parts = []
        if backup_path:
            parts.append(f"Backup: {backup_path.name}")
        if inserted:
            parts.append(f"{inserted} QSO(s) neu eingefügt")
        if merged:
            parts.append(f"{merged} QSO(s) mit fehlenden Feldern ergänzt")
        if skipped:
            parts.append(
                f"{skipped} QSO(s) bereits vorhanden, keine leeren Felder")
        if overwritten:
            parts.append(f"{overwritten} Wert(e) überschrieben")
        if merged or overwritten:
            parts.append("QLog neu starten, um die Änderungen zu sehen.")
        QMessageBox.information(
            self, "In QLog geschrieben", "\n".join(parts) or "Keine QSOs."
        )

    def _clear_qso_fields(self, qsos: list[QSO]) -> None:
        """Show a dialog to select individual fields for clearing."""
        from dataclasses import fields as dc_fields
        from PyQt6.QtWidgets import QMessageBox

        # Fields that must not be cleared (identity / core)
        _PROTECTED = frozenset({
            "call", "qso_date", "time_on", "band", "mode",
            "freq", "rst_sent", "rst_rcvd",
        })

        # Collect all non-empty clearable fields across all selected QSOs.
        # Key: field name → display label + example value
        candidate: dict[str, str] = {}
        for qso in qsos:
            for f in dc_fields(qso):
                if f.name.startswith("_") or f.name in _PROTECTED | {"extra"}:
                    # Special case: allow clearing the source label
                    if f.name == "_source" and getattr(qso, "_source", ""):
                        src_val = qso._source
                        candidate["_source"] = f"Quellen  =  {src_val}"
                    continue
                val = getattr(qso, f.name)
                if val is None or val == "":
                    continue
                label = _COLUMN_LABELS.get(f.name, f.name.replace("_", " "))
                example = str(val)
                if len(example) > 40:
                    example = example[:37] + "…"
                candidate[f.name] = f"{label}  =  {example}"
            for k, v in qso.extra.items():
                if v:
                    example = str(v)
                    if len(example) > 40:
                        example = example[:37] + "…"
                    candidate[f"extra:{k}"] = f"{k} (extra)  =  {example}"

        if not candidate:
            QMessageBox.information(self, "Felder löschen",
                                    "Keine löschbaren Felder vorhanden.")
            return

        # Build dialog
        dlg = QDialog(self)
        dlg.setWindowTitle("Felder löschen")
        dlg.setMinimumWidth(420)
        layout = QVBoxLayout(dlg)

        n = len(qsos)
        layout.addWidget(QLabel(
            f"Felder zum Löschen wählen ({n} QSO{'s' if n != 1 else ''}):\n"
            "Geschützte Felder (Rufzeichen, Datum, Band, Mode) sind nicht aufgeführt."
        ))

        lst = QListWidget()
        lst.setAlternatingRowColors(True)
        for key, label in sorted(candidate.items()):
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setCheckState(Qt.CheckState.Unchecked)
            lst.addItem(item)
        layout.addWidget(lst)

        # Select-all / none buttons
        btn_row = QHBoxLayout()
        btn_all = QPushButton("Alle auswählen")
        btn_none = QPushButton("Keine")
        btn_all.clicked.connect(
            lambda: [lst.item(i).setCheckState(Qt.CheckState.Checked)
                     for i in range(lst.count())])
        btn_none.clicked.connect(
            lambda: [lst.item(i).setCheckState(Qt.CheckState.Unchecked)
                     for i in range(lst.count())])
        btn_row.addWidget(btn_all)
        btn_row.addWidget(btn_none)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        # Collect chosen field names
        to_clear = [
            lst.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(lst.count())
            if lst.item(i).checkState() == Qt.CheckState.Checked
        ]
        if not to_clear:
            return

        # Apply to all selected QSOs
        changed_count = 0
        for qso in qsos:
            changed = False
            for key in to_clear:
                if key == "_source":
                    if qso._source:
                        qso._source = ""
                        changed = True
                elif key.startswith("extra:"):
                    ek = key[6:]
                    if ek in qso.extra:
                        del qso.extra[ek]
                        changed = True
                else:
                    current = getattr(qso, key, None)
                    if current is None or current == "":
                        continue
                    # Reset to None for Optional fields, "" for str fields
                    reset = None if current is not None and not isinstance(
                        current, str) else ""
                    setattr(qso, key, reset)
                    changed = True
            if changed and qso._db_id is not None:
                # insert_or_merge silently ignores empty values, so we need
                # an explicit NULL-update for cleared fields.
                self.hub.store.clear_fields(qso._db_id, to_clear)
                changed_count += 1

        if changed_count:
            for qso in qsos:
                self._update_row(qso)
            self.statusBar().showMessage(
                f"{len(to_clear)} Feld(er) bei {changed_count} QSO(s) gelöscht.",
                4000)

    def _delete_selected(self) -> None:
        rows = sorted({i.row() for i in self._table.selectedIndexes()})
        items = [self._table.item(r, 0) for r in rows]
        qsos = [i.data(Qt.ItemDataRole.UserRole) for i in items if i]
        if qsos:
            self._delete_qsos(rows, qsos)

    def _delete_qsos(self, rows: list[int], qsos: list[QSO]) -> None:
        """Remove QSOs from the store and from the table."""
        from PyQt6.QtWidgets import QMessageBox

        n = len(qsos)
        answer = QMessageBox.question(
            self,
            "QSOs löschen",
            f"{n} QSO{'s' if n != 1 else ''} löschen? Vorher wird eine "
            "Sicherung gespeichert (Werkzeuge → Gelöschte QSOs "
            "wiederherstellen).\n\nBeim erneuten Einlesen der Logs werden "
            "gelöschte Kontakte nicht wieder übernommen. In den Logprogrammen "
            "selbst bleiben sie stehen.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        try:
            online_delete.save_copy(
                qsos, Path(self.hub.store.db_path).parent / "backups")
        except OSError as exc:
            QMessageBox.critical(
                self, "QSOs löschen",
                f"Keine Sicherung möglich, nichts gelöscht:\n{exc}")
            return
        self._remove_qsos(qsos)
        self.statusBar().showMessage(
            f"{n} QSO{'s' if n != 1 else ''} gelöscht", 4000)

    def _remove_qsos(self, qsos: list[QSO]) -> None:
        """Delete from the store, the internal buffers and the table."""
        online_delete.drop_pending(Path(self.hub.store.db_path).parent, qsos)
        # Delete from DB (only QSOs that have a known db_id)
        db_ids = [q._db_id for q in qsos if q._db_id is not None]
        if db_ids:
            self.hub.store.delete(db_ids)

        # Remove from internal buffers
        ids = set(db_ids)
        keys_without_id = {self._qso_key(q) for q in qsos if q._db_id is None}

        def _removed(q: QSO) -> bool:
            if q._db_id is not None:
                return q._db_id in ids
            return self._qso_key(q) in keys_without_id

        self._all_qsos = [q for q in self._all_qsos if not _removed(q)]

        # Remove rows from table (highest index first to keep indices stable).
        # Rows are looked up by key: they may have moved in the meantime.
        self._table.setSortingEnabled(False)
        for row in reversed(range(self._table.rowCount())):
            item = self._table.item(row, 0)
            qso = item.data(Qt.ItemDataRole.UserRole) if item else None
            if qso and _removed(qso):
                self._table.removeRow(row)
        self._table.setSortingEnabled(True)

        self._rebuild_row_by_key()

        self._qso_count = self._table.rowCount()
        self._count_label.setText(f"{self._qso_count} QSOs")

    def _on_restore_deleted(self) -> None:
        """Read a safety copy of deleted QSOs back into the store."""
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        folder = Path(self.hub.store.db_path).parent / "backups"
        path, _ = QFileDialog.getOpenFileName(
            self, "Gelöschte QSOs wiederherstellen", str(folder),
            "Sicherungen gelöschter QSOs (geloescht_*.adi);;ADIF (*.adi *.adif)")
        if not path:
            return
        qsos = list(AdifParser.stream_file(Path(path), source="Wiederhergestellt"))
        for qso in qsos:
            qso._source = qso.extra.pop(
                online_delete.SOURCE_FIELD, "") or qso._source
        self.hub.store.restore(qsos)
        for qso in qsos:
            qso._live = False        # nothing is uploaded again
            self.hub.post(qso)
        QMessageBox.information(
            self, "Wiederherstellen",
            f"{len(qsos)} QSO(s) werden wieder in den Hub übernommen.\n\n"
            "Bei den Online-Diensten bleiben sie gelöscht.")

    # ------------------------------------------------------------------
    # Delete here and at the online services
    # ------------------------------------------------------------------

    def _delete_online(self, qsos: list[QSO]) -> None:
        """Look the QSOs up online; _on_delete_planned asks what to delete."""
        from PyQt6.QtWidgets import QMessageBox
        services = online_delete.services_from_config(self._config)
        if not services:
            QMessageBox.information(
                self, "Online löschen",
                "Für keinen Dienst mit Lösch-Schnittstelle (QRZ.com, Wavelog, "
                "HamQTH, HRDLog) sind Zugangsdaten eingetragen.")
            return
        if self._delete_busy:
            QMessageBox.information(self, "Online löschen",
                                    "Es läuft bereits ein Löschvorgang.")
            return
        self._delete_busy = True
        self.hub.hold(qsos)          # no upload between search and deletion
        self.statusBar().showMessage("Online löschen: suche QSOs…")

        chosen_ids = {q._db_id for q in qsos}
        kept = [q for q in self.hub.store.get_all() if q._db_id not in chosen_ids]

        from PyQt6.QtWidgets import QProgressDialog
        cancelled = threading.Event()
        search = QProgressDialog("Suche die QSOs bei den Online-Diensten…",
                                 "Abbrechen", 0, len(qsos), self)
        search.setWindowTitle("Online löschen")
        search.setWindowModality(Qt.WindowModality.WindowModal)
        search.setAutoClose(False)
        search.setAutoReset(False)
        search.setMinimumDuration(0)
        search.canceled.connect(cancelled.set)
        search.setValue(0)
        self._delete_search = (search, cancelled)

        def _work() -> None:
            items = online_delete.plan(
                services, qsos,
                lambda i, n: self._bridge.delete_progress.emit("gesucht", i, n),
                kept=kept, cancelled=cancelled.is_set)
            self._bridge.delete_planned.emit(qsos, services, items)

        threading.Thread(target=_work, name="delete-plan", daemon=True).start()

    def _on_delete_progress(self, verb: str, done: int, total: int) -> None:
        self.statusBar().showMessage(f"Online löschen: {done} von {total} {verb}…")
        if verb == "gesucht" and self._delete_search:
            self._delete_search[0].setValue(done)

    def _on_delete_planned(self, qsos: list, services: list, items: list) -> None:
        from PyQt6.QtWidgets import QMessageBox
        from .online_delete_dialog import OnlineDeleteDialog

        self.statusBar().clearMessage()
        search, cancelled = self._delete_search
        self._delete_search = None
        stopped = cancelled.is_set()
        search.canceled.disconnect()      # closing would count as cancel
        search.close()
        search.deleteLater()
        if stopped:
            self._end_delete(qsos)
            self.statusBar().showMessage("Online löschen abgebrochen", 4000)
            return
        dialog = OnlineDeleteDialog(qsos, items, self,
                                    asked=[s.name for s in services])
        if not dialog.exec():
            self._end_delete(qsos)
            return
        selected = dialog.selected()
        try:
            saved = online_delete.save_copy(
                qsos, Path(self.hub.store.db_path).parent / "backups")
        except Exception as exc:
            self._end_delete(qsos)
            QMessageBox.critical(
                self, "Online löschen",
                f"Keine Sicherung möglich, nichts gelöscht:\n{exc}")
            return
        # A QSO stays local if a service could not even be asked about it.
        unclear = [(i, i.text) for i in items if i.state == "error"]

        def _work() -> None:
            done, errors = online_delete.execute(
                services, selected,
                lambda i, n: self._bridge.delete_progress.emit("gelöscht", i, n))
            self._bridge.delete_done.emit(qsos, done, unclear + errors, str(saved))

        self._delete_running = True
        threading.Thread(target=_work, name="delete-online", daemon=True).start()

    def _end_delete(self, kept: list) -> None:
        """Let the uploads of the QSOs that stay go on."""
        self._delete_busy = self._delete_running = False
        self.hub.release(kept)
        keys = {upload_key(q) for q in kept}
        for output in self.outputs:
            if hasattr(output, "retry"):
                output.retry(keys)

    def _on_delete_done(self, qsos: list, done: int, errors: list,
                        saved: str) -> None:
        from PyQt6.QtWidgets import QMessageBox
        self.statusBar().clearMessage()
        failed = {item.qso._db_id for item, _ in errors}
        removable = [q for q in qsos if q._db_id not in failed]
        self._remove_qsos(removable)
        self.hub.release(removable)
        self._end_delete([q for q in qsos if q._db_id in failed])
        text = (f"{done} Eintrag/Einträge online gelöscht, "
                f"{len(removable)} QSO(s) lokal gelöscht.\nSicherung: {saved}")
        if not errors:
            QMessageBox.information(self, "Online löschen", text)
            return
        text += (f"\n\n{len(failed)} QSO(s) bleiben lokal erhalten, damit du es "
                 "erneut versuchen kannst:\n" + "\n".join(
                     f"{item.service}: {item.qso.call} – {error}"
                     for item, error in errors[:8]))
        if len(errors) > 8:
            text += f"\n… und {len(errors) - 8} weitere"
        text += ("\n\nSoll ein QSO nur aus dem Hub verschwinden: Rechtsklick → "
                 "Löschen.")
        QMessageBox.warning(self, "Online löschen", text)

    def _merge_two_qsos(
        self, row_a: int, qso_a: QSO, row_b: int, qso_b: QSO
    ) -> None:
        """Show MergeDialog for two selected QSOs, apply the result, delete the loser."""
        # Row objects can be stale after merges: start from the stored data.
        stored = {q._db_id: q for q in self.hub.store.get_by_ids(
            [i for i in (qso_a._db_id, qso_b._db_id) if i is not None])}
        if len(stored) != 2:
            self.statusBar().showMessage(
                "Zusammenführen nicht möglich: QSO nicht in der Datenbank", 6000)
            return
        qso_a, qso_b = stored[qso_a._db_id], stored[qso_b._db_id]
        dlg = MergeDialog(qso_a, qso_b, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        keeper, choices = dlg.result_choices()

        if keeper == "a":
            base_qso, del_qso = qso_a, qso_b
        else:
            base_qso, del_qso = qso_b, qso_a

        # Apply user's field choices to base_qso
        from dataclasses import fields as dc_fields
        dc_field_names = {
            f.name for f in dc_fields(base_qso)
            if not f.name.startswith("_") and f.name != "extra"
        }
        for fname, side in choices.items():
            src = qso_a if side == "a" else qso_b
            if fname.startswith("extra:"):
                ek = fname[6:]
                val = src.extra.get(ek, "")
                if val:
                    base_qso.extra[ek] = val
            elif fname in dc_field_names:
                val = getattr(src, fname)
                if val is not None and val != "":
                    setattr(base_qso, fname, val)

        # Persist the chosen values and remove the other record
        updated_qso = self.hub.store.merge_records(base_qso, del_qso)

        # Remove the other record's row, then refresh the keeper's. The rows
        # are looked up now: they may have moved while the dialog was open.
        gone = self._find_row(del_qso)
        if gone is not None:
            self._table.removeRow(gone.row())
        self._rebuild_row_by_key()
        self._update_row(updated_qso)

        self._qso_count = self._table.rowCount()
        self._count_label.setText(f"{self._qso_count} QSOs")
        self.statusBar().showMessage("QSOs erfolgreich zusammengeführt", 4000)

    def _run_callsign_lookup(self, qsos: list[QSO], service: str) -> None:
        """Look up callsign data for a list of QSOs in a background thread."""
        import threading
        from ..utils.callsign_lookup import QrzXmlLookup, HamqthXmlLookup, QrzRuScraper

        if service == "qrz":
            cfg = self._config.get("sources", {}).get("qrz_logbook", {})
            lookup = QrzXmlLookup(cfg["username"], cfg["password"])
            label = "QRZ.com"
        elif service == "qrzru":
            lookup = QrzRuScraper()
            label = "QRZ.ru"
        else:
            cfg = self._config.get("outputs", {}).get("hamqth_upload", {})
            lookup = HamqthXmlLookup(cfg["username"], cfg["password"])
            label = "HamQTH"

        self.statusBar().showMessage(
            f"Rufzeichen-Lookup via {label} ({len(qsos)} QSO(s))…", 0)

        def _worker() -> None:
            cache: dict[str, dict | Exception] = {}
            results: list[tuple] = []
            # summary: callsign → (filled_fields: list[str], error_msg | None)
            summary: dict[str, tuple[list[str], str | None]] = {}
            for qso in qsos:
                call = qso.call.upper()
                if call not in cache:
                    try:
                        cache[call] = lookup.lookup(call)
                    except Exception as exc:
                        log.warning("Lookup %s fehlgeschlagen: %s", call, exc)
                        cache[call] = exc
                raw = cache[call]
                if isinstance(raw, Exception):
                    summary[call] = ([], str(raw))
                    continue
                fields: dict = raw
                if not fields:
                    summary.setdefault(call, ([], None))
                    continue
                changed = False
                prev_fields, prev_err = summary.get(call, ([], None))
                newly_filled: list[str] = list(prev_fields)
                for attr, val in fields.items():
                    if val:
                        setattr(qso, attr, val)
                        changed = True
                        newly_filled.append(attr)
                summary[call] = (newly_filled, prev_err)
                if changed:
                    qso._from_update = True   # overwrite existing DB values
                    qso._source = ""          # don't re-append source label
                    updated_qso, _ = self.hub.store.insert_or_merge(qso)
                    results.append((self._qso_key(qso), updated_qso))
            self._bridge.lookup_results_ready.emit((results, summary))

        threading.Thread(
            target=_worker, name="callsign-lookup", daemon=True).start()

    def _on_lookup_results(self, payload: tuple) -> None:
        """Called in the main thread after a callsign lookup completes."""
        from PyQt6.QtWidgets import QMessageBox
        results, summary = payload
        for key, updated_qso in results:
            self._update_row(updated_qso)

        n_updated = len(results)
        self.statusBar().showMessage(
            f"Lookup abgeschlossen: {n_updated} QSO(s) aktualisiert", 6000)

        # Build a human-readable per-callsign summary
        lines: list[str] = []
        for call in sorted(summary):
            filled_fields, err = summary[call]
            if err:
                lines.append(f"{call}: Fehler — {err}")
            elif filled_fields:
                fields_str = ", ".join(filled_fields)
                lines.append(f"{call}: {fields_str}")
            else:
                lines.append(f"{call}: nicht gefunden / keine neuen Daten")

        if lines:
            QMessageBox.information(
                self, "Rufzeichen-Lookup — Ergebnis",
                "\n".join(lines))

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
            self._load_progress.setFormat("✓ Bereit")
            self._load_hide_timer.start()
            self.statusBar().showMessage(
                f"Alle Quellen geladen — {self._qso_count} QSOs", 0)

    # "wavelog" is both a source and an output id, so the direction matters
    def _show_source_status(self, source_id: str, status: SourceStatus,
                            detail: str) -> None:
        if status == SourceStatus.ERROR:
            detail = plain_error(detail)
        self._status_panel.update_source(source_id, status, detail)
        self._online_panel.update_status("down", source_id, status, detail)

    def _show_output_status(self, output_id: str, status: SourceStatus,
                            detail: str) -> None:
        if status == SourceStatus.ERROR:
            detail = plain_error(detail)
        self._output_panel.update_source(output_id, status, detail)
        self._online_panel.update_status("up", output_id, status, detail)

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
        self._table.setRowCount(0)
        self._qso_count = 0
        self._count_label.setText("0 QSOs")
        self._all_qsos.clear()
        self._row_by_key.clear()
        self._row_by_id.clear()

    def _on_rebuild_db(self) -> None:
        """Request a rebuild and quit; it happens at the next start."""
        from PyQt6.QtWidgets import QMessageBox
        folder = Path(self.hub.store.db_path).parent / "backups"
        reply = QMessageBox.warning(
            self, "Datenbank neu aufbauen",
            "Der Hub sichert die Datenbank, leert sie und liest beim nächsten "
            "Start alle aktiven Quellen vollständig neu ein.\n\n"
            "Änderungen, die nur im Hub stehen (Lookups, zusammengeführte oder "
            "gelöschte Zeilen), gehen dabei verloren. LoTW und eQSL werden seit "
            "dem 01.01.1970 abgerufen. Nichts wird erneut hochgeladen.\n\n"
            f"Sicherungen: {folder}\n\n"
            "ADIF Hub wird jetzt beendet. Bitte danach neu starten.",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Ok:
            return
        backup.request_rebuild(self.hub.store.db_path)
        self.close()

    def _lookup_services(self) -> dict:
        """Callsign services that are usable: label → factory."""
        from ..utils.callsign_lookup import (
            QrzXmlLookup, HamqthXmlLookup, QrzRuScraper)

        services = {}
        for label, cls, (section, name) in (
                ("QRZ.com", QrzXmlLookup, ("sources", "qrz_logbook")),
                ("HamQTH", HamqthXmlLookup, ("outputs", "hamqth_upload"))):
            cfg = self._config.get(section, {}).get(name, {})
            if cfg.get("username") and cfg.get("password"):
                services[label] = (
                    lambda cls=cls, cfg=cfg: cls(cfg["username"], cfg["password"]))
        services["QRZ.ru"] = QrzRuScraper
        return services

    def _on_qlog_fix_encoding(self) -> None:
        """Repair mis-decoded text in the QLog database, after confirmation."""
        from PyQt6.QtWidgets import QMessageBox
        from ..core import qlog_writer

        cfg = self._config.get("sources", {}).get("qlog", {})
        path = Path(cfg.get("db_path") or qlog_writer._DEFAULT_DB).expanduser()
        try:
            changes = qlog_writer.plan_encoding_fixes(path)
            if not changes:
                QMessageBox.information(self, "QLog", "Nichts zu ändern.")
                return
            dialog = QlogOverwriteDialog(
                changes, self, hint="alles andere bleibt, wie es ist. "
                "Bitte QLog vorher beenden.", lookups=self._lookup_services())
            if not dialog.exec() or not dialog.selected():
                return
            backup_path = qlog_writer.backup_qlog_db(path)
            done = qlog_writer.apply_overwrites(dialog.selected(), path)
        except Exception as exc:
            QMessageBox.critical(self, "QLog – Fehler", str(exc))
            return
        QMessageBox.information(
            self, "QLog", f"{done} Wert(e) korrigiert.\nSicherung: {backup_path}")

    def _wavelog_client(self) -> wavelog_v2.WavelogV2 | None:
        cfg = self._config.get("outputs", {}).get("wavelog", {})
        if not (cfg.get("v2_token") and cfg.get("base_url")):
            return None
        return wavelog_v2.WavelogV2(
            cfg["base_url"], cfg["v2_token"], cfg.get("verify_ssl", True))

    def _plan_wavelog(self, plan) -> None:
        """Run *plan(client)* off the GUI thread; then ask what to change."""
        from PyQt6.QtWidgets import QMessageBox
        client = self._wavelog_client()
        if client is None:
            QMessageBox.information(
                self, "Wavelog", "Bitte zuerst URL und v2-Token in der "
                "Konfiguration unter Wavelog eintragen.")
            return
        if self._wavelog_busy:
            QMessageBox.information(self, "Wavelog", "Es läuft bereits ein Abgleich.")
            return
        self._wavelog_busy = True
        self.statusBar().showMessage("Wavelog: lese QSOs…")

        def _work() -> None:
            try:
                self._bridge.wavelog_planned.emit(plan(client), "")
            except Exception as exc:
                log.warning("Wavelog-Abgleich fehlgeschlagen: %s", exc)
                self._bridge.wavelog_planned.emit([], str(exc))

        threading.Thread(target=_work, name="wavelog-plan", daemon=True).start()

    def _on_wavelog_planned(self, changes: list, error: str) -> None:
        from PyQt6.QtWidgets import QMessageBox
        self._wavelog_busy = False
        self.statusBar().clearMessage()
        if error:
            QMessageBox.warning(self, "Wavelog", error)
            return
        if not changes:
            QMessageBox.information(self, "Wavelog", "Nichts zu ändern.")
            return
        dialog = QlogOverwriteDialog(
            changes, self, target="Wavelog", hint="alles andere bleibt, wie es ist.",
            lookups=self._lookup_services())
        if not dialog.exec() or not dialog.selected():
            return
        selected = dialog.selected()
        try:
            saved = wavelog_v2.save_old_values(
                selected, Path(self.hub.store.db_path).parent / "backups")
        except OSError as exc:
            QMessageBox.critical(
                self, "Wavelog", f"Alte Werte nicht gesichert, nichts geändert:\n{exc}")
            return
        client = self._wavelog_client()
        self._wavelog_busy = True

        def _work() -> None:
            done, errors = wavelog_v2.apply_changes(
                client, selected, self._bridge.wavelog_progress.emit)
            self._bridge.wavelog_applied.emit(done, errors, str(saved))

        threading.Thread(target=_work, name="wavelog-apply", daemon=True).start()

    def _on_wavelog_progress(self, done: int, total: int) -> None:
        self.statusBar().showMessage(f"Wavelog: {done} von {total} QSOs geändert…")

    def _on_wavelog_applied(self, done: int, errors: list, saved: str) -> None:
        from PyQt6.QtWidgets import QMessageBox
        self._wavelog_busy = False
        self.statusBar().clearMessage()
        text = f"{done} QSO(s) in Wavelog geändert.\nBisherige Werte: {saved}"
        if errors:
            text += "\n\nFehler:\n" + "\n".join(errors[:8])
            QMessageBox.warning(self, "Wavelog", text)
        else:
            QMessageBox.information(self, "Wavelog", text)

    def _on_wavelog_baseline(self) -> None:
        """Import a Wavelog ADIF export to initialise the upload tracking DB."""
        from PyQt6.QtWidgets import QMessageBox
        from ..outputs.wavelog import WavelogOutput

        wl = next((o for o in self.outputs if isinstance(o, WavelogOutput)), None)
        if wl is None:
            QMessageBox.information(
                self, "Wavelog",
                "Der Wavelog-Upload ist nicht eingeschaltet.\n"
                "Bitte zuerst Wavelog in der Konfiguration aktivieren.",
            )
            return

        path = ask_path(self, "Wavelog ADIF-Export öffnen")
        if not path:
            return

        try:
            count = wl.import_adif_baseline(path)
        except Exception as exc:
            QMessageBox.critical(self, "Fehler", f"Import fehlgeschlagen:\n{exc}")
            return

        QMessageBox.information(
            self, "Wavelog Baseline",
            f"{count} QSOs aus der ADIF-Datei als hochgeladen markiert.\n"
            "Der Diff-Sync startet jetzt im Hintergrund.",
        )

    def _on_wavelog_reset_tracking(self) -> None:
        """Clear the Wavelog upload tracking DB and trigger a full re-upload."""
        from PyQt6.QtWidgets import QMessageBox
        from ..outputs.wavelog import WavelogOutput

        wl = next((o for o in self.outputs if isinstance(o, WavelogOutput)), None)
        if wl is None:
            QMessageBox.information(
                self, "Wavelog",
                "Der Wavelog-Upload ist nicht eingerichtet.\n"
                "Bitte zuerst Wavelog in der Konfiguration aktivieren.",
            )
            return

        n_store = self.hub.store.count()
        reply = QMessageBox.warning(
            self,
            "Wavelog Tracking-DB zurücksetzen",
            f"<b>Vor dem Fortfahren bitte alle QSOs in der Wavelog-Weboberfläche löschen!</b>"
            f"<br><br>"
            f"Danach setzt dieser Vorgang die lokale Tracking-Datenbank zurück "
            f"und lädt alle <b>{n_store} QSOs</b> neu hoch."
            f"<br><br>"
            f"Tracking-Datenbank jetzt zurücksetzen?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        wl.reset_tracking_db()

        if wl._enabled:
            self.statusBar().showMessage(
                f"Wavelog Tracking-DB zurückgesetzt — {n_store} QSO(s) werden neu hochgeladen…",
                10_000,
            )
        else:
            QMessageBox.information(
                self, "Wavelog Tracking-DB zurückgesetzt",
                "Die Tracking-Datenbank wurde geleert.\n\n"
                "Der Wavelog-Upload ist momentan ausgeschaltet. "
                "Beim nächsten Aktivieren werden alle QSOs neu hochgeladen.",
            )

    def _on_hrdlog_sync(self) -> None:
        """Enqueue all QSOs not yet uploaded to HRDLog.net."""
        from PyQt6.QtWidgets import QMessageBox
        from ..outputs.hrdlog_upload import HrdlogUploadOutput

        hl = next((o for o in self.outputs if isinstance(o, HrdlogUploadOutput)), None)
        if hl is None:
            QMessageBox.information(
                self, "HRDLog.net",
                "Kein HRDLog.net-Output konfiguriert.\n"
                "Bitte zuerst HRDLog.net in der Konfiguration aktivieren.",
            )
            return
        if not hl._enabled:
            QMessageBox.warning(
                self, "HRDLog.net",
                "Der HRDLog.net-Output ist momentan deaktiviert.\n"
                "Bitte zuerst aktivieren.",
            )
            return

        n = hl.sync_pending()
        if n == 0:
            QMessageBox.information(
                self, "HRDLog.net",
                "Alle QSOs wurden bereits hochgeladen — nichts zu tun.",
            )
        else:
            self.statusBar().showMessage(
                f"HRDLog.net: {n} QSO(s) zur Warteschlange hinzugefügt…",
                10_000,
            )

    def _on_export_adif(self) -> None:
        """Write all, the shown or the marked QSOs to a new ADIF file."""
        from PyQt6.QtWidgets import QMessageBox
        from ..core.adif_parser import AdifWriter

        ok, chosen = self._choose_export()
        if not ok:
            return
        # not the file the running ADIF output writes to
        default_path = str(
            Path.home() / f"adif_hub_export_{date.today():%Y%m%d}.adi")

        path = ask_path(self, "ADIF exportieren", default_path, "save")
        if not path:
            return

        qsos = self.hub.store.get_all()
        if chosen is not None:
            ids = {q._db_id for q in chosen}
            qsos = [q for q in qsos if q._db_id in ids]
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(AdifWriter.header())
                for qso in qsos:
                    fh.write(AdifWriter.record(qso))
        except OSError as exc:
            QMessageBox.critical(self, "Export fehlgeschlagen", str(exc))
            return

        QMessageBox.information(
            self, "ADIF exportiert",
            f"{len(qsos)} QSO(s) exportiert nach:\n{path}",
        )
        log.info("ADIF export: %d QSOs → %s", len(qsos), path)

    def _choose_export(self) -> tuple[bool, list[QSO] | None]:
        """(False, …) if cancelled; the records to export, None for all."""
        from PyQt6.QtWidgets import QInputDialog

        # The records are taken now: rows move while the question is open.
        def records(rows) -> list[QSO]:
            return [self._table.item(r, 0).data(Qt.ItemDataRole.UserRole)
                    for r in rows]

        shown = [r for r in range(self._table.rowCount())
                 if not self._table.isRowHidden(r)]
        marked = sorted({i.row() for i in self._table.selectedIndexes()}
                        & set(shown))
        choices: dict[str, list[QSO] | None] = {"Alle QSOs": None}
        if shown and len(shown) < self._table.rowCount():
            choices[f"Nur die angezeigten ({len(shown)})"] = records(shown)
        if len(marked) > 1:
            choices[f"Nur die markierten ({len(marked)})"] = records(marked)
        if len(choices) == 1 and (shown or not self._table.rowCount()):
            return True, None
        choice, ok = QInputDialog.getItem(
            self, "ADIF exportieren",
            "Was soll exportiert werden?" if shown else
            "Die Suche zeigt kein QSO. Trotzdem alle exportieren?",
            list(choices), len(choices) - 1, False)
        return ok, choices.get(choice)

    def _on_deduplicate(self) -> None:
        """Merge duplicate hub-DB rows and reload the table."""
        from PyQt6.QtWidgets import QMessageBox
        reply = QMessageBox.question(
            self, "Duplikate bereinigen",
            "Doppelte QSOs in der Hub-Datenbank suchen und zusammenführen?\n\n"
            "Einträge mit gleichem Rufzeichen, Band und Mode innerhalb von zwei "
            "Minuten werden zusammengeführt; der ältere Eintrag bleibt.\n"
            "Ebenso Einträge aus Online-Diensten, die nur im Mode abweichen "
            "(Rapporte und Frequenz passen); hier bleibt der Eintrag aus dem "
            "Logbuch.\n\nVorher wird die Datenbank gesichert.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        before = self.hub.store.count()
        try:
            copy = backup.backup_database(Path(self.hub.store.db_path))
        except Exception as exc:
            QMessageBox.critical(
                self, "Duplikate bereinigen",
                f"Keine Sicherung möglich, nichts geändert:\n{exc}")
            return
        removed = self.hub.store.deduplicate()
        after = self.hub.store.count()

        # Reload display from the cleaned store.
        # Clear _pending first so no in-flight QSOs double up during reload.
        self._on_clear()
        self._pending.clear()
        stored = self.hub.store.get_all()
        for qso in stored:
            qso._live = False
            self._pending.append(qso)

        if removed:
            msg = (f"{removed} Duplikat(e) entfernt und zusammengeführt.\n"
                   f"Vorher: {before}  →  Nachher: {after} QSO(s).\n"
                   f"Sicherung: {copy}")
        else:
            msg = f"Keine Duplikate gefunden.\n{after} QSO(s) in der Datenbank."
        QMessageBox.information(self, "Bereinigung abgeschlossen", msg)
        log.info("Deduplicate: %d removed, %d remaining",
                 removed, self.hub.store.count())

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
        """Rebuild table columns and repopulate from _all_qsos."""
        # first: changing the sort indicator below rebuilds the list from
        # the (by then empty) table
        all_qsos = list(self._all_qsos)
        self._table.setUpdatesEnabled(False)
        self._table.setSortingEnabled(False)
        self._table.clearContents()
        self._table.setColumnCount(len(self._active_cols))
        self._set_header_labels()
        self._badge_delegate.source_col = next(
            (i for i, (_, a) in enumerate(self._active_cols) if a == "_source"), -1)
        self._apply_column_widths()
        self._apply_default_sort()
        self._table.setRowCount(0)
        # Repopulate from buffered QSOs
        self._all_qsos = []
        self._row_by_key.clear()
        self._row_by_id.clear()
        self._qso_count = 0
        self._count_label.setText("0 QSOs")
        self._table.setUpdatesEnabled(True)
        self._table.setSortingEnabled(True)
        self._insert_rows(all_qsos)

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
        for src in self.sources:
            src.start()
            self._update_enabled_list("enabled_sources", src.source_id, True)

    def _on_stop_all_sources(self) -> None:
        for src in self.sources:
            src.stop()
            self._update_enabled_list("enabled_sources", src.source_id, False)

    def _on_export_all_to_qlog_backup(self) -> None:
        self._export_all_to_qlog(do_backup=True)

    def _export_all_to_qlog(self, do_backup: bool) -> None:
        """Write all QSOs from the hub store to QLog with optional backup."""
        from PyQt6.QtWidgets import QMessageBox
        from ..core.qlog_writer import _DEFAULT_DB

        qlog_cfg = self._config.get("sources", {}).get("qlog", {})
        db_path = Path(qlog_cfg.get("db_path", str(_DEFAULT_DB))).expanduser()

        label = "mit Backup" if do_backup else "ohne Backup"
        all_qsos = self.hub.store.get_all()
        n = len(all_qsos)
        if not n:
            QMessageBox.information(self, "QLog Export", "Keine QSOs im Hub vorhanden.")
            return

        confirm = QMessageBox.question(
            self, "Alle QSOs → QLog",
            f"{n} QSO(s) in\n{db_path}\nschreiben ({label})?\n\n"
            "Bitte QLog vorher beenden.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        self._write_to_qlog(all_qsos, do_backup=do_backup)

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

    def _on_show_help(self) -> None:
        """Open (or raise) the help viewer window."""
        if self._help_viewer is None:
            self._help_viewer = HelpViewerDialog(parent=None)
        self._help_viewer.show()
        self._help_viewer.raise_()
        self._help_viewer.activateWindow()

    def _on_show_log(self) -> None:
        """Open (or raise) the log viewer window."""
        if self._log_viewer is None:
            self._log_viewer = LogViewerDialog(parent=None)
        # Always reload from file so any records missed while the window was
        # hidden/closed are shown; live records then append via _on_log_record.
        if self._log_file and self._log_file.exists():
            try:
                text = self._log_file.read_text(encoding="utf-8", errors="replace")
                self._log_viewer.load_file_content(text)
            except OSError:
                pass
        self._log_viewer.show()
        self._log_viewer.raise_()
        self._log_viewer.activateWindow()

    def _drain_log_buffer(self) -> None:
        """Poll the log buffer and append new records to the viewer (main-thread timer)."""
        if self._log_viewer is None or not self._log_buffer:
            return
        import html as _html
        # Process at most 100 records per tick to keep the UI responsive.
        for _ in range(100):
            if not self._log_buffer:
                break
            text, levelno = self._log_buffer.popleft()
            color = _LOG_COLORS.get(levelno, "#cccccc")
            safe = _html.escape(text)
            self._log_viewer.append_record(
                f'<span style="color:{color};font-family:monospace;">{safe}</span>')

    # ------------------------------------------------------------------
    # Update check
    # ------------------------------------------------------------------

    def _set_auto_update_check(self, enabled: bool) -> None:
        self._config.setdefault("ui", {})["check_updates"] = enabled
        self._save_config()

    def _check_for_updates(self, manual: bool = False) -> None:
        """Query GitHub off the GUI thread."""
        bridge = self._bridge

        def _work() -> None:
            from ..core.update_check import fetch_newer_version
            try:
                version, error = fetch_newer_version(), ""
            except Exception as exc:   # offline, rate limit, bad answer
                version, error = None, str(exc)
            try:
                bridge.update_checked.emit(version, error, manual)
            except RuntimeError:
                pass   # window already closed

        threading.Thread(target=_work, name="update-check", daemon=True).start()

    def _on_update_checked(self, version, error: str, manual: bool) -> None:
        from PyQt6.QtWidgets import QLabel, QMessageBox
        from .. import __version__
        from ..core.update_check import RELEASES_URL

        link = f'<a href="{RELEASES_URL}">Zum Download</a>'
        if version:
            if self._update_label is None:
                self._update_label = QLabel()
                self._update_label.setOpenExternalLinks(True)
                self.statusBar().addPermanentWidget(self._update_label)
            self._update_label.setText(f"Version {version} verfügbar — {link}")
        elif error:
            log.info("Update check failed: %s", error)
        if not manual:
            return   # silent at startup: no dialogs
        if version:
            text = (f"Version {version} ist verfügbar "
                    f"(installiert: {__version__}).<br>{link}")
        elif error:
            text = f"Die Prüfung ist fehlgeschlagen:<br>{error}"
        else:
            text = f"ADIF Hub {__version__} ist aktuell."
        QMessageBox.information(self, "Updates", text)

    def _on_about(self) -> None:
        from PyQt6.QtWidgets import QMessageBox
        from .. import __version__
        QMessageBox.about(
            self, "ADIF Hub",
            f"<b>ADIF Hub</b> v{__version__}<br>"
            "Sammelt Funkkontakte aus Logprogrammen und Online-Diensten.<br><br>"
            "Quellen: WSJT-X · MSHV · FLdigi · QLog · Log4OM · CQRLOG · ADIF-Dateien "
            "· LoTW · eQSL · QRZ.com · Wavelog<br>"
            "Ausgaben: ADIF-Datei · UDP · UAAC · LoTW · Wavelog · QRZ.com · "
            "HamQTH · HRDLog.net",
        )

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
        for source in self.sources:
            source.stop()
        self.hub.stop()
        QApplication.quit()
