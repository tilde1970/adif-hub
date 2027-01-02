"""Export, duplicate clean-up and rebuilding the database."""

from __future__ import annotations
import logging
from datetime import date
from pathlib import Path
from ..core import backup
from ..core.qso import QSO
from .file_dialog import ask_path

log = logging.getLogger(__name__)


# Sources that only report what happens while the Hub runs (see QSO._source).
_LIVE_ONLY = {"WSJT-X", "MSHV", "peer_sync"}


def _live_only(qsos: list) -> int:
    """How many QSOs no source could deliver a second time."""
    return sum(1 for q in qsos
               if q._source and set(q._source.split("+")) <= _LIVE_ONLY)


class DatabaseActions:
    """Export, duplicate clean-up and rebuilding the database."""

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
            return [self._model.record(r) for r in rows]

        total = self._model.rowCount()
        shown = [r for r in range(total) if not self._table.isRowHidden(r)]
        marked = sorted(set(self._selected_rows()) & set(shown))
        choices: dict[str, list[QSO] | None] = {"Alle QSOs": None}
        if shown and len(shown) < total:
            choices[f"Nur die angezeigten ({len(shown)})"] = records(shown)
        if len(marked) > 1:
            choices[f"Nur die markierten ({len(marked)})"] = records(marked)
        if len(choices) == 1 and (shown or not total):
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
            copy = backup.backup_database(
                Path(self.hub.store.db_path), before_change=True)
        except Exception as exc:
            QMessageBox.critical(
                self, "Duplikate bereinigen",
                f"Keine Sicherung möglich, nichts geändert:\n{exc}")
            return
        try:
            removed = self.hub.store.deduplicate()
        except Exception as exc:
            log.exception("Deduplicate failed")
            QMessageBox.critical(
                self, "Duplikate bereinigen",
                f"Abgebrochen, nichts geändert:\n{exc}")
            return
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

    def _on_rebuild_db(self) -> None:
        """Request a rebuild and quit; it happens at the next start."""
        from PyQt6.QtWidgets import QMessageBox
        folder = Path(self.hub.store.db_path).parent / "backups"
        lost = _live_only(self.hub.store.get_all())
        lost_text = (
            f"Achtung: {lost} QSO(s) kamen nur live an (UDP oder Peer-Sync) und "
            "stehen in keinem Log und bei keinem Dienst. Sie sind danach weg.\n\n"
            if lost else "")
        reply = QMessageBox.warning(
            self, "Datenbank neu aufbauen",
            lost_text +
            "Der Hub sichert die Datenbank, leert sie und liest beim nächsten "
            "Start alle aktiven Quellen vollständig neu ein.\n\n"
            "Zurück kommt nur, was in den eingeschalteten Quellen steht. QSOs, "
            "die nur per UDP empfangen wurden, gehen verloren, ebenso Lookups "
            "und Zusammenführungen. Gelöschte QSOs können wieder auftauchen. "
            "LoTW und eQSL werden seit dem 01.01.1970 abgerufen. Nichts wird "
            "erneut hochgeladen.\n\n"
            f"Sicherungen: {folder}\n\n"
            "ADIF Hub wird jetzt beendet. Bitte danach neu starten.",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Ok:
            return
        backup.request_rebuild(self.hub.store.db_path)
        self.close()
