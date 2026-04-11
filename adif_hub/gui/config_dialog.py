"""Configuration dialog — edit all source/output settings from the GUI."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QTabWidget, QWidget,
    QFormLayout, QVBoxLayout, QHBoxLayout,
    QLineEdit, QCheckBox, QSpinBox, QDoubleSpinBox,
    QFileDialog, QPushButton, QLabel, QGroupBox,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QAbstractItemView, QComboBox, QMessageBox,
)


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


def _test_hamlogeu_connection(username: str, password: str) -> tuple[bool, str]:
    """Send a minimal test QSO to HamLog.eu. Returns (success, message)."""
    import urllib.error
    import urllib.parse
    import urllib.request

    _API_URL = "https://www.hamlog.eu/api/qso/upload/"
    _USER_AGENT = "ADIF-Hub/0.1 (github.com/tilde1970/adif-hub)"
    # Minimal ADIF record — use a clearly fake callsign
    test_adif = ("<CALL:6>TEST00<BAND:3>20m<MODE:3>SSB"
                 "<QSO_DATE:8>20000101<TIME_ON:6>000000<EOR>")
    params = urllib.parse.urlencode({
        "user": username,
        "pwd":  password,
        "adif": test_adif,
    })
    req = urllib.request.Request(
        _API_URL,
        data=params.encode(),
        method="POST",
        headers={"User-Agent": _USER_AGENT},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body        = resp.read().decode("utf-8", errors="replace").strip()
            http_status = resp.status
    except urllib.error.HTTPError as exc:
        body        = exc.read().decode("utf-8", errors="replace").strip()
        http_status = exc.code
    except OSError as exc:
        return False, f"Verbindungsfehler: {exc}"

    body_lower = body.lower()
    if http_status in (401, 403) or "invalid" in body_lower or \
            "password" in body_lower or "auth" in body_lower:
        return False, f"Authentifizierung fehlgeschlagen (HTTP {http_status}):\n{body[:300]}"
    if http_status in (200, 201):
        return True, (
            f"Verbindung erfolgreich (HTTP {http_status}).\n"
            f"Server antwortet: {body[:200] or '(leer)'}"
        )
    return False, f"Unerwartete Antwort (HTTP {http_status}):\n{body[:300]}"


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
        start = self._edit.text() or str(Path.home())
        if self._mode == "dir":
            path = QFileDialog.getExistingDirectory(self, "Select directory", start)
        else:
            path, _ = QFileDialog.getOpenFileName(
                self, "Select file", start,
                "ADIF files (*.adi *.adif);;All files (*)"
            )
        if path:
            self._edit.setText(path)

    def text(self) -> str:
        return self._edit.text()

    def setText(self, t: str) -> None:
        self._edit.setText(t)

    def setPlaceholderText(self, t: str) -> None:
        self._edit.setPlaceholderText(t)


# ---------------------------------------------------------------------------

class ConfigDialog(QDialog):
    """Modal dialog for editing adif_hub configuration."""

    def __init__(self, config: dict, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ADIF Hub — Configuration")
        self.setMinimumWidth(560)
        self._cfg = config
        self._build_ui()
        self._load(config)

    # ------------------------------------------------------------------
    # Build
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        tabs = QTabWidget()
        root.addWidget(tabs)

        tabs.addTab(self._tab_wsjtx(),        "WSJT-X")
        tabs.addTab(self._tab_mshv(),         "MSHV")
        tabs.addTab(self._tab_fldigi(),       "FLdigi")
        tabs.addTab(self._tab_adif_files(),   "ADIF-Dateien")
        tabs.addTab(self._tab_cqrlog(),       "CQRLOG")
        tabs.addTab(self._tab_qlog(),         "QLog")
        tabs.addTab(self._tab_log4om(),       "Log4OM")
        tabs.addTab(self._tab_lotw(),         "LoTW")
        tabs.addTab(self._tab_eqsl(),         "eQSL")
        tabs.addTab(self._tab_clublog(),      "Club Log")
        tabs.addTab(self._tab_qrz_logbook(),  "QRZ.com")
        tabs.addTab(self._tab_hamqth(),       "HamQTH")
        tabs.addTab(self._tab_hamlogeu(),     "HamLog.eu")
        tabs.addTab(self._tab_hrdlog(),       "HRDLog.net")
        tabs.addTab(self._tab_wavelog(),      "Wavelog")
        tabs.addTab(self._tab_outputs(),      "Ausgaben")
        tabs.addTab(self._tab_peer_sync(),    "Peer Sync")
        tabs.addTab(self._tab_logging(),      "Logging")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    # ------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------

    def _tab_wsjtx(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        udp_box = QGroupBox("UDP-Quelle (Live QSOs)")
        form = QFormLayout(udp_box)
        self._wsjtx_enabled = QCheckBox("Aktivieren")
        form.addRow(self._wsjtx_enabled)
        self._wsjtx_host = QLineEdit()
        self._wsjtx_host.setPlaceholderText("0.0.0.0")
        form.addRow("Listen host:", self._wsjtx_host)
        self._wsjtx_port = QSpinBox()
        self._wsjtx_port.setRange(1024, 65535)
        form.addRow("UDP port:", self._wsjtx_port)
        layout.addWidget(udp_box)

        adif_box = QGroupBox("ADIF-Logdatei (wsjtx_log.adi)")
        af = QFormLayout(adif_box)
        self._wsjtx_adif_enabled = QCheckBox("Aktivieren (Datei beobachten)")
        af.addRow(self._wsjtx_adif_enabled)
        self._wsjtx_adif_path = _PathEdit()
        self._wsjtx_adif_path.setPlaceholderText(
            "~/.local/share/WSJT-X/wsjtx_log.adi")
        af.addRow("Pfad:", self._wsjtx_adif_path)
        af.addRow(QLabel(
            "<small>Neue QSOs werden erkannt sobald WSJT-X sie anhängt.</small>"
        ))
        layout.addWidget(adif_box)
        layout.addStretch()
        return w

    def _tab_mshv(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        udp_box = QGroupBox("UDP-Quelle (Live QSOs)")
        form = QFormLayout(udp_box)
        self._mshv_enabled = QCheckBox("Aktivieren")
        form.addRow(self._mshv_enabled)
        self._mshv_host = QLineEdit()
        self._mshv_host.setPlaceholderText("0.0.0.0")
        form.addRow("Listen host:", self._mshv_host)
        self._mshv_port = QSpinBox()
        self._mshv_port.setRange(1024, 65535)
        form.addRow("UDP port:", self._mshv_port)
        form.addRow(QLabel(
            "<small>UDP-Port in MSHV: Extras → Einstellungen → Netzwerk.<br>"
            "Falls WSJT-X gleichzeitig läuft, einen anderen Port verwenden (z.B. 2238).</small>"
        ))
        layout.addWidget(udp_box)

        adif_box = QGroupBox("ADIF-Logdatei (mshvlog.adi)")
        af = QFormLayout(adif_box)
        self._mshv_adif_enabled = QCheckBox("Aktivieren (Datei beobachten)")
        af.addRow(self._mshv_adif_enabled)
        self._mshv_adif_path = _PathEdit()
        self._mshv_adif_path.setPlaceholderText(
            "~/MSHV/log/mshvlog.adi")
        af.addRow("Pfad:", self._mshv_adif_path)
        af.addRow(QLabel(
            "<small>Neue QSOs werden erkannt sobald MSHV sie anhängt.</small>"
        ))
        layout.addWidget(adif_box)
        layout.addStretch()
        return w

    def _tab_fldigi(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self._fldigi_enabled = QCheckBox("FLdigi Datei-Watch aktivieren")
        form.addRow(self._fldigi_enabled)
        self._fldigi_path = _PathEdit()
        self._fldigi_path.setPlaceholderText("~/.fldigi/logs/fldigi.adif")
        form.addRow("ADIF-Logpfad:", self._fldigi_path)
        self._fldigi_interval = QDoubleSpinBox()
        self._fldigi_interval.setRange(0.1, 60.0)
        self._fldigi_interval.setSuffix(" s")
        form.addRow("Poll-Intervall:", self._fldigi_interval)
        return w

    def _tab_adif_files(self) -> QWidget:
        """Tab für beliebige ADIF-Dateien (Import oder Watch)."""
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.addWidget(QLabel(
            "Hier koennen beliebige ADIF-Dateien hinzugefuegt werden.\n"
            "Modus 'Import': einmalig beim Start einlesen.\n"
            "Modus 'Watch': laufend auf neue Eintraege pruefen."
        ))

        self._adif_table = QTableWidget(0, 3)
        self._adif_table.setHorizontalHeaderLabels(["Aktiv", "Pfad", "Modus"])
        self._adif_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch)
        self._adif_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents)
        self._adif_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents)
        self._adif_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self._adif_table.verticalHeader().setVisible(False)
        layout.addWidget(self._adif_table)

        btn_row = QHBoxLayout()
        add_btn = QPushButton("+ Hinzufügen")
        add_btn.clicked.connect(self._adif_add_row)
        btn_row.addWidget(add_btn)
        remove_btn = QPushButton("− Entfernen")
        remove_btn.clicked.connect(self._adif_remove_row)
        btn_row.addWidget(remove_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)
        return w

    def _tab_cqrlog(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self._cqrlog_enabled = QCheckBox("CQRLOG MySQL-Quelle aktivieren")
        form.addRow(self._cqrlog_enabled)
        self._cqrlog_host = QLineEdit()
        self._cqrlog_host.setPlaceholderText("127.0.0.1")
        form.addRow("Host:", self._cqrlog_host)
        self._cqrlog_port = QSpinBox()
        self._cqrlog_port.setRange(1, 65535)
        form.addRow("Port:", self._cqrlog_port)
        self._cqrlog_user = QLineEdit()
        self._cqrlog_user.setPlaceholderText("cqrlog")
        form.addRow("User:", self._cqrlog_user)
        self._cqrlog_pass = QLineEdit()
        self._cqrlog_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._cqrlog_pass.setPlaceholderText("Passwort")
        form.addRow("Passwort:", self._cqrlog_pass)
        self._cqrlog_db = QLineEdit()
        self._cqrlog_db.setPlaceholderText("cqrlog")
        form.addRow("Datenbank:", self._cqrlog_db)
        self._cqrlog_interval = QDoubleSpinBox()
        self._cqrlog_interval.setRange(1.0, 300.0)
        self._cqrlog_interval.setSuffix(" s")
        form.addRow("Poll-Intervall:", self._cqrlog_interval)
        return w

    def _tab_qlog(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self._qlog_enabled = QCheckBox("QLog SQLite-Quelle aktivieren")
        form.addRow(self._qlog_enabled)
        self._qlog_path = _PathEdit()
        self._qlog_path.setPlaceholderText(
            "~/.local/share/hamradio/QLog/qlog.db")
        form.addRow("DB-Pfad:", self._qlog_path)
        self._qlog_interval = QDoubleSpinBox()
        self._qlog_interval.setRange(1.0, 300.0)
        self._qlog_interval.setSuffix(" s")
        form.addRow("Poll-Intervall:", self._qlog_interval)
        return w

    def _tab_log4om(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.addWidget(QLabel(
            "<small>Log4OM 2 speichert das Logbuch in einer SQLite-Datei (.SQLite).<br>"
            "Die Datei liegt typischerweise unter:<br>"
            "<tt>C:\\Users\\&lt;Name&gt;\\Documents\\Log4OM2\\Logs\\</tt></small>"
        ))
        form = QFormLayout()
        self._log4om_enabled = QCheckBox("Log4OM 2 SQLite-Quelle aktivieren")
        form.addRow(self._log4om_enabled)
        self._log4om_path = _PathEdit()
        self._log4om_path.setPlaceholderText(
            "Pfad zur Log4OM-Datenbankdatei (.SQLite)")
        form.addRow("DB-Pfad:", self._log4om_path)
        self._log4om_table = QLineEdit()
        self._log4om_table.setPlaceholderText(
            "leer lassen für automatische Erkennung")
        form.addRow("Tabellenname:", self._log4om_table)
        self._log4om_interval = QDoubleSpinBox()
        self._log4om_interval.setRange(1.0, 300.0)
        self._log4om_interval.setSuffix(" s")
        form.addRow("Poll-Intervall:", self._log4om_interval)
        layout.addLayout(form)
        layout.addStretch()
        return w

    def _tab_qrz_logbook(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        src_box = QGroupBox("QRZ.com Logbuch — Abruf (Input)")
        sf = QFormLayout(src_box)
        self._qrz_lb_enabled = QCheckBox("QRZ.com Logbuch-Abruf aktivieren")
        sf.addRow(self._qrz_lb_enabled)
        self._qrz_lb_key = QLineEdit()
        self._qrz_lb_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._qrz_lb_key.setPlaceholderText("API-Key (QRZ.com → Logbuch → API Key)")
        sf.addRow("API-Key:", self._qrz_lb_key)
        self._qrz_lb_call = QLineEdit()
        self._qrz_lb_call.setPlaceholderText("Dein Rufzeichen (nur zur Anzeige)")
        sf.addRow("Rufzeichen:", self._qrz_lb_call)
        self._qrz_lb_hours = QDoubleSpinBox()
        self._qrz_lb_hours.setRange(0.5, 168.0)
        self._qrz_lb_hours.setSuffix(" h")
        sf.addRow("Abruf alle:", self._qrz_lb_hours)
        sf.addRow(QLabel("<small><b>Rufzeichen-Lookup</b> (Rechtsklickmenü) — "
                         "erfordert QRZ.com XML-Abo:</small>"))
        self._qrz_lb_user = QLineEdit()
        self._qrz_lb_user.setPlaceholderText("QRZ.com Benutzername")
        sf.addRow("Benutzername:", self._qrz_lb_user)
        self._qrz_lb_pass_xml = QLineEdit()
        self._qrz_lb_pass_xml.setEchoMode(QLineEdit.EchoMode.Password)
        self._qrz_lb_pass_xml.setPlaceholderText("QRZ.com Passwort")
        sf.addRow("Passwort:", self._qrz_lb_pass_xml)
        layout.addWidget(src_box)

        up_box = QGroupBox("QRZ.com Logbuch — Upload (Output)")
        uf = QFormLayout(up_box)
        self._qrz_up_enabled = QCheckBox("QRZ.com Upload aktivieren")
        uf.addRow(self._qrz_up_enabled)
        uf.addRow(QLabel(
            "<small>Nutzt denselben API-Key wie der Abruf oben.</small>"))
        layout.addWidget(up_box)

        layout.addStretch()
        return w

    def _tab_hamqth(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        ul_box = QGroupBox("HamQTH — Upload")
        hf = QFormLayout(ul_box)
        self._hq_enabled = QCheckBox("HamQTH Upload aktivieren")
        hf.addRow(self._hq_enabled)
        self._hq_user = QLineEdit()
        self._hq_user.setPlaceholderText("HamQTH Benutzername")
        hf.addRow("Benutzername:", self._hq_user)
        self._hq_pass = QLineEdit()
        self._hq_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._hq_pass.setPlaceholderText("HamQTH Passwort")
        hf.addRow("Passwort:", self._hq_pass)
        self._hq_call = QLineEdit()
        self._hq_call.setPlaceholderText("Dein Rufzeichen")
        hf.addRow("Rufzeichen:", self._hq_call)
        hf.addRow(QLabel(
            "<small>Dieselben Zugangsdaten werden auch für den "
            "Rufzeichen-Lookup (Rechtsklickmenü) verwendet.</small>"
        ))
        layout.addWidget(ul_box)
        layout.addStretch()
        return w

    def _tab_hamlogeu(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        ul_box = QGroupBox("HamLog.eu — Upload")
        hf = QFormLayout(ul_box)
        self._hleu_enabled = QCheckBox("HamLog.eu Upload aktivieren")
        hf.addRow(self._hleu_enabled)
        self._hleu_user = QLineEdit()
        self._hleu_user.setPlaceholderText("HamLog.eu Rufzeichen (Login-Callsign)")
        hf.addRow("Rufzeichen:", self._hleu_user)
        self._hleu_pass = QLineEdit()
        self._hleu_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._hleu_pass.setPlaceholderText("HamLog.eu Passwort")
        hf.addRow("Passwort:", self._hleu_pass)
        self._hleu_call = QLineEdit()
        self._hleu_call.setPlaceholderText("Dein Rufzeichen")
        hf.addRow("Rufzeichen:", self._hleu_call)
        self._hleu_delay = QDoubleSpinBox()
        self._hleu_delay.setRange(0.1, 10.0)
        self._hleu_delay.setSingleStep(0.5)
        self._hleu_delay.setSuffix(" s")
        self._hleu_delay.setDecimals(1)
        self._hleu_delay.setValue(1.5)
        self._hleu_delay.setToolTip(
            "Pause zwischen zwei Uploads beim Bulk-Sync (Standard: 1,5 s).\n"
            "Live-QSOs werden immer sofort gesendet.")
        hf.addRow("Pause Bulk-Upload:", self._hleu_delay)
        self._hleu_test_btn = QPushButton("Verbindung testen")
        self._hleu_test_btn.clicked.connect(self._on_test_hamlogeu)
        hf.addRow(self._hleu_test_btn)
        layout.addWidget(ul_box)
        layout.addStretch()
        return w

    def _tab_hrdlog(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        box = QGroupBox("HRDLog.net — Upload")
        hf = QFormLayout(box)
        self._hrdlog_enabled = QCheckBox("HRDLog.net Upload aktivieren")
        hf.addRow(self._hrdlog_enabled)
        self._hrdlog_call = QLineEdit()
        self._hrdlog_call.setPlaceholderText("Dein Rufzeichen")
        hf.addRow("Rufzeichen:", self._hrdlog_call)
        self._hrdlog_code = QLineEdit()
        self._hrdlog_code.setEchoMode(QLineEdit.EchoMode.Password)
        self._hrdlog_code.setPlaceholderText(
            "Upload-Code aus HRDLog.net Profil → \"Resend my code\"")
        hf.addRow("Upload-Code:", self._hrdlog_code)
        self._hrdlog_delay = QDoubleSpinBox()
        self._hrdlog_delay.setRange(0.1, 10.0)
        self._hrdlog_delay.setSingleStep(0.5)
        self._hrdlog_delay.setSuffix(" s")
        self._hrdlog_delay.setDecimals(1)
        self._hrdlog_delay.setValue(1.5)
        self._hrdlog_delay.setToolTip(
            "Pause zwischen zwei Uploads beim Bulk-Sync (Standard: 0,5 s).\n"
            "Live-QSOs werden immer sofort gesendet.")
        hf.addRow("Pause Bulk-Upload:", self._hrdlog_delay)
        layout.addWidget(box)
        layout.addStretch()
        return w

    def _tab_wavelog(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        wl_box = QGroupBox("Wavelog — Upload")
        wl = QFormLayout(wl_box)
        self._out_wl_enabled = QCheckBox("Wavelog Upload aktivieren")
        wl.addRow(self._out_wl_enabled)
        self._out_wl_url = QLineEdit()
        self._out_wl_url.setPlaceholderText("https://wavelog.example.com")
        wl.addRow("URL:", self._out_wl_url)
        self._out_wl_key = QLineEdit()
        self._out_wl_key.setPlaceholderText("API-Key")
        wl.addRow("API-Key:", self._out_wl_key)
        self._out_wl_station = QSpinBox()
        self._out_wl_station.setRange(1, 9999)
        wl.addRow("Station Profile ID:", self._out_wl_station)
        self._out_wl_verify_ssl = QCheckBox(
            "SSL-Zertifikat prüfen  (deaktivieren bei selbstsignierten Zertifikaten)")
        self._out_wl_verify_ssl.setChecked(True)
        wl.addRow(self._out_wl_verify_ssl)
        from PyQt6.QtWidgets import QDoubleSpinBox
        self._out_wl_delay = QDoubleSpinBox()
        self._out_wl_delay.setRange(0.1, 10.0)
        self._out_wl_delay.setSingleStep(0.5)
        self._out_wl_delay.setSuffix(" s")
        self._out_wl_delay.setDecimals(1)
        self._out_wl_delay.setValue(1.0)
        self._out_wl_delay.setToolTip(
            "Pause zwischen zwei Uploads (Standard: 1,0 s).\n"
            "Bei HTTP-500-Fehlern erhöhen (z.B. 2,0 s).")
        wl.addRow("Pause zwischen Uploads:", self._out_wl_delay)
        self._wl_test_btn = QPushButton("Verbindung testen")
        self._wl_test_btn.clicked.connect(self._on_test_wavelog)
        wl.addRow(self._wl_test_btn)
        layout.addWidget(wl_box)
        layout.addStretch()
        return w

    def _tab_lotw(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        dl_box = QGroupBox("LoTW — Abruf (bestätigte QSLs)")
        lf = QFormLayout(dl_box)
        self._lotw_enabled = QCheckBox("LoTW-Abruf aktivieren")
        lf.addRow(self._lotw_enabled)
        self._lotw_user = QLineEdit()
        self._lotw_user.setPlaceholderText("Rufzeichen / LoTW-Benutzername")
        lf.addRow("Benutzername:", self._lotw_user)
        self._lotw_pass = QLineEdit()
        self._lotw_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._lotw_pass.setPlaceholderText("LoTW-Passwort")
        lf.addRow("Passwort:", self._lotw_pass)
        self._lotw_days = QSpinBox()
        self._lotw_days.setRange(1, 3650)
        self._lotw_days.setSuffix(" Tage")
        lf.addRow("Abrufen seit:", self._lotw_days)
        self._lotw_hours = QDoubleSpinBox()
        self._lotw_hours.setRange(0.5, 168.0)
        self._lotw_hours.setSuffix(" h")
        lf.addRow("Alle:", self._lotw_hours)
        layout.addWidget(dl_box)

        ul_box = QGroupBox("LoTW — Upload (via tqsl)")
        lu = QFormLayout(ul_box)
        self._out_lotw_enabled = QCheckBox("LoTW-Upload aktivieren")
        lu.addRow(self._out_lotw_enabled)
        self._out_lotw_loc = QLineEdit()
        self._out_lotw_loc.setPlaceholderText("Home")
        lu.addRow("Station location:", self._out_lotw_loc)
        self._out_tqsl_path = _PathEdit()
        self._out_tqsl_path.setPlaceholderText("tqsl")
        lu.addRow("tqsl-Pfad:", self._out_tqsl_path)
        layout.addWidget(ul_box)

        layout.addStretch()
        return w

    def _tab_eqsl(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        eqsl_box = QGroupBox("eQSL — Abruf (bestätigte QSLs)")
        ef = QFormLayout(eqsl_box)
        self._eqsl_enabled = QCheckBox("eQSL-Abruf aktivieren")
        ef.addRow(self._eqsl_enabled)
        self._eqsl_user = QLineEdit()
        self._eqsl_user.setPlaceholderText("Rufzeichen / eQSL-Benutzername")
        ef.addRow("Benutzername:", self._eqsl_user)
        self._eqsl_pass = QLineEdit()
        self._eqsl_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._eqsl_pass.setPlaceholderText("eQSL-Passwort")
        ef.addRow("Passwort:", self._eqsl_pass)
        self._eqsl_days = QSpinBox()
        self._eqsl_days.setRange(1, 3650)
        self._eqsl_days.setSuffix(" Tage")
        ef.addRow("Abrufen seit:", self._eqsl_days)
        self._eqsl_hours = QDoubleSpinBox()
        self._eqsl_hours.setRange(0.5, 168.0)
        self._eqsl_hours.setSuffix(" h")
        ef.addRow("Alle:", self._eqsl_hours)
        layout.addWidget(eqsl_box)
        layout.addStretch()
        return w

    def _tab_clublog(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        dl_box = QGroupBox("Club Log — Abruf (Upload-Status synchronisieren)")
        cf = QFormLayout(dl_box)
        self._cl_src_enabled = QCheckBox("Club Log Abruf aktivieren")
        cf.addRow(self._cl_src_enabled)
        cf.addRow(QLabel(
            "<small>Holt hochgeladene QSOs von Club Log und setzt "
            "clublog_qso_upload_status = Y für passende Einträge.</small>"
        ))
        self._cl_src_days = QSpinBox()
        self._cl_src_days.setRange(1, 3650)
        self._cl_src_days.setSuffix(" Tage")
        cf.addRow("Abrufen seit:", self._cl_src_days)
        self._cl_src_hours = QDoubleSpinBox()
        self._cl_src_hours.setRange(0.5, 168.0)
        self._cl_src_hours.setSuffix(" h")
        cf.addRow("Alle:", self._cl_src_hours)
        layout.addWidget(dl_box)

        ul_box = QGroupBox("Club Log — Upload (Echtzeit)")
        uf = QFormLayout(ul_box)
        self._cl_enabled = QCheckBox("Club Log Upload aktivieren")
        uf.addRow(self._cl_enabled)
        self._cl_key = QLineEdit()
        self._cl_key.setEchoMode(QLineEdit.EchoMode.Password)
        self._cl_key.setPlaceholderText("Club Log API-Key")
        uf.addRow("API-Key:", self._cl_key)
        self._cl_email = QLineEdit()
        self._cl_email.setPlaceholderText("E-Mail-Adresse")
        uf.addRow("E-Mail:", self._cl_email)
        self._cl_pass = QLineEdit()
        self._cl_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._cl_pass.setPlaceholderText("Club Log Passwort")
        uf.addRow("Passwort:", self._cl_pass)
        self._cl_call = QLineEdit()
        self._cl_call.setPlaceholderText("Dein Rufzeichen")
        uf.addRow("Rufzeichen:", self._cl_call)
        layout.addWidget(ul_box)

        layout.addStretch()
        return w

    def _tab_outputs(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        adif_box = QGroupBox("ADIF-Ausgabedatei")
        af = QFormLayout(adif_box)
        self._out_adif_enabled = QCheckBox("Aktivieren")
        af.addRow(self._out_adif_enabled)
        self._out_adif_path = _PathEdit()
        self._out_adif_path.setPlaceholderText("~/adif_hub_log.adi")
        af.addRow("Dateipfad:", self._out_adif_path)
        layout.addWidget(adif_box)

        udp_box = QGroupBox("UDP Echtzeit-Feed")
        uf = QFormLayout(udp_box)
        self._out_udp_enabled = QCheckBox("Aktivieren")
        uf.addRow(self._out_udp_enabled)
        self._out_udp_host = QLineEdit()
        self._out_udp_host.setPlaceholderText("127.0.0.1")
        uf.addRow("Ziel-Host:", self._out_udp_host)
        self._out_udp_port = QSpinBox()
        self._out_udp_port.setRange(1024, 65535)
        uf.addRow("Ziel-Port:", self._out_udp_port)
        layout.addWidget(udp_box)

        uaac_box = QGroupBox("UAAC Export")
        ua = QFormLayout(uaac_box)
        self._out_uaac_enabled = QCheckBox("Aktivieren")
        ua.addRow(self._out_uaac_enabled)
        self._out_uaac_path = _PathEdit()
        self._out_uaac_path.setPlaceholderText("~/adif_hub_uaac.adi")
        ua.addRow("Dateipfad:", self._out_uaac_path)
        self._out_uaac_min_sources = QSpinBox()
        self._out_uaac_min_sources.setRange(0, 10)
        self._out_uaac_min_sources.setSpecialValueText("Alle")
        self._out_uaac_min_sources.setToolTip(
            "Nur QSOs exportieren die von mindestens N Quellen gemeldet wurden.\n"
            "0 = alle QSOs exportieren."
        )
        ua.addRow("Mindestquellen:", self._out_uaac_min_sources)
        layout.addWidget(uaac_box)

        layout.addStretch()
        return w

    def _tab_peer_sync(self) -> QWidget:
        from PyQt6.QtWidgets import QTextEdit
        from ..sync.peer import key_file_path
        w = QWidget()
        layout = QVBoxLayout(w)

        srv_box = QGroupBox("Sync-Server (eingehende Verbindungen)")
        sf = QFormLayout(srv_box)
        self._sync_server_enabled = QCheckBox("Aktivieren")
        sf.addRow(self._sync_server_enabled)
        self._sync_server_port = QSpinBox()
        self._sync_server_port.setRange(1024, 65535)
        self._sync_server_port.setValue(7373)
        sf.addRow("Port:", self._sync_server_port)
        layout.addWidget(srv_box)

        peer_box = QGroupBox("Peer (ausgehende Verbindung / Sync auslösen)")
        pf = QFormLayout(peer_box)
        self._sync_peer_host = QLineEdit()
        self._sync_peer_host.setPlaceholderText("192.168.1.100")
        pf.addRow("IP / Hostname:", self._sync_peer_host)
        self._sync_peer_port = QSpinBox()
        self._sync_peer_port.setRange(1024, 65535)
        self._sync_peer_port.setValue(7373)
        pf.addRow("Port:", self._sync_peer_port)
        layout.addWidget(peer_box)

        key_box = QGroupBox("Gemeinsamer Schlüssel")
        kl = QVBoxLayout(key_box)
        key_info = QLabel(
            f"Der Schlüssel wird automatisch generiert und in\n"
            f"{key_file_path()}\ngespeichert.\n\n"
            "Kopiere diese Datei auf den anderen Rechner damit beide\n"
            "Instanzen miteinander kommunizieren können."
        )
        key_info.setWordWrap(True)
        kl.addWidget(key_info)
        layout.addWidget(key_box)

        layout.addStretch()
        return w

    def _tab_logging(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self._log_level = QComboBox()
        self._log_level.addItems(["DEBUG", "INFO", "WARNING", "ERROR"])
        form.addRow("Log-Level:", self._log_level)
        self._log_file = _PathEdit()
        self._log_file.setPlaceholderText("~/adif_hub.log")
        form.addRow("Log-Datei:", self._log_file)
        return w

    # ------------------------------------------------------------------
    # ADIF-Tabelle Helpers
    # ------------------------------------------------------------------

    def _adif_add_row(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "ADIF-Datei auswählen", str(Path.home()),
            "ADIF files (*.adi *.adif);;All files (*)"
        )
        if not path:
            return
        self._adif_insert_row(enabled=True, path=path, one_shot=True)

    def _adif_remove_row(self) -> None:
        rows = {i.row() for i in self._adif_table.selectedItems()}
        for row in sorted(rows, reverse=True):
            self._adif_table.removeRow(row)

    def _adif_insert_row(self, enabled: bool, path: str, one_shot: bool) -> None:
        row = self._adif_table.rowCount()
        self._adif_table.insertRow(row)

        chk = QCheckBox()
        chk.setChecked(enabled)
        chk_widget = QWidget()
        chk_layout = QHBoxLayout(chk_widget)
        chk_layout.addWidget(chk)
        chk_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chk_layout.setContentsMargins(0, 0, 0, 0)
        self._adif_table.setCellWidget(row, 0, chk_widget)

        self._adif_table.setItem(row, 1, QTableWidgetItem(path))

        mode_combo = QComboBox()
        mode_combo.addItems(["Import (einmalig)", "Watch (laufend)"])
        mode_combo.setCurrentIndex(0 if one_shot else 1)
        self._adif_table.setCellWidget(row, 2, mode_combo)

    def _adif_get_rows(self) -> list[dict]:
        result = []
        for row in range(self._adif_table.rowCount()):
            chk_w = self._adif_table.cellWidget(row, 0)
            chk = chk_w.findChild(QCheckBox)
            path_item = self._adif_table.item(row, 1)
            combo = self._adif_table.cellWidget(row, 2)
            if not path_item or not path_item.text().strip():
                continue
            result.append({
                "enabled": chk.isChecked() if chk else False,
                "path": path_item.text().strip(),
                "one_shot": combo.currentIndex() == 0 if combo else True,
            })
        return result

    # ------------------------------------------------------------------
    # Load / Save
    # ------------------------------------------------------------------

    @staticmethod
    def _set(widget, value) -> None:
        """Set widget text/value only when explicitly present in config."""
        if value is None:
            return
        if hasattr(widget, "setValue"):
            widget.setValue(value)
        elif hasattr(widget, "setChecked"):
            widget.setChecked(value)
        elif hasattr(widget, "setText"):
            widget.setText(str(value))

    def _load(self, cfg: dict) -> None:
        src = cfg.get("sources", {})
        out = cfg.get("outputs", {})
        log_cfg = cfg.get("logging", {})

        # WSJT-X UDP
        w = src.get("wsjtx", {})
        self._wsjtx_enabled.setChecked(w.get("enabled", True))
        self._set(self._wsjtx_host, w.get("host"))
        self._wsjtx_port.setValue(w.get("port", 2237))

        # WSJT-X ADIF
        wa = src.get("wsjtx_adif", {})
        self._wsjtx_adif_enabled.setChecked(wa.get("enabled", False))
        self._set(self._wsjtx_adif_path, wa.get("path"))

        # MSHV UDP
        m = src.get("mshv", {})
        self._mshv_enabled.setChecked(m.get("enabled", False))
        self._set(self._mshv_host, m.get("host"))
        self._mshv_port.setValue(m.get("port", 2237))

        # MSHV ADIF
        ma = src.get("mshv_adif", {})
        self._mshv_adif_enabled.setChecked(ma.get("enabled", False))
        self._set(self._mshv_adif_path, ma.get("path"))

        # FLdigi
        f = src.get("fldigi", {})
        self._fldigi_enabled.setChecked(f.get("enabled", False))
        self._set(self._fldigi_path, f.get("log_path"))
        self._fldigi_interval.setValue(f.get("poll_interval", 1.0))

        # ADIF files
        for entry in src.get("adif_files", []):
            self._adif_insert_row(
                enabled=entry.get("enabled", True),
                path=entry.get("path", ""),
                one_shot=entry.get("one_shot", True),
            )

        # CQRLOG
        c = src.get("cqrlog", {})
        self._cqrlog_enabled.setChecked(c.get("enabled", False))
        self._set(self._cqrlog_host, c.get("host"))
        self._cqrlog_port.setValue(c.get("port", 3306))
        self._set(self._cqrlog_user, c.get("user"))
        self._set(self._cqrlog_pass, c.get("password"))
        self._set(self._cqrlog_db,   c.get("database"))
        self._cqrlog_interval.setValue(c.get("poll_interval", 5.0))

        # QLog
        q = src.get("qlog", {})
        self._qlog_enabled.setChecked(q.get("enabled", False))
        self._set(self._qlog_path, q.get("db_path"))
        self._qlog_interval.setValue(q.get("poll_interval", 5.0))

        # LoTW
        lt = src.get("lotw", {})
        self._lotw_enabled.setChecked(lt.get("enabled", False))
        self._set(self._lotw_user, lt.get("username"))
        self._set(self._lotw_pass, lt.get("password"))
        self._lotw_days.setValue(lt.get("since_days", 30))
        self._lotw_hours.setValue(lt.get("poll_hours", 6.0))

        # eQSL
        eq = src.get("eqsl", {})
        self._eqsl_enabled.setChecked(eq.get("enabled", False))
        self._set(self._eqsl_user, eq.get("username"))
        self._set(self._eqsl_pass, eq.get("password"))
        self._eqsl_days.setValue(eq.get("since_days", 30))
        self._eqsl_hours.setValue(eq.get("poll_hours", 6.0))

        # Club Log source
        cl_src = src.get("clublog", {})
        self._cl_src_enabled.setChecked(cl_src.get("enabled", False))
        self._cl_src_days.setValue(cl_src.get("since_days", 30))
        self._cl_src_hours.setValue(cl_src.get("poll_hours", 6.0))

        # Log4OM
        l4 = src.get("log4om", {})
        self._log4om_enabled.setChecked(l4.get("enabled", False))
        self._set(self._log4om_path, l4.get("db_path"))
        self._set(self._log4om_table, l4.get("table_name"))
        self._log4om_interval.setValue(l4.get("poll_interval", 5.0))

        # QRZ.com Logbook (source)
        qrz_lb = src.get("qrz_logbook", {})
        self._qrz_lb_enabled.setChecked(qrz_lb.get("enabled", False))
        self._set(self._qrz_lb_key,      qrz_lb.get("api_key"))
        self._set(self._qrz_lb_call,     qrz_lb.get("callsign"))
        self._qrz_lb_hours.setValue(qrz_lb.get("poll_hours", 6.0))
        self._set(self._qrz_lb_user,     qrz_lb.get("username"))
        self._set(self._qrz_lb_pass_xml, qrz_lb.get("password"))

        # QRZ.com Upload (output)
        qrz_up = out.get("qrz_upload", {})
        self._qrz_up_enabled.setChecked(qrz_up.get("enabled", False))

        # Club Log upload credentials (shared with source; prefer upload config)
        cl = out.get("clublog_upload", {})
        self._cl_enabled.setChecked(cl.get("enabled", False))
        self._set(self._cl_key,   cl.get("api_key")   or cl_src.get("api_key"))
        self._set(self._cl_email, cl.get("email")     or cl_src.get("email"))
        self._set(self._cl_pass,  cl.get("password")  or cl_src.get("password"))
        self._set(self._cl_call,  cl.get("callsign")  or cl_src.get("callsign"))

        # HamQTH Upload (output)
        hq = out.get("hamqth_upload", {})
        self._hq_enabled.setChecked(hq.get("enabled", False))
        self._set(self._hq_user, hq.get("username"))
        self._set(self._hq_pass, hq.get("password"))
        self._set(self._hq_call, hq.get("callsign"))

        # HamLog.eu Upload (output)
        hleu = out.get("hamlogeu_upload", {})
        self._hleu_enabled.setChecked(hleu.get("enabled", False))
        self._set(self._hleu_user, hleu.get("username"))
        self._set(self._hleu_pass, hleu.get("password"))
        self._set(self._hleu_call, hleu.get("callsign"))
        self._hleu_delay.setValue(hleu.get("upload_delay", 1.5))

        # HRDLog.net Upload (output)
        hrdlog = out.get("hrdlog_upload", {})
        self._hrdlog_enabled.setChecked(hrdlog.get("enabled", False))
        self._set(self._hrdlog_call, hrdlog.get("callsign"))
        self._set(self._hrdlog_code, hrdlog.get("upload_code"))
        self._hrdlog_delay.setValue(hrdlog.get("upload_delay", 1.5))

        # Outputs
        a = out.get("adif_file", {})
        self._out_adif_enabled.setChecked(a.get("enabled", True))
        self._set(self._out_adif_path, a.get("path"))

        u = out.get("udp_feed", {})
        self._out_udp_enabled.setChecked(u.get("enabled", True))
        targets = u.get("targets", [])
        if targets:
            self._set(self._out_udp_host, targets[0].get("host"))
            self._out_udp_port.setValue(targets[0].get("port", 2238))
        else:
            self._out_udp_port.setValue(2238)

        ua = out.get("uaac", {})
        self._out_uaac_enabled.setChecked(ua.get("enabled", False))
        self._set(self._out_uaac_path, ua.get("path"))
        self._out_uaac_min_sources.setValue(ua.get("min_sources", 0))

        ltu = out.get("lotw_upload", {})
        self._out_lotw_enabled.setChecked(ltu.get("enabled", False))
        self._set(self._out_lotw_loc,  ltu.get("station_location"))
        self._set(self._out_tqsl_path, ltu.get("tqsl_path"))

        wlcfg = out.get("wavelog", {})
        self._out_wl_enabled.setChecked(wlcfg.get("enabled", False))
        self._set(self._out_wl_url, wlcfg.get("base_url"))
        self._set(self._out_wl_key, wlcfg.get("api_key"))
        self._out_wl_station.setValue(wlcfg.get("station_profile_id", 1))
        self._out_wl_verify_ssl.setChecked(wlcfg.get("verify_ssl", True))
        self._out_wl_delay.setValue(wlcfg.get("upload_delay", 1.0))

        # Peer sync
        sync_cfg = cfg.get("sync", {})
        self._sync_server_enabled.setChecked(sync_cfg.get("server_enabled", False))
        self._sync_server_port.setValue(sync_cfg.get("server_port", 7373))
        self._set(self._sync_peer_host, sync_cfg.get("peer_host"))
        self._sync_peer_port.setValue(sync_cfg.get("peer_port", 7373))

        # Logging
        level = log_cfg.get("level", "INFO")
        idx = self._log_level.findText(level)
        if idx >= 0:
            self._log_level.setCurrentIndex(idx)
        self._set(self._log_file, log_cfg.get("file"))

    def _text(self, widget, placeholder_fallback: str) -> str:
        """Return widget text, falling back to placeholder if empty."""
        t = widget.text().strip()
        return t if t else placeholder_fallback

    def _save(self) -> dict:
        cfg = dict(self._cfg)

        cfg["sources"] = {
            "wsjtx": {
                "enabled": self._wsjtx_enabled.isChecked(),
                "host": self._text(self._wsjtx_host, "0.0.0.0"),
                "port": self._wsjtx_port.value(),
            },
            "wsjtx_adif": {
                "enabled": self._wsjtx_adif_enabled.isChecked(),
                "path": self._text(self._wsjtx_adif_path,
                                   "~/.local/share/WSJT-X/wsjtx_log.adi"),
            },
            "mshv": {
                "enabled": self._mshv_enabled.isChecked(),
                "host": self._text(self._mshv_host, "0.0.0.0"),
                "port": self._mshv_port.value(),
            },
            "mshv_adif": {
                "enabled": self._mshv_adif_enabled.isChecked(),
                "path": self._text(self._mshv_adif_path,
                                   "~/MSHV/log/mshvlog.adi"),
            },
            "fldigi": {
                "enabled": self._fldigi_enabled.isChecked(),
                "log_path": self._text(self._fldigi_path,
                                       "~/.fldigi/logs/fldigi.adif"),
                "poll_interval": self._fldigi_interval.value(),
            },
            "adif_files": self._adif_get_rows(),
            "cqrlog": {
                "enabled": self._cqrlog_enabled.isChecked(),
                "host":     self._text(self._cqrlog_host, "127.0.0.1"),
                "port":     self._cqrlog_port.value(),
                "user":     self._text(self._cqrlog_user, "cqrlog"),
                "password": self._cqrlog_pass.text(),
                "database": self._text(self._cqrlog_db,   "cqrlog"),
                "poll_interval": self._cqrlog_interval.value(),
            },
            "qlog": {
                "enabled": self._qlog_enabled.isChecked(),
                "db_path": self._text(self._qlog_path,
                                      "~/.local/share/hamradio/QLog/qlog.db"),
                "poll_interval": self._qlog_interval.value(),
            },
            "lotw": {
                "enabled":    self._lotw_enabled.isChecked(),
                "username":   self._lotw_user.text(),
                "password":   self._lotw_pass.text(),
                "since_days": self._lotw_days.value(),
                "poll_hours": self._lotw_hours.value(),
            },
            "eqsl": {
                "enabled":    self._eqsl_enabled.isChecked(),
                "username":   self._eqsl_user.text(),
                "password":   self._eqsl_pass.text(),
                "since_days": self._eqsl_days.value(),
                "poll_hours": self._eqsl_hours.value(),
            },
            "clublog": {
                "enabled":    self._cl_src_enabled.isChecked(),
                "api_key":    self._cl_key.text().strip(),
                "email":      self._cl_email.text().strip(),
                "password":   self._cl_pass.text(),
                "callsign":   self._cl_call.text().strip().upper(),
                "since_days": self._cl_src_days.value(),
                "poll_hours": self._cl_src_hours.value(),
            },
            "log4om": {
                "enabled":       self._log4om_enabled.isChecked(),
                "db_path":       self._log4om_path.text().strip(),
                "table_name":    self._log4om_table.text().strip(),
                "poll_interval": self._log4om_interval.value(),
            },
            "qrz_logbook": {
                "enabled":    self._qrz_lb_enabled.isChecked(),
                "api_key":    self._qrz_lb_key.text().strip(),
                "callsign":   self._qrz_lb_call.text().strip().upper(),
                "poll_hours": self._qrz_lb_hours.value(),
                "username":   self._qrz_lb_user.text().strip(),
                "password":   self._qrz_lb_pass_xml.text(),
            },
        }
        cfg["outputs"] = {
            "adif_file": {
                "enabled": self._out_adif_enabled.isChecked(),
                "path":    self._text(self._out_adif_path, "~/adif_hub_log.adi"),
            },
            "udp_feed": {
                "enabled": self._out_udp_enabled.isChecked(),
                "targets": [{"host": self._text(self._out_udp_host, "127.0.0.1"),
                              "port": self._out_udp_port.value()}],
            },
            "uaac": {
                "enabled":     self._out_uaac_enabled.isChecked(),
                "path":        self._text(self._out_uaac_path, "~/adif_hub_uaac.adi"),
                "min_sources": self._out_uaac_min_sources.value(),
            },
            "lotw_upload": {
                "enabled":          self._out_lotw_enabled.isChecked(),
                "station_location": self._text(self._out_lotw_loc, "Home"),
                "tqsl_path":        self._text(self._out_tqsl_path, "tqsl"),
            },
            "wavelog": {
                "enabled":            self._out_wl_enabled.isChecked(),
                "base_url":           self._out_wl_url.text().strip(),
                "api_key":            self._out_wl_key.text().strip(),
                "station_profile_id": self._out_wl_station.value(),
                "verify_ssl":         self._out_wl_verify_ssl.isChecked(),
                "upload_delay":       self._out_wl_delay.value(),
            },
            "qrz_upload": {
                "enabled": self._qrz_up_enabled.isChecked(),
                "api_key": self._qrz_lb_key.text().strip(),
            },
            "clublog_upload": {
                "enabled":  self._cl_enabled.isChecked(),
                "api_key":  self._cl_key.text().strip(),
                "email":    self._cl_email.text().strip(),
                "password": self._cl_pass.text(),
                "callsign": self._cl_call.text().strip().upper(),
            },
            "hamqth_upload": {
                "enabled":  self._hq_enabled.isChecked(),
                "username": self._hq_user.text().strip(),
                "password": self._hq_pass.text(),
                "callsign": self._hq_call.text().strip().upper(),
            },
            "hamlogeu_upload": {
                "enabled":      self._hleu_enabled.isChecked(),
                "username":     self._hleu_user.text().strip(),
                "password":     self._hleu_pass.text(),
                "callsign":     self._hleu_call.text().strip().upper(),
                "upload_delay": self._hleu_delay.value(),
            },
            "hrdlog_upload": {
                "enabled":      self._hrdlog_enabled.isChecked(),
                "callsign":     self._hrdlog_call.text().strip().upper(),
                "upload_code":  self._hrdlog_code.text().strip(),
                "upload_delay": self._hrdlog_delay.value(),
            },
        }
        cfg["sync"] = {
            "server_enabled": self._sync_server_enabled.isChecked(),
            "server_port":    self._sync_server_port.value(),
            "peer_host":      self._sync_peer_host.text().strip(),
            "peer_port":      self._sync_peer_port.value(),
        }
        cfg["logging"] = {
            "level": self._log_level.currentText(),
            "file":  self._text(self._log_file, "~/adif_hub.log"),
        }
        return cfg

    def _on_test_wavelog(self) -> None:
        from PyQt6.QtWidgets import QMessageBox
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QCursor

        url = self._out_wl_url.text().strip()
        key = self._out_wl_key.text().strip()
        station_id = self._out_wl_station.value()
        verify_ssl = self._out_wl_verify_ssl.isChecked()

        if not url or not key:
            QMessageBox.warning(self, "Wavelog Test",
                                "URL und API-Key müssen ausgefüllt sein.")
            return

        self._wl_test_btn.setEnabled(False)
        self._wl_test_btn.setText("Teste…")
        self.setCursor(QCursor(Qt.CursorShape.WaitCursor))
        try:
            success, message = _test_wavelog_connection(
                url, key, station_id, verify_ssl)
        finally:
            self.unsetCursor()
            self._wl_test_btn.setEnabled(True)
            self._wl_test_btn.setText("Verbindung testen")

        if success:
            QMessageBox.information(self, "Wavelog Test — Erfolg", message)
        else:
            QMessageBox.critical(self, "Wavelog Test — Fehler", message)

    def _on_test_hamlogeu(self) -> None:
        from PyQt6.QtWidgets import QMessageBox
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QCursor

        username = self._hleu_user.text().strip()
        password = self._hleu_pass.text()

        if not username or not password:
            QMessageBox.warning(self, "HamLog.eu Test",
                                "Benutzername und Passwort müssen ausgefüllt sein.")
            return

        self._hleu_test_btn.setEnabled(False)
        self._hleu_test_btn.setText("Teste…")
        self.setCursor(QCursor(Qt.CursorShape.WaitCursor))
        try:
            success, message = _test_hamlogeu_connection(username, password)
        finally:
            self.unsetCursor()
            self._hleu_test_btn.setEnabled(True)
            self._hleu_test_btn.setText("Verbindung testen")

        if success:
            QMessageBox.information(self, "HamLog.eu Test — Erfolg", message)
        else:
            QMessageBox.critical(self, "HamLog.eu Test — Fehler", message)

    def _on_accept(self) -> None:
        self._cfg = self._save()
        self.accept()

    def get_config(self) -> dict:
        """Call after exec() to retrieve the edited configuration."""
        return self._cfg
