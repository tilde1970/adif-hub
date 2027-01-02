"""Configuration dialog — edit all source/output settings from the GUI."""

from __future__ import annotations


from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QVBoxLayout, QLabel, QMessageBox,
)

from .config_pages import (
    ConfigPages,
)
from .config_widgets import (
    _SidePages,
    _keep_unedited,
)














# ---------------------------------------------------------------------------

class ConfigDialog(ConfigPages, QDialog):
    """Modal dialog for editing adif_hub configuration."""

    def __init__(self, config: dict, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ADIF Hub — Konfiguration")
        self.setMinimumSize(720, 520)
        self._cfg = config
        self._build_ui()
        self._load(config)

    # ------------------------------------------------------------------
    # Build
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        tabs = _SidePages()
        root.addWidget(tabs)
        hint = QLabel("Hier aktivierte Quellen und Ausgaben erscheinen in der "
                      "Seitenleiste; dort werden sie ein- und ausgeschaltet.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#888;")
        root.addWidget(hint)

        tabs.addGroup("Quellen")

        tabs.addTab(self._tab_wsjtx(),        "WSJT-X")
        tabs.addTab(self._tab_mshv(),         "MSHV")
        tabs.addTab(self._tab_fldigi(),       "FLdigi")
        tabs.addTab(self._tab_adif_files(),   "ADIF-Dateien")
        tabs.addTab(self._tab_cqrlog(),       "CQRLOG")
        tabs.addTab(self._tab_qlog(),         "QLog")
        tabs.addTab(self._tab_log4om(),       "Log4OM")
        tabs.addGroup("Online-Dienste")
        tabs.addTab(self._tab_lotw(),         "LoTW")
        tabs.addTab(self._tab_eqsl(),         "eQSL")
        tabs.addTab(self._tab_qrz_logbook(),  "QRZ.com")
        tabs.addTab(self._tab_hamqth(),       "HamQTH")
        tabs.addTab(self._tab_hrdlog(),       "HRDLog.net")
        tabs.addTab(self._tab_wavelog(),      "Wavelog")
        tabs.addGroup("Allgemein")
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

















    # ------------------------------------------------------------------
    # ADIF-Tabelle Helpers
    # ------------------------------------------------------------------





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
        path = f.get("log_path")
        self._set(self._fldigi_path,
                  None if path == "~/.fldigi/logs/fldigi.adif" else path)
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
        old = c.get("database") == "cqrlog"     # defaults that never worked
        port = c.get("port", 64000)
        self._cqrlog_port.setValue(64000 if old and port == 3306 else port)
        self._set(self._cqrlog_user, c.get("user"))
        self._set(self._cqrlog_pass, c.get("password"))
        self._set(self._cqrlog_db,   None if old else c.get("database"))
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
        self._lotw_hours.setValue(lt.get("poll_hours", 6.0))

        # eQSL
        eq = src.get("eqsl", {})
        self._eqsl_enabled.setChecked(eq.get("enabled", False))
        self._set(self._eqsl_user, eq.get("username"))
        self._set(self._eqsl_pass, eq.get("password"))
        self._eqsl_hours.setValue(eq.get("poll_hours", 6.0))

        # Log4OM
        l4 = src.get("log4om", {})
        self._log4om_enabled.setChecked(l4.get("enabled", False))
        self._set(self._log4om_path, l4.get("db_path"))
        self._set(self._log4om_table, l4.get("table_name"))
        self._log4om_interval.setValue(l4.get("poll_interval", 5.0))

        # QRZ.com Logbook (source)
        qrz_lb = src.get("qrz_logbook", {})
        self._qrz_lb_enabled.setChecked(qrz_lb.get("enabled", False))
        self._set(self._qrz_lb_key,      qrz_lb.get("api_key") or (self._cfg.get("outputs") or {}).get(
            "qrz_upload", {}).get("api_key"))
        self._set(self._qrz_lb_call,     qrz_lb.get("callsign"))
        self._qrz_lb_hours.setValue(qrz_lb.get("poll_hours", 6.0))
        self._set(self._qrz_lb_user,     qrz_lb.get("username"))
        self._set(self._qrz_lb_pass_xml, qrz_lb.get("password"))
        self._qrz_complete.setChecked(qrz_lb.get("complete_qsos", False))

        # QRZ.com Upload (output)
        qrz_up = out.get("qrz_upload", {})
        self._qrz_up_enabled.setChecked(qrz_up.get("enabled", False))

        # HamQTH Upload (output)
        hq = out.get("hamqth_upload", {})
        self._hq_enabled.setChecked(hq.get("enabled", False))
        self._set(self._hq_user, hq.get("username"))
        self._set(self._hq_pass, hq.get("password"))
        self._set(self._hq_call, hq.get("callsign"))

        eu = out.get("eqsl_upload", {})
        self._eqsl_up_enabled.setChecked(eu.get("enabled", False))
        self._set(self._eqsl_nickname, eu.get("qth_nickname"))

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
        self._set(self._out_wl_key, wlcfg.get("api_key") or (
            self._cfg.get("sources") or {}).get("wavelog", {}).get("api_key"))
        self._set(self._out_wl_v2, wlcfg.get("v2_token"))
        self._out_wl_station.setValue(wlcfg.get("station_profile_id", 1))
        self._out_wl_verify_ssl.setChecked(wlcfg.get("verify_ssl", True))
        self._out_wl_delay.setValue(wlcfg.get("upload_delay", 1.0))

        wlsrc = src.get("wavelog", {})
        self._src_wl_enabled.setChecked(wlsrc.get("enabled", False))
        self._src_wl_hours.setValue(wlsrc.get("poll_hours", 6.0))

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

        self._mark_stored_secrets()

    def _mark_stored_secrets(self) -> None:
        """Show a hint below every secret field that has a keyring entry."""
        from ..core import secrets

        fields = (
            (self._cqrlog_pass,     "sources.cqrlog.password"),
            (self._lotw_pass,       "sources.lotw.password"),
            (self._eqsl_pass,       "sources.eqsl.password"),
            (self._qrz_lb_key,      "sources.qrz_logbook.api_key"),
            (self._qrz_lb_pass_xml, "sources.qrz_logbook.password"),
            (self._hq_pass,         "outputs.hamqth_upload.password"),
            (self._hrdlog_code,     "outputs.hrdlog_upload.upload_code"),
            (self._out_wl_key,      "outputs.wavelog.api_key"),
            (self._out_wl_v2,       "outputs.wavelog.v2_token"),
        )
        for edit, path in fields:
            if not secrets.get(path):
                continue
            form = edit.parentWidget().layout()
            if not isinstance(form, QFormLayout):
                continue
            row, _ = form.getWidgetPosition(edit)
            hint = QLabel("✓ Im Schlüsselbund gespeichert — "
                          "nur zum Ändern neu eingeben")
            hint.setStyleSheet("color: #2e9d4a; font-size: 11px;")
            form.insertRow(row + 1, "", hint)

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
                "log_path": self._text(self._fldigi_path, ""),
                "poll_interval": self._fldigi_interval.value(),
            },
            "adif_files": self._adif_get_rows(),
            "cqrlog": {
                "enabled": self._cqrlog_enabled.isChecked(),
                "host":     self._text(self._cqrlog_host, "127.0.0.1"),
                "port":     self._cqrlog_port.value(),
                "user":     self._text(self._cqrlog_user, "cqrlog"),
                "password": self._cqrlog_pass.text(),
                "database": self._text(self._cqrlog_db,   "cqrlog001"),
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
                "poll_hours": self._lotw_hours.value(),
            },
            "eqsl": {
                "enabled":    self._eqsl_enabled.isChecked(),
                "username":   self._eqsl_user.text(),
                "password":   self._eqsl_pass.text(),
                "poll_hours": self._eqsl_hours.value(),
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
                "complete_qsos": self._qrz_complete.isChecked(),
            },
            "wavelog": {
                "enabled":    self._src_wl_enabled.isChecked(),
                "base_url":   self._out_wl_url.text().strip(),
                "api_key":    self._out_wl_key.text().strip(),
                "station_id": self._out_wl_station.value(),
                "verify_ssl": self._out_wl_verify_ssl.isChecked(),
                "poll_hours": self._src_wl_hours.value(),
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
                "v2_token":           self._out_wl_v2.text().strip(),
                "station_profile_id": self._out_wl_station.value(),
                "verify_ssl":         self._out_wl_verify_ssl.isChecked(),
                "upload_delay":       self._out_wl_delay.value(),
            },
            "qrz_upload": {
                "enabled": self._qrz_up_enabled.isChecked(),
                "api_key": self._qrz_lb_key.text().strip(),
            },
            "hamqth_upload": {
                "enabled":  self._hq_enabled.isChecked(),
                "username": self._hq_user.text().strip(),
                "password": self._hq_pass.text(),
                "callsign": self._hq_call.text().strip().upper(),
            },
            "eqsl_upload": {
                "enabled":      self._eqsl_up_enabled.isChecked(),
                "qth_nickname": self._eqsl_nickname.text().strip(),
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
        return _keep_unedited(self._cfg, cfg)


    def _on_accept(self) -> None:
        if self._out_wl_key.text().strip().startswith("wl2_"):
            QMessageBox.warning(
                self, "Wavelog",
                "Im Feld „API-Key“ steht ein v2-Token. Es gehört in das Feld "
                "„v2-Token“; für Upload und Abruf braucht es den normalen API-Key.")
            return
        self._cfg = self._save()
        self.accept()

    def get_config(self) -> dict:
        """Call after exec() to retrieve the edited configuration."""
        return self._cfg
