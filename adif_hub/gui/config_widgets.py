"""Widgets and helpers of the configuration dialog."""

from __future__ import annotations
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QListWidget, QListWidgetItem, QStackedWidget, QWidget, QHBoxLayout,
    QLineEdit, QPushButton,
)
from .file_dialog import ask_path


def _eye_icon(revealed: bool) -> QIcon:
    """Return a small eye icon — struck-through when ``revealed`` is True.

    Tries the XDG icon theme first (KDE / GNOME ship ``view-reveal`` /
    ``view-conceal``); falls back to a hand-painted pixmap on Windows and
    macOS so the toggle always has something visible to click.
    """
    themed = QIcon.fromTheme("view-reveal" if revealed else "view-conceal")
    if not themed.isNull():
        return themed
    pm = QPixmap(16, 16)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = p.pen()
    pen.setColor(QColor(90, 90, 90))
    pen.setWidth(1)
    p.setPen(pen)
    p.drawEllipse(1, 5, 14, 6)
    p.setBrush(QColor(60, 60, 60))
    p.drawEllipse(6, 6, 4, 4)
    if revealed:
        p.setBrush(Qt.BrushStyle.NoBrush)
        pen.setColor(QColor(200, 50, 50))
        pen.setWidth(2)
        p.setPen(pen)
        p.drawLine(2, 13, 14, 3)
    p.end()
    return QIcon(pm)


def _add_reveal_toggle(le: QLineEdit) -> None:
    """Attach an in-field show/hide action to a password QLineEdit.

    The line edit object is unchanged — callers keep calling ``.text()``
    on the same instance.  The action sits inside the field at the
    trailing edge and flips echo mode between Password and Normal.
    """
    le.setEchoMode(QLineEdit.EchoMode.Password)
    action = QAction(le)
    action.setCheckable(True)
    action.setIcon(_eye_icon(False))
    action.setToolTip("Passwort anzeigen")

    def _toggle(checked: bool) -> None:
        le.setEchoMode(
            QLineEdit.EchoMode.Normal if checked
            else QLineEdit.EchoMode.Password
        )
        action.setIcon(_eye_icon(checked))
        action.setToolTip("Passwort verbergen" if checked
                          else "Passwort anzeigen")

    action.toggled.connect(_toggle)
    le.addAction(action, QLineEdit.ActionPosition.TrailingPosition)


def _test_wavelog_connection(base_url: str, api_key: str,
                             station_profile_id: int,
                             verify_ssl: bool) -> tuple[bool, str]:
    """Try to reach Wavelog and authenticate. Returns (success, message)."""
    import json
    import ssl
    import urllib.error
    import urllib.request

    url = base_url.rstrip("/") + "/index.php/api/qso"
    # Minimal valid ADIF — Wavelog will reject the callsign but confirm auth
    test_adif = ("<CALL:6>TEST00<BAND:3>20m<MODE:3>SSB"
                 "<QSO_DATE:8>20000101<TIME_ON:6>000000<EOR>")
    payload = json.dumps({
        "key": api_key,
        "station_profile_id": str(station_profile_id),
        "type": "adif",
        "string": test_adif,
    }).encode("utf-8")

    ctx = ssl.create_default_context()
    if not verify_ssl:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json",
                 "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            http_status = resp.status
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        http_status = exc.code
    except ssl.SSLCertVerificationError as exc:
        return False, (
            f"SSL-Zertifikat ungültig:\n{exc}\n\n"
            "Tipp: 'SSL-Zertifikat prüfen' deaktivieren für selbstsignierte Zertifikate."
        )
    except ssl.SSLError as exc:
        return False, f"SSL-Fehler: {exc}"
    except OSError as exc:
        return False, f"Verbindungsfehler: {exc}"

    try:
        data = json.loads(body)
        status_str = str(data.get("status", "")).lower()
    except (json.JSONDecodeError, AttributeError):
        data = {}
        status_str = ""

    if http_status in (401, 403):
        return False, f"Authentifizierung fehlgeschlagen (HTTP {http_status}) — API-Key prüfen."
    if http_status == 404:
        return False, "Endpoint nicht gefunden (HTTP 404) — URL prüfen."
    if http_status >= 500:
        return False, f"Serverfehler (HTTP {http_status}): {body[:200]}"
    # Any 2xx with a recognisable Wavelog response → success
    if http_status in (200, 201) and status_str not in ("failed", "error"):
        detail = data.get("reason") or status_str or "OK"
        return True, (
            f"Verbindung erfolgreich (HTTP {http_status}).\n"
            f"Wavelog antwortet: {detail}"
        )
    reason = data.get("reason") or data.get("message") or body[:200]
    return False, f"Unerwartete Antwort (HTTP {http_status}): {reason}"


def _keep_unedited(old: dict, new: dict) -> dict:
    """Return *new* plus the settings of *old* that the dialog has no field for."""
    for section in ("sources", "outputs"):
        before, after = old.get(section) or {}, new[section]
        for name, value in before.items():
            if name not in after:
                after[name] = value
            elif isinstance(value, dict):
                after[name] = {**value, **after[name]}
    for section in ("sync", "logging"):
        new[section] = {**(old.get(section) or {}), **new[section]}

    files = {e.get("path"): e for e in (old.get("sources") or {}).get("adif_files", [])}
    new["sources"]["adif_files"] = [
        {**files.get(e.get("path"), {}), **e} for e in new["sources"]["adif_files"]]

    # The dialog only shows the first UDP target.
    targets = ((old.get("outputs") or {}).get("udp_feed") or {}).get("targets") or []
    if targets:
        shown = new["outputs"]["udp_feed"]["targets"][0]
        new["outputs"]["udp_feed"]["targets"] = [{**targets[0], **shown}, *targets[1:]]
    return new


class _SidePages(QWidget):
    """Pages with a grouped list on the left, so that all are visible."""

    def __init__(self) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.setFixedWidth(160)
        self.stack = QStackedWidget()
        layout.addWidget(self.list)
        layout.addWidget(self.stack, stretch=1)
        self.list.currentItemChanged.connect(self._show)

    def addGroup(self, title: str) -> None:
        item = QListWidgetItem(title)
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        self.list.addItem(item)

    def addTab(self, page: QWidget, title: str) -> None:
        item = QListWidgetItem("   " + title)
        item.setData(Qt.ItemDataRole.UserRole, self.stack.addWidget(page))
        self.list.addItem(item)
        if self.stack.count() == 1:
            self.list.setCurrentItem(item)

    def _show(self, item, _previous) -> None:
        if item is not None and item.data(Qt.ItemDataRole.UserRole) is not None:
            self.stack.setCurrentIndex(item.data(Qt.ItemDataRole.UserRole))


class _PathEdit(QWidget):
    """QLineEdit + Browse button for file paths."""

    def __init__(self, mode: str = "file", parent=None) -> None:
        super().__init__(parent)
        self._mode = mode
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._edit = QLineEdit()
        layout.addWidget(self._edit)
        btn = QPushButton("…")
        btn.setFixedWidth(28)
        btn.clicked.connect(self._browse)
        layout.addWidget(btn)

    def _browse(self) -> None:
        if self._mode == "dir":
            path = ask_path(self, "Ordner auswählen", self._edit.text(), "dir")
        else:
            path = ask_path(self, "Datei auswählen", self._edit.text())
        if path:
            self._edit.setText(path)

    def text(self) -> str:
        return self._edit.text()

    def setText(self, t: str) -> None:
        self._edit.setText(t)

    def setPlaceholderText(self, t: str) -> None:
        self._edit.setPlaceholderText(t)
