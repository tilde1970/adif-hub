"""The pages of the configuration dialog."""

from __future__ import annotations
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QWidget, QFormLayout, QVBoxLayout, QHBoxLayout, QLineEdit, QCheckBox,
    QSpinBox, QDoubleSpinBox, QPushButton, QLabel, QGroupBox, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QComboBox, QMessageBox,
)
from .file_dialog import ask_path
from .config_widgets import (
    _PathEdit,
    _add_reveal_toggle,
    _test_wavelog_connection,
)




class ConfigPages:
    """The pages of the configuration dialog."""

    def _tab_wsjtx(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        udp_box = QGroupBox("UDP-Quelle (Live QSOs)")
        form = QFormLayout(udp_box)
        self._wsjtx_enabled = QCheckBox("Aktivieren")
        form.addRow(self._wsjtx_enabled)
        self._wsjtx_host = QLineEdit()
        self._wsjtx_host.setPlaceholderText("0.0.0.0")
        form.addRow("Listen-Adresse:", self._wsjtx_host)
        self._wsjtx_port = QSpinBox()
        self._wsjtx_port.setRange(1024, 65535)
        form.addRow("UDP-Port:", self._wsjtx_port)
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
        form.addRow("Listen-Adresse:", self._mshv_host)
        self._mshv_port = QSpinBox()
        self._mshv_port.setRange(1024, 65535)
        form.addRow("UDP-Port:", self._mshv_port)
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
        from ..sources.fldigi import _DEFAULT as fldigi_default
        self._fldigi_path.setPlaceholderText(fldigi_default)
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
            "Hier können beliebige ADIF-Dateien hinzugefügt werden.\n"
            "Modus 'Import': einmalig beim Start einlesen.\n"
            "Modus 'Watch': laufend auf neue Einträge prüfen."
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
        form.addRow("Benutzer:", self._cqrlog_user)
        self._cqrlog_pass = QLineEdit()
        self._cqrlog_pass.setPlaceholderText("Passwort")
        _add_reveal_toggle(self._cqrlog_pass)
        form.addRow("Passwort:", self._cqrlog_pass)
        self._cqrlog_db = QLineEdit()
        self._cqrlog_db.setPlaceholderText("cqrlog001")
        self._cqrlog_db.setToolTip("Erstes Log: cqrlog001, zweites: cqrlog002 …")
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
        self._qrz_lb_key.setPlaceholderText("API-Key (QRZ.com → Logbuch → API Key)")
        _add_reveal_toggle(self._qrz_lb_key)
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
        self._qrz_lb_pass_xml.setPlaceholderText("QRZ.com Passwort")
        _add_reveal_toggle(self._qrz_lb_pass_xml)
        sf.addRow("Passwort:", self._qrz_lb_pass_xml)
        self._qrz_complete = QCheckBox("Name und QTH neuer QSOs ergänzen")
        self._qrz_complete.setToolTip(
            "Fragt beim Loggen QRZ.com ab, bevor das QSO gespeichert und "
            "hochgeladen wird. Vorhandene Angaben bleiben.")
        sf.addRow(self._qrz_complete)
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
        self._hq_pass.setPlaceholderText("HamQTH Passwort")
        _add_reveal_toggle(self._hq_pass)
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
        self._hrdlog_code.setPlaceholderText(
            "Upload-Code aus HRDLog.net Profil → \"Resend my code\"")
        _add_reveal_toggle(self._hrdlog_code)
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
        _add_reveal_toggle(self._out_wl_key)
        wl.addRow("API-Key:", self._out_wl_key)
        self._out_wl_v2 = QLineEdit()
        self._out_wl_v2.setPlaceholderText("wl2_…  (optional: vorhandene QSOs ändern)")
        self._out_wl_v2.setToolTip(
            "Token für die Wavelog-API v2 mit den Rechten qso:read und qso:write "
            "(zum Online-Löschen zusätzlich qso:delete).")
        _add_reveal_toggle(self._out_wl_v2)
        wl.addRow("v2-Token:", self._out_wl_v2)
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

        src_box = QGroupBox("Wavelog — Abruf (Upload-Status synchronisieren)")
        sf = QFormLayout(src_box)
        self._src_wl_enabled = QCheckBox("Wavelog Abruf aktivieren")
        sf.addRow(self._src_wl_enabled)
        sf.addRow(QLabel(
            "<small>Holt QSOs inkl. der Upload-Status-Felder "
            "(LOTW_QSL_SENT, EQSL_QSL_SENT, QRZCOM_QSO_UPLOAD_STATUS, …) "
            "aus Wavelog und aktualisiert die lokale Anzeige.<br>"
            "URL, API-Key und Station Profile ID werden aus den Upload-"
            "Einstellungen oben übernommen.</small>"
        ))
        self._src_wl_hours = QDoubleSpinBox()
        self._src_wl_hours.setRange(0.5, 168.0)
        self._src_wl_hours.setSuffix(" h")
        self._src_wl_hours.setValue(6.0)
        sf.addRow("Alle:", self._src_wl_hours)
        layout.addWidget(src_box)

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
        self._lotw_pass.setPlaceholderText("LoTW-Passwort")
        _add_reveal_toggle(self._lotw_pass)
        lf.addRow("Passwort:", self._lotw_pass)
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
        lu.addRow("TQSL-Standort:", self._out_lotw_loc)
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
        self._eqsl_pass.setPlaceholderText("eQSL-Passwort")
        _add_reveal_toggle(self._eqsl_pass)
        ef.addRow("Passwort:", self._eqsl_pass)
        self._eqsl_hours = QDoubleSpinBox()
        self._eqsl_hours.setRange(0.5, 168.0)
        self._eqsl_hours.setSuffix(" h")
        ef.addRow("Alle:", self._eqsl_hours)
        layout.addWidget(eqsl_box)

        up_box = QGroupBox("eQSL — Upload")
        uf = QFormLayout(up_box)
        self._eqsl_up_enabled = QCheckBox("eQSL-Upload aktivieren")
        self._eqsl_up_enabled.setToolTip(
            "Nutzt Benutzername und Passwort von oben. Aus lassen, wenn schon "
            "ein anderes Programm (z. B. Wavelog) zu eQSL hochlädt.")
        uf.addRow(self._eqsl_up_enabled)
        note = QLabel("Nutzt Benutzername und Passwort von oben und lädt nur "
                      "neu geloggte QSOs hoch. Nach „OK“ links bei eQSL noch "
                      "↑ einschalten.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#888;")
        uf.addRow(note)
        self._eqsl_nickname = QLineEdit()
        self._eqsl_nickname.setPlaceholderText(
            "nur bei mehreren eQSL-Konten zum selben Rufzeichen")
        uf.addRow("QTH Nickname:", self._eqsl_nickname)
        layout.addWidget(up_box)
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

    def _adif_add_row(self) -> None:
        path = ask_path(self, "ADIF-Datei auswählen")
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

    def _on_test_wavelog(self) -> None:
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
