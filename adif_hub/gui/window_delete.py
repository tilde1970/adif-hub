"""Deleting QSOs, here and in the online logbooks, and restoring them."""

from __future__ import annotations
import threading
from pathlib import Path
from PyQt6.QtCore import Qt
from ..core.adif_parser import AdifParser
from ..core import online_delete
from ..core.qso import QSO, upload_key
from .qso_table import qso_key




class DeleteActions:
    """Deleting QSOs, here and in the online logbooks, and restoring them."""

    def _delete_selected(self) -> None:
        rows = self._selected_rows()
        qsos = [self._model.record(r) for r in rows]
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
            "Sicherung gespeichert (Werkzeuge → Gelöschte oder geänderte "
            "QSOs wiederherstellen).\n\nBeim erneuten Einlesen der Logs werden "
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
        keys_without_id = {qso_key(q) for q in qsos if q._db_id is None}

        def _removed(q: QSO) -> bool:
            if q._db_id is not None:
                return q._db_id in ids
            return qso_key(q) in keys_without_id

        self._model.remove(
            [q for q in self._model.records() if _removed(q)])
        self._show_count()

    def _on_restore_deleted(self) -> None:
        """Read a safety copy of deleted QSOs back into the store."""
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        folder = Path(self.hub.store.db_path).parent / "backups"
        path, _ = QFileDialog.getOpenFileName(
            self, "QSOs wiederherstellen", str(folder),
            "Sicherungen (geloescht_*.adi geaendert_*.adi);;ADIF (*.adi *.adif)")
        if not path:
            return
        qsos = list(AdifParser.stream_file(Path(path), source="Wiederhergestellt"))
        for qso in qsos:
            qso._source = qso.extra.pop(
                online_delete.SOURCE_FIELD, "") or qso._source
        self.hub.store.restore(qsos)
        rows = [qso.extra.pop(online_delete.ROW_FIELD, "") for qso in qsos]
        written = False
        for qso, row in zip(qsos, rows):
            qso._live = False        # nothing is uploaded again
            # saved before an edit or merge: back into the same row
            if row.isdigit() and self.hub.store.put_back(qso, int(row), qsos):
                written = True
            else:
                self.hub.post(qso)
        if written:
            self._reload_table()
        QMessageBox.information(
            self, "Wiederherstellen",
            f"{len(qsos)} QSO(s) werden wieder in den Hub übernommen.\n\n"
            "Bei den Online-Diensten bleiben sie gelöscht.")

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
