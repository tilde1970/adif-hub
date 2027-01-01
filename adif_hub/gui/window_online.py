"""Actions with online services: LoTW, Wavelog and HRDLog."""

from __future__ import annotations
import logging
import threading
from pathlib import Path
from ..core import wavelog_v2
from .file_dialog import ask_path
from .qlog_overwrite_dialog import QlogOverwriteDialog

log = logging.getLogger(__name__)




class OnlineActions:
    """Actions with online services: LoTW, Wavelog and HRDLog."""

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
