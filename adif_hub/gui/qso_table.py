"""The QSO table: column catalogue, source badges and the table model."""

from __future__ import annotations

import html

from PyQt6.QtCore import (
    Qt, QAbstractTableModel, QModelIndex, QRectF, QSize, QEvent)
from PyQt6.QtGui import QColor, QPalette, QPainter
from PyQt6.QtWidgets import (
    QApplication, QStyledItemDelegate, QStyleOptionViewItem, QStyle, QToolTip)

from ..core.qso import QSO
from . import design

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


# ADIF QSL status value → (symbol, colour or "" for muted, meaning)
_QSL_MARKS: dict[str, tuple[str, str, str]] = {
    "Y": ("✓", "#2e8b57", "ja / bestätigt"),
    "V": ("✓✓", "#2e8b57", "verifiziert"),
    "R": ("?", "#d98200", "angefordert"),
    "N": ("·", "", "nein"),
    "I": ("✕", "#cc3333", "ungültig"),
}

# shown in the muted colour: they only place the contact
_MUTED_ATTRS = frozenset({"qso_date", "time_on", "country"})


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
            self._paint_cell(painter, option, index)
            self._paint_line(painter, option)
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
        self._paint_line(painter, option)

    @staticmethod
    def _paint_line(painter: QPainter, option) -> None:
        """Thin line under the row instead of a grid."""
        painter.save()
        painter.setPen(QColor(design.colors()["line"]))
        painter.drawLine(option.rect.bottomLeft(), option.rect.bottomRight())
        painter.restore()

    def _paint_cell(self, painter: QPainter, option, index) -> None:
        """Band and mode as pills, QSL status as marks."""
        attr = index.model().headerData(
            index.column(), Qt.Orientation.Horizontal, Qt.ItemDataRole.UserRole)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        mark = (_QSL_MARKS.get(text.strip().upper())
                if attr in _QSL_STATUS_ATTRS else None)
        pill = attr in ("band", "mode") and bool(text)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        if not (pill or mark):
            if attr == "call":
                opt.font.setBold(True)
            elif attr in _MUTED_ATTRS and not selected:
                opt.palette.setColor(QPalette.ColorRole.Text,
                                     QColor(design.colors()["muted"]))
            style = opt.widget.style() if opt.widget else QApplication.style()
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt,
                              painter, opt.widget)
            return

        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter,
                          opt.widget)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = painter.font()
        font.setBold(True)
        rect = QRectF(option.rect)
        if mark:
            symbol, color, _meaning = mark
            if not color:
                color = design.colors()["muted"]
            painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, symbol)
        else:
            font.setPointSize(max(font.pointSize() - 1, 7))
            painter.setFont(font)
            metrics = painter.fontMetrics()
            width = min(max(metrics.horizontalAdvance(text) + 16, 44),
                        rect.width() - 6)
            height = min(20.0, rect.height() - 4)
            badge = QRectF(rect.left() + 3,
                           rect.center().y() - height / 2, width, height)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(design.band_color(text) if attr == "band"
                                    else design.mode_color(text)))
            painter.drawRoundedRect(badge, height / 2, height / 2)
            painter.setPen(QColor("white"))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter,
                             metrics.elidedText(text, Qt.TextElideMode.ElideRight,
                                                int(width) - 8))
        painter.restore()

    def helpEvent(self, event, view, option, index) -> bool:
        """Show the full text of a free-text cell that is cut off."""
        if event.type() == QEvent.Type.ToolTip and index.isValid():
            attr = index.model().headerData(
                index.column(), Qt.Orientation.Horizontal,
                Qt.ItemDataRole.UserRole)
            if attr in _TOOLTIP_ATTRS:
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


def _date_sort_key(qso: QSO) -> str:
    d = qso.qso_date.strftime("%Y%m%d") if qso.qso_date else "00000000"
    return d + (qso.time_on.strftime("%H%M%S") if qso.time_on else "000000")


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


def qso_key(qso: QSO) -> tuple:
    """Stable dedup key matching the store's duplicate logic."""
    return (
        (qso.call or "").upper(),
        (qso.band or "").upper(),
        (qso.mode or "").upper(),
        str(qso.qso_date),
        # The store keeps whole seconds, so fractions must not count.
        str(qso.time_on)[:8],
    )


def _cell_text(qso: QSO, attr: str) -> str:
    val = _badge_sources(qso) if attr == "_source" else (
        getattr(qso, attr, "") or qso.extra.get(attr, ""))
    if hasattr(val, "strftime"):
        val = val.strftime("%H:%M:%S") if hasattr(val, "hour") \
            else val.strftime("%Y-%m-%d")
    elif isinstance(val, float):
        val = f"{val:.4f}"
    return str(val) if val else ""


class QsoTableModel(QAbstractTableModel):
    """One row per QSO; cells are formatted only when the view asks for them.

    The model sorts itself: a QSortFilterProxyModel calls into Python for
    every comparison, which is too slow for large logs.  The search hides
    rows in the view instead.
    """

    def __init__(self, columns: list[tuple[str, str]], parent=None) -> None:
        super().__init__(parent)
        self._columns = list(columns)       # (label, attr)
        self._rows: list[QSO] = []          # in the order shown
        self._sort_column = -1
        self._sort_order = Qt.SortOrder.AscendingOrder
        # Records by (call,band,mode,date,time) and by db id, and where
        # each one is.  Rows move whenever the model sorts.
        self._by_key: dict[tuple, QSO] = {}
        self._by_id: dict[int, QSO] = {}
        self._key_of: dict[int, tuple] = {}     # id(record) → registered key
        self._row_of: dict[int, int] = {}       # id(record) → row

    # -- Qt interface --------------------------------------------------

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal \
                or not 0 <= section < len(self._columns):
            return None
        label, attr = self._columns[section]
        if role == Qt.ItemDataRole.DisplayRole:
            return _SHORT_LABELS.get(attr, label)
        if role == Qt.ItemDataRole.ToolTipRole:
            return label
        if role == Qt.ItemDataRole.UserRole:
            return attr
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        qso = self._rows[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return qso
        attr = self._columns[index.column()][1]
        if role == Qt.ItemDataRole.DisplayRole:
            return _cell_text(qso, attr)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignCenter if attr in _SHORT_LABELS else None
        if role == Qt.ItemDataRole.ToolTipRole:
            if attr == "_source":
                return _cell_text(qso, attr).replace("+", "  +  ") or None
            if attr in _QSL_STATUS_ATTRS:
                mark = _QSL_MARKS.get(_cell_text(qso, attr).strip().upper())
                return mark[2] if mark else None
            return None
        return None

    def sort(self, column, order=Qt.SortOrder.AscendingOrder) -> None:
        self._sort_column, self._sort_order = column, order
        self.resort()

    # -- records -------------------------------------------------------

    def records(self) -> list[QSO]:
        """All records in the order shown."""
        return list(self._rows)

    def record(self, row: int) -> QSO:
        return self._rows[row]

    def row_of(self, record: QSO) -> int:
        """Row of a record of this model (as returned by find())."""
        return self._row_of[id(record)]

    def find(self, qso: QSO) -> QSO | None:
        """The record showing *qso*, even if a merge changed its call or mode."""
        if qso._db_id is not None and qso._db_id in self._by_id:
            return self._by_id[qso._db_id]
        shown = self._by_key.get(qso_key(qso))
        if shown is not None and qso._db_id is not None \
                and shown._db_id is not None:
            return None      # another record that looks the same
        return shown

    def resort(self) -> None:
        """Apply the chosen sort order; selection and hidden rows move along."""
        if not 0 <= self._sort_column < len(self._columns) or not self._rows:
            return
        attr = self._columns[self._sort_column][1]
        if attr == "qso_date":          # date and time together
            key = _date_sort_key
        else:
            def key(qso):
                return _cell_text(qso, attr)
        rows = sorted(
            self._rows, key=key,
            reverse=self._sort_order == Qt.SortOrder.DescendingOrder)
        if all(a is b for a, b in zip(rows, self._rows)):
            return
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        records = [self._rows[i.row()] for i in old]
        self._rows = rows
        self._index_rows()
        self.changePersistentIndexList(old, [
            self.index(self._row_of[id(q)], i.column())
            for i, q in zip(old, records)])
        self.layoutChanged.emit()

    def add(self, qsos: list[QSO]) -> None:
        if not qsos:
            return
        start = len(self._rows)
        self.beginInsertRows(QModelIndex(), start, start + len(qsos) - 1)
        for row, qso in enumerate(qsos, start):
            self._rows.append(qso)
            self._row_of[id(qso)] = row
            self._register(qso)
        self.endInsertRows()
        self.resort()

    def update(self, qso: QSO) -> bool:
        """Show *qso* in the row of its earlier state; the row stays put
        until resort() is called."""
        old = self.find(qso)
        if old is None:
            return False
        row = self._row_of.pop(id(old))
        self._forget(old)
        self._rows[row] = qso
        self._row_of[id(qso)] = row
        self._register(qso)
        self.dataChanged.emit(self.index(row, 0),
                              self.index(row, len(self._columns) - 1))
        return True

    def remove(self, records: list[QSO]) -> None:
        """Remove records of this model."""
        rows = sorted((self._row_of[id(q)] for q in records
                       if id(q) in self._row_of), reverse=True)
        while rows:                     # one signal per block of neighbours
            last = first = rows.pop(0)
            while rows and rows[0] == first - 1:
                first = rows.pop(0)
            self.beginRemoveRows(QModelIndex(), first, last)
            for qso in self._rows[first:last + 1]:
                del self._row_of[id(qso)]
                self._forget(qso)
            del self._rows[first:last + 1]
            self._index_rows()
            self.endRemoveRows()

    def clear(self) -> None:
        self.beginResetModel()
        self._rows = []
        for index in (self._by_key, self._by_id, self._key_of, self._row_of):
            index.clear()
        self.endResetModel()

    def set_columns(self, columns: list[tuple[str, str]]) -> None:
        self.beginResetModel()
        self._columns = list(columns)
        self._sort_column = -1      # the old number means another column now
        self.endResetModel()

    # -- internal ------------------------------------------------------

    def _index_rows(self) -> None:
        self._row_of = {id(q): row for row, q in enumerate(self._rows)}

    def _register(self, qso: QSO) -> None:
        # the key as it is now: the record may be changed in place later
        key = qso_key(qso)
        self._key_of[id(qso)] = key
        self._by_key[key] = qso
        if qso._db_id is not None:
            self._by_id[qso._db_id] = qso

    def _forget(self, qso: QSO) -> None:
        key = self._key_of.pop(id(qso), None)
        if self._by_key.get(key) is qso:
            del self._by_key[key]
        if self._by_id.get(qso._db_id) is qso:
            del self._by_id[qso._db_id]
