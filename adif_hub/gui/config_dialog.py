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

_WSJTX_ADIF_DEFAULT = "~/.local/share/WSJT-X/wsjtx_log.adi"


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

        tabs.addTab(self._tab_wsjtx(),      "WSJT-X")
        tabs.addTab(self._tab_fldigi(),     "FLdigi")
        tabs.addTab(self._tab_adif_files(), "ADIF-Dateien")
        tabs.addTab(self._tab_cqrlog(),     "CQRLOG")
        tabs.addTab(self._tab_qlog(),       "QLog")
        tabs.addTab(self._tab_lotw(),       "LoTW / eQSL")
        tabs.addTab(self._tab_outputs(),    "Outputs")
        tabs.addTab(self._tab_logging(),    "Logging")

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
        form.addRow("Listen host:", self._wsjtx_host)
        self._wsjtx_port = QSpinBox()
        self._wsjtx_port.setRange(1024, 65535)
        form.addRow("UDP port:", self._wsjtx_port)
        form.addRow(QLabel("<small>Standard: 0.0.0.0:2237</small>"))
        layout.addWidget(udp_box)

        adif_box = QGroupBox("ADIF-Logdatei (wsjtx_log.adi)")
        af = QFormLayout(adif_box)
        self._wsjtx_adif_enabled = QCheckBox("Aktivieren (Datei beobachten)")
        af.addRow(self._wsjtx_adif_enabled)
        self._wsjtx_adif_path = _PathEdit()
        af.addRow("Pfad:", self._wsjtx_adif_path)
        af.addRow(QLabel(
            "<small>Neue QSOs werden erkannt sobald WSJT-X sie anhängt.</small>"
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

        # Table: Enabled | Pfad | Modus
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
        form.addRow("Host:", self._cqrlog_host)
        self._cqrlog_port = QSpinBox()
        self._cqrlog_port.setRange(1, 65535)
        form.addRow("Port:", self._cqrlog_port)
        self._cqrlog_user = QLineEdit()
        form.addRow("User:", self._cqrlog_user)
        self._cqrlog_pass = QLineEdit()
        self._cqrlog_pass.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Passwort:", self._cqrlog_pass)
        self._cqrlog_db = QLineEdit()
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
        form.addRow("DB-Pfad:", self._qlog_path)
        self._qlog_interval = QDoubleSpinBox()
        self._qlog_interval.setRange(1.0, 300.0)
        self._qlog_interval.setSuffix(" s")
        form.addRow("Poll-Intervall:", self._qlog_interval)
        return w

    def _tab_lotw(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        lotw_box = QGroupBox("LoTW")
        lf = QFormLayout(lotw_box)
        self._lotw_enabled = QCheckBox("LoTW-Abruf aktivieren")
        lf.addRow(self._lotw_enabled)
        self._lotw_user = QLineEdit()
        lf.addRow("Benutzername:", self._lotw_user)
        self._lotw_pass = QLineEdit()
        self._lotw_pass.setEchoMode(QLineEdit.EchoMode.Password)
        lf.addRow("Passwort:", self._lotw_pass)
        self._lotw_days = QSpinBox()
        self._lotw_days.setRange(1, 3650)
        self._lotw_days.setSuffix(" Tage")
        lf.addRow("Abrufen seit:", self._lotw_days)
        self._lotw_hours = QDoubleSpinBox()
        self._lotw_hours.setRange(0.5, 168.0)
        self._lotw_hours.setSuffix(" h")
        lf.addRow("Alle:", self._lotw_hours)
        layout.addWidget(lotw_box)

        eqsl_box = QGroupBox("eQSL")
        ef = QFormLayout(eqsl_box)
        self._eqsl_enabled = QCheckBox("eQSL-Abruf aktivieren")
        ef.addRow(self._eqsl_enabled)
        self._eqsl_user = QLineEdit()
        ef.addRow("Benutzername:", self._eqsl_user)
        self._eqsl_pass = QLineEdit()
        self._eqsl_pass.setEchoMode(QLineEdit.EchoMode.Password)
        ef.addRow("Passwort:", self._eqsl_pass)
        self._eqsl_days = QSpinBox()
        self._eqsl_days.setRange(1, 3650)
        self._eqsl_days.setSuffix(" Tage")
        ef.addRow("Abrufen seit:", self._eqsl_days)
        layout.addWidget(eqsl_box)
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
        af.addRow("Dateipfad:", self._out_adif_path)
        layout.addWidget(adif_box)

        udp_box = QGroupBox("UDP Echtzeit-Feed")
        uf = QFormLayout(udp_box)
        self._out_udp_enabled = QCheckBox("Aktivieren")
        uf.addRow(self._out_udp_enabled)
        self._out_udp_host = QLineEdit()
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
        ua.addRow("Dateipfad:", self._out_uaac_path)
        layout.addWidget(uaac_box)

        lotw_box = QGroupBox("LoTW Upload (tqsl)")
        lu = QFormLayout(lotw_box)
        self._out_lotw_enabled = QCheckBox("Aktivieren")
        lu.addRow(self._out_lotw_enabled)
        self._out_lotw_loc = QLineEdit()
        lu.addRow("Station location:", self._out_lotw_loc)
        self._out_tqsl_path = _PathEdit()
        lu.addRow("tqsl-Pfad:", self._out_tqsl_path)
        layout.addWidget(lotw_box)
        layout.addStretch()
        return w

    def _tab_logging(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        self._log_level = QComboBox()
        self._log_level.addItems(["DEBUG", "INFO", "WARNING", "ERROR"])
        form.addRow("Log-Level:", self._log_level)
        self._log_file = _PathEdit()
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

    def _load(self, cfg: dict) -> None:
        src = cfg.get("sources", {})
        out = cfg.get("outputs", {})
        log_cfg = cfg.get("logging", {})

        # WSJT-X UDP
        w = src.get("wsjtx", {})
        self._wsjtx_enabled.setChecked(w.get("enabled", True))
        self._wsjtx_host.setText(w.get("host", "0.0.0.0"))
        self._wsjtx_port.setValue(w.get("port", 2237))

        # WSJT-X ADIF
        wa = src.get("wsjtx_adif", {})
        self._wsjtx_adif_enabled.setChecked(wa.get("enabled", False))
        self._wsjtx_adif_path.setText(wa.get("path", _WSJTX_ADIF_DEFAULT))

        # FLdigi
        f = src.get("fldigi", {})
        self._fldigi_enabled.setChecked(f.get("enabled", False))
        self._fldigi_path.setText(f.get("log_path", "~/.fldigi/logs/fldigi.adif"))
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
        self._cqrlog_host.setText(c.get("host", "127.0.0.1"))
        self._cqrlog_port.setValue(c.get("port", 3306))
        self._cqrlog_user.setText(c.get("user", "cqrlog"))
        self._cqrlog_pass.setText(c.get("password", ""))
        self._cqrlog_db.setText(c.get("database", "cqrlog"))
        self._cqrlog_interval.setValue(c.get("poll_interval", 5.0))

        # QLog
        q = src.get("qlog", {})
        self._qlog_enabled.setChecked(q.get("enabled", False))
        self._qlog_path.setText(q.get("db_path",
                                      "~/.local/share/hamradio/QLog/qlog.db"))
        self._qlog_interval.setValue(q.get("poll_interval", 5.0))

        # LoTW / eQSL
        lt = src.get("lotw", {})
        self._lotw_enabled.setChecked(lt.get("enabled", False))
        self._lotw_user.setText(lt.get("username", ""))
        self._lotw_pass.setText(lt.get("password", ""))
        self._lotw_days.setValue(lt.get("since_days", 30))
        self._lotw_hours.setValue(lt.get("poll_hours", 6.0))

        eq = src.get("eqsl", {})
        self._eqsl_enabled.setChecked(eq.get("enabled", False))
        self._eqsl_user.setText(eq.get("username", ""))
        self._eqsl_pass.setText(eq.get("password", ""))
        self._eqsl_days.setValue(eq.get("since_days", 30))

        # Outputs
        a = out.get("adif_file", {})
        self._out_adif_enabled.setChecked(a.get("enabled", True))
        self._out_adif_path.setText(a.get("path", "~/adif_hub_log.adi"))

        u = out.get("udp_feed", {})
        self._out_udp_enabled.setChecked(u.get("enabled", True))
        targets = u.get("targets", [{"host": "127.0.0.1", "port": 2238}])
        first = targets[0] if targets else {}
        self._out_udp_host.setText(first.get("host", "127.0.0.1"))
        self._out_udp_port.setValue(first.get("port", 2238))

        ua = out.get("uaac", {})
        self._out_uaac_enabled.setChecked(ua.get("enabled", False))
        self._out_uaac_path.setText(ua.get("path", "~/adif_hub_uaac.adi"))

        ltu = out.get("lotw_upload", {})
        self._out_lotw_enabled.setChecked(ltu.get("enabled", False))
        self._out_lotw_loc.setText(ltu.get("station_location", "Home"))
        self._out_tqsl_path.setText(ltu.get("tqsl_path", "tqsl"))

        # Logging
        level = log_cfg.get("level", "INFO")
        idx = self._log_level.findText(level)
        if idx >= 0:
            self._log_level.setCurrentIndex(idx)
        self._log_file.setText(log_cfg.get("file", "~/adif_hub.log"))

    def _save(self) -> dict:
        cfg = dict(self._cfg)

        cfg["sources"] = {
            "wsjtx": {
                "enabled": self._wsjtx_enabled.isChecked(),
                "host": self._wsjtx_host.text(),
                "port": self._wsjtx_port.value(),
            },
            "wsjtx_adif": {
                "enabled": self._wsjtx_adif_enabled.isChecked(),
                "path": self._wsjtx_adif_path.text(),
            },
            "fldigi": {
                "enabled": self._fldigi_enabled.isChecked(),
                "log_path": self._fldigi_path.text(),
                "poll_interval": self._fldigi_interval.value(),
            },
            "adif_files": self._adif_get_rows(),
            "cqrlog": {
                "enabled": self._cqrlog_enabled.isChecked(),
                "host": self._cqrlog_host.text(),
                "port": self._cqrlog_port.value(),
                "user": self._cqrlog_user.text(),
                "password": self._cqrlog_pass.text(),
                "database": self._cqrlog_db.text(),
                "poll_interval": self._cqrlog_interval.value(),
            },
            "qlog": {
                "enabled": self._qlog_enabled.isChecked(),
                "db_path": self._qlog_path.text(),
                "poll_interval": self._qlog_interval.value(),
            },
            "lotw": {
                "enabled": self._lotw_enabled.isChecked(),
                "username": self._lotw_user.text(),
                "password": self._lotw_pass.text(),
                "since_days": self._lotw_days.value(),
                "poll_hours": self._lotw_hours.value(),
            },
            "eqsl": {
                "enabled": self._eqsl_enabled.isChecked(),
                "username": self._eqsl_user.text(),
                "password": self._eqsl_pass.text(),
                "since_days": self._eqsl_days.value(),
            },
        }
        cfg["outputs"] = {
            "adif_file": {
                "enabled": self._out_adif_enabled.isChecked(),
                "path": self._out_adif_path.text(),
            },
            "udp_feed": {
                "enabled": self._out_udp_enabled.isChecked(),
                "targets": [{"host": self._out_udp_host.text(),
                              "port": self._out_udp_port.value()}],
            },
            "uaac": {
                "enabled": self._out_uaac_enabled.isChecked(),
                "path": self._out_uaac_path.text(),
            },
            "lotw_upload": {
                "enabled": self._out_lotw_enabled.isChecked(),
                "station_location": self._out_lotw_loc.text(),
                "tqsl_path": self._out_tqsl_path.text(),
            },
        }
        cfg["logging"] = {
            "level": self._log_level.currentText(),
            "file": self._log_file.text(),
        }
        return cfg

    def _on_accept(self) -> None:
        self._cfg = self._save()
        self.accept()

    def get_config(self) -> dict:
        """Call after exec() to retrieve the edited configuration."""
        return self._cfg
