"""Help, log viewer, update check and the about box."""

from __future__ import annotations
import logging
import threading
from .help_viewer import (
    HelpViewerDialog,
)
from .log_viewer import (
    LogViewerDialog,
    _LOG_COLORS,
)

log = logging.getLogger(__name__)




class HelpActions:
    """Help, log viewer, update check and the about box."""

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
