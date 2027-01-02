"""Actions on the marked rows: context menu, QLog, lookups, merging."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QMenu, QDialog,
    QDialogButtonBox, QListWidget, QListWidgetItem, QMessageBox, QProgressDialog,
)
from ..core import cabrillo, online_delete, wavelog_v2
from ..core.completer import fill_missing, incomplete
from ..core.qso import QSO
from .cabrillo_dialog import CabrilloDialog
from .file_dialog import ask_path
from .qso_table import qso_key, _COLUMN_LABELS
from .qlog_overwrite_dialog import QlogOverwriteDialog
from .merge_dialog import (
    MergeDialog,
)

log = logging.getLogger(__name__)




def differs(attr: str, old, new) -> bool:
    """Would the lookup value change what the log says?"""
    one, two = (str(v).strip().casefold() for v in (old, new))
    if attr == "gridsquare" and one.startswith(two):
        return False        # the log has it more precisely
    return one != two


class RecordActions:
    """Actions on the marked rows: context menu, QLog, lookups, merging."""

    def _on_table_context_menu(self, pos) -> None:
        """Right-click context menu on the QSO table."""
        rows = self._selected_rows()
        if not rows:
            return

        udp = next(
            (o for o in self.outputs if o.output_id == "udp_feed"), None)

        qlog_cfg = self._config.get("sources", {}).get("qlog", {})
        qlog_enabled = qlog_cfg.get("enabled", False)

        menu = QMenu(self)
        n = len(rows)
        suffix = f"  ({n} QSO{'s' if n != 1 else ''})"

        udp_action = None
        if udp is not None:
            udp_action = menu.addAction("Via UDP senden" + suffix)
            if not udp.enabled:
                udp_action.setText("Via UDP senden  (Ausgabe ist aus)")
                udp_action.setEnabled(False)

        qlog_action = None
        if qlog_enabled:
            qlog_action = menu.addAction("In QLog schreiben" + suffix)

        lotw = next(
            (o for o in self.outputs if o.output_id == "lotw_upload"), None)
        lotw_action = None
        if lotw is not None:
            lotw_action = menu.addAction("Zu LoTW hochladen" + suffix)

        wl_update_action = None
        if self._config.get("outputs", {}).get("wavelog", {}).get("v2_token"):
            wl_update_action = menu.addAction("In Wavelog aktualisieren" + suffix)

        if udp_action or qlog_action or lotw_action or wl_update_action:
            menu.addSeparator()

        # Callsign lookup actions
        qrz_cfg = self._config.get("sources", {}).get("qrz_logbook", {})
        qrz_lookup_action = None
        if qrz_cfg.get("username") and qrz_cfg.get("password"):
            qrz_lookup_action = menu.addAction(
                "Rufzeichen nachschlagen → QRZ.com" + suffix)

        hq_cfg = self._config.get("outputs", {}).get("hamqth_upload", {})
        hq_lookup_action = None
        if hq_cfg.get("username") and hq_cfg.get("password"):
            hq_lookup_action = menu.addAction(
                "Rufzeichen nachschlagen → HamQTH" + suffix)

        # QRZ.ru — always available, no credentials required
        qrzru_action = menu.addAction("Rufzeichen nachschlagen → QRZ.ru" + suffix)

        if qrz_lookup_action or hq_lookup_action or qrzru_action:
            menu.addSeparator()

        # Merge only available for exactly 2 selected rows
        merge_action = None
        if n == 2:
            merge_action = menu.addAction("Zeilen zusammenführen…")

        cabrillo_action = menu.addAction("Als Cabrillo exportieren…" + suffix)
        clear_fields_action = menu.addAction("Felder löschen…" + suffix)
        delete_action = menu.addAction("Löschen" + suffix)
        online_delete_action = menu.addAction("Löschen (auch online)…" + suffix)

        # Taken before the menu opens: rows move while it is open.
        qsos = [(row, self._model.record(row)) for row in rows]

        chosen = menu.exec(self._table.viewport().mapToGlobal(pos))
        if chosen is None:
            return

        if chosen == udp_action and udp is not None:
            sent = sum(udp.send(qso) for _, qso in qsos)
            text = f"{sent} QSO(s) per UDP gesendet."
            if sent < len(qsos):
                text += f" {len(qsos) - sent} fehlgeschlagen, siehe Log (Strg+L)."
            self.statusBar().showMessage(text, 8000)

        elif chosen == lotw_action and lotw is not None:
            self._upload_to_lotw(lotw, [q for _, q in qsos])

        elif chosen == wl_update_action and wl_update_action is not None:
            ids = [q._db_id for _, q in qsos if q._db_id is not None]
            selected = self.hub.store.get_by_ids(ids)
            self._plan_wavelog(
                lambda client: wavelog_v2.plan_from_hub(client, selected))

        elif chosen == qlog_action:
            self._write_to_qlog([q for _, q in qsos], do_backup=True,
                                offer_overwrite=True)

        elif chosen == qrz_lookup_action:
            self._run_callsign_lookup([q for _, q in qsos], "qrz")

        elif chosen == hq_lookup_action:
            self._run_callsign_lookup([q for _, q in qsos], "hamqth")

        elif chosen == qrzru_action:
            self._run_callsign_lookup([q for _, q in qsos], "qrzru")

        elif chosen == cabrillo_action:
            self._export_cabrillo([q for _, q in qsos])
        elif chosen == merge_action and len(qsos) == 2:
            self._merge_two_qsos(qsos[0][0], qsos[0][1], qsos[1][0], qsos[1][1])

        elif chosen == clear_fields_action:
            self._clear_qso_fields([q for _, q in qsos])

        elif chosen == delete_action:
            self._delete_qsos(rows, [q for _, q in qsos])

        elif chosen == online_delete_action:
            self._delete_online([q for _, q in qsos])

    def _write_to_qlog(self, qsos: list, do_backup: bool = False,
                       offer_overwrite: bool = False) -> None:
        """Write QSOs directly into QLog's SQLite contacts table."""
        from PyQt6.QtWidgets import QMessageBox
        from ..core.qlog_writer import (
            write_qsos_to_qlog, plan_overwrites, apply_overwrites, _DEFAULT_DB)

        # Re-fetch QSOs from the store by db_id to guarantee we use the latest
        # merged data (the in-memory UserRole reference can be stale after
        # multiple merge cycles update different GUI rows).
        db_ids = [q._db_id for q in qsos if q._db_id is not None]
        fresh = self.hub.store.get_by_ids(db_ids)
        # Keep any QSOs without a db_id as-is (shouldn't happen in practice)
        orphans = [q for q in qsos if q._db_id is None]
        qsos = fresh + orphans

        qlog_cfg = self._config.get("sources", {}).get("qlog", {})
        db_path = Path(qlog_cfg.get("db_path", str(_DEFAULT_DB))).expanduser()

        overwrite: list[dict] = []
        overwritten = 0
        try:
            if offer_overwrite:
                changes = plan_overwrites(qsos, db_path)
                if changes:
                    dialog = QlogOverwriteDialog(
                        changes, self, lookups=self._lookup_services())
                    if not dialog.exec():
                        return
                    overwrite = dialog.selected()
            inserted, merged, skipped, max_id, backup_path = \
                write_qsos_to_qlog(qsos, db_path, backup=do_backup)
            if overwrite:   # after the backup above
                overwritten = apply_overwrites(overwrite, db_path)
        except FileNotFoundError as exc:
            QMessageBox.warning(self, "QLog", str(exc))
            return
        except Exception as exc:
            QMessageBox.critical(self, "QLog – Fehler", str(exc))
            return

        # Tell the QLog poller to skip the newly inserted rows so they don't
        # come back through the hub as live QSOs and appear as duplicates.
        if max_id:
            from ..sources.qlog import QlogSource
            for src in self.sources:
                if isinstance(src, QlogSource):
                    src.advance_past(max_id)
                    break

        parts = []
        if backup_path:
            parts.append(f"Backup: {backup_path.name}")
        if inserted:
            parts.append(f"{inserted} QSO(s) neu eingefügt")
        if merged:
            parts.append(f"{merged} QSO(s) mit fehlenden Feldern ergänzt")
        if skipped:
            parts.append(
                f"{skipped} QSO(s) bereits vorhanden, keine leeren Felder")
        if overwritten:
            parts.append(f"{overwritten} Wert(e) überschrieben")
        if merged or overwritten:
            parts.append("QLog neu starten, um die Änderungen zu sehen.")
        QMessageBox.information(
            self, "In QLog geschrieben", "\n".join(parts) or "Keine QSOs."
        )

    def _clear_qso_fields(self, qsos: list[QSO]) -> None:
        """Show a dialog to select individual fields for clearing."""
        from dataclasses import fields as dc_fields
        from PyQt6.QtWidgets import QMessageBox

        # Fields that must not be cleared (identity / core)
        _PROTECTED = frozenset({
            "call", "qso_date", "time_on", "band", "mode",
            "freq", "rst_sent", "rst_rcvd",
        })

        # Collect all non-empty clearable fields across all selected QSOs.
        # Key: field name → display label + example value
        candidate: dict[str, str] = {}
        for qso in qsos:
            for f in dc_fields(qso):
                if f.name.startswith("_") or f.name in _PROTECTED | {"extra"}:
                    # Special case: allow clearing the source label
                    if f.name == "_source" and getattr(qso, "_source", ""):
                        src_val = qso._source
                        candidate["_source"] = f"Quellen  =  {src_val}"
                    continue
                val = getattr(qso, f.name)
                if val is None or val == "":
                    continue
                label = _COLUMN_LABELS.get(f.name, f.name.replace("_", " "))
                example = str(val)
                if len(example) > 40:
                    example = example[:37] + "…"
                candidate[f.name] = f"{label}  =  {example}"
            for k, v in qso.extra.items():
                if v:
                    example = str(v)
                    if len(example) > 40:
                        example = example[:37] + "…"
                    candidate[f"extra:{k}"] = f"{k} (extra)  =  {example}"

        if not candidate:
            QMessageBox.information(self, "Felder löschen",
                                    "Keine löschbaren Felder vorhanden.")
            return

        # Build dialog
        dlg = QDialog(self)
        dlg.setWindowTitle("Felder löschen")
        dlg.setMinimumWidth(420)
        layout = QVBoxLayout(dlg)

        n = len(qsos)
        layout.addWidget(QLabel(
            f"Felder zum Löschen wählen ({n} QSO{'s' if n != 1 else ''}):\n"
            "Geschützte Felder (Rufzeichen, Datum, Band, Mode) sind nicht aufgeführt.\n"
            "Vorher wird eine Sicherung gespeichert."
        ))

        lst = QListWidget()
        lst.setAlternatingRowColors(True)
        for key, label in sorted(candidate.items()):
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setCheckState(Qt.CheckState.Unchecked)
            lst.addItem(item)
        layout.addWidget(lst)

        # Select-all / none buttons
        btn_row = QHBoxLayout()
        btn_all = QPushButton("Alle auswählen")
        btn_none = QPushButton("Keine")
        btn_all.clicked.connect(
            lambda: [lst.item(i).setCheckState(Qt.CheckState.Checked)
                     for i in range(lst.count())])
        btn_none.clicked.connect(
            lambda: [lst.item(i).setCheckState(Qt.CheckState.Unchecked)
                     for i in range(lst.count())])
        btn_row.addWidget(btn_all)
        btn_row.addWidget(btn_none)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        # Collect chosen field names
        to_clear = [
            lst.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(lst.count())
            if lst.item(i).checkState() == Qt.CheckState.Checked
        ]
        if not to_clear:
            return

        if not self._save_before_change(qsos, "Felder löschen"):
            return

        # Apply to all selected QSOs
        changed_count = 0
        for qso in qsos:
            changed = False
            for key in to_clear:
                if key == "_source":
                    if qso._source:
                        qso._source = ""
                        changed = True
                elif key.startswith("extra:"):
                    ek = key[6:]
                    if ek in qso.extra:
                        del qso.extra[ek]
                        changed = True
                else:
                    current = getattr(qso, key, None)
                    if current is None or current == "":
                        continue
                    # Reset to None for Optional fields, "" for str fields
                    reset = None if current is not None and not isinstance(
                        current, str) else ""
                    setattr(qso, key, reset)
                    changed = True
            if changed and qso._db_id is not None:
                # insert_or_merge silently ignores empty values, so we need
                # an explicit NULL-update for cleared fields.
                self.hub.store.clear_fields(qso._db_id, to_clear)
                changed_count += 1

        if changed_count:
            for qso in qsos:
                self._update_row(qso)
            self.statusBar().showMessage(
                f"{len(to_clear)} Feld(er) bei {changed_count} QSO(s) gelöscht.",
                4000)

    def _save_before_change(self, qsos: list[QSO], title: str) -> bool:
        """Keep the stored state of *qsos*; False if that is not possible."""
        from PyQt6.QtWidgets import QMessageBox

        stored = self.hub.store.get_by_ids(
            [q._db_id for q in qsos if q._db_id is not None])
        try:
            online_delete.save_copy(
                stored, Path(self.hub.store.db_path).parent / "backups",
                changed=True)
        except OSError as exc:
            QMessageBox.critical(
                self, title,
                f"Keine Sicherung möglich, nichts geändert:\n{exc}")
            return False
        return True

    def _merge_two_qsos(
        self, row_a: int, qso_a: QSO, row_b: int, qso_b: QSO
    ) -> None:
        """Show MergeDialog for two selected QSOs, apply the result, delete the loser."""
        # Row objects can be stale after merges: start from the stored data.
        stored = {q._db_id: q for q in self.hub.store.get_by_ids(
            [i for i in (qso_a._db_id, qso_b._db_id) if i is not None])}
        if len(stored) != 2:
            self.statusBar().showMessage(
                "Zusammenführen nicht möglich: QSO nicht in der Datenbank", 6000)
            return
        qso_a, qso_b = stored[qso_a._db_id], stored[qso_b._db_id]
        dlg = MergeDialog(qso_a, qso_b, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        keeper, choices = dlg.result_choices()

        if keeper == "a":
            base_qso, del_qso = qso_a, qso_b
        else:
            base_qso, del_qso = qso_b, qso_a

        # Apply user's field choices to base_qso
        from dataclasses import fields as dc_fields
        dc_field_names = {
            f.name for f in dc_fields(base_qso)
            if not f.name.startswith("_") and f.name != "extra"
        }
        for fname, side in choices.items():
            src = qso_a if side == "a" else qso_b
            if fname.startswith("extra:"):
                ek = fname[6:]
                val = src.extra.get(ek, "")
                if val:
                    base_qso.extra[ek] = val
            elif fname in dc_field_names:
                val = getattr(src, fname)
                if val is not None and val != "":
                    setattr(base_qso, fname, val)

        # Persist the chosen values and remove the other record
        if not self._save_before_change([*stored.values()], "Zusammenführen"):
            return
        updated_qso = self.hub.store.merge_records(base_qso, del_qso)

        # Remove the other record's row, then refresh the keeper's. The rows
        # are looked up now: they may have moved while the dialog was open.
        gone = self._model.find(del_qso)
        if gone is not None:
            self._model.remove([gone])
        self._update_row(updated_qso)
        self._show_count()
        self.statusBar().showMessage("QSOs erfolgreich zusammengeführt", 4000)

    def _on_export_cabrillo(self) -> None:
        """Menu: the marked rows (context menu: the same)."""
        rows = [r for r in self._selected_rows() if not self._table.isRowHidden(r)]
        if not rows:
            QMessageBox.information(
                self, "Cabrillo exportieren",
                "Bitte zuerst die QSOs des Contests in der Tabelle markieren "
                "(Strg+A markiert alle angezeigten).")
            return
        self._export_cabrillo([self._model.record(r) for r in rows])

    def _export_cabrillo(self, records: list[QSO]) -> None:
        title = "Cabrillo exportieren"
        # the rows may be older than the database
        ids = [q._db_id for q in records if q._db_id is not None]
        qsos = self.hub.store.get_by_ids(ids) + [
            q for q in records if q._db_id is None]
        dialog = CabrilloDialog(qsos, self._config.get("cabrillo") or {}, self)
        if not dialog.exec():
            return
        header, options = dialog.header(), dialog.options()
        if not options["callsign"] or not dict(header).get("CONTEST"):
            QMessageBox.warning(self, title, "Contest und Rufzeichen fehlen.")
            return
        self._config["cabrillo"] = dialog.settings()
        self._save_config()

        text, problems = cabrillo.build(qsos, header, **options)
        if problems:
            shown = "\n".join(problems[:10])
            if len(problems) > 10:
                shown += f"\n… und {len(problems) - 10} weitere"
            if QMessageBox.question(
                    self, title,
                    f"Im Log fehlt etwas (steht dann als „?“ darin):\n\n{shown}"
                    "\n\nTrotzdem speichern?") != QMessageBox.StandardButton.Yes:
                return
        name = f"{options['callsign']}_{dict(header)['CONTEST']}".replace("/", "-")
        path = ask_path(self, title, str(Path.home() / f"{name}.log"), "save",
                        "Cabrillo (*.log *.cbr);;Alle Dateien (*)")
        if not path:
            return
        try:
            Path(path).write_text(text, encoding="ascii", errors="replace")
        except OSError as exc:
            QMessageBox.critical(self, title, str(exc))
            return
        count = text.count("\nQSO: ")
        QMessageBox.information(
            self, title, f"{count} QSO(s) gespeichert nach:\n{path}")

    def _on_fill_names(self) -> None:
        """Complete name and QTH of all stored QSOs that lack them."""
        from ..utils.callsign_lookup import QrzXmlLookup

        title = "Fehlende Namen/QTH ergänzen"
        if self._fill_stop is not None:
            QMessageBox.information(self, title, "Die Ergänzung läuft schon.")
            return
        cfg = self._config.get("sources", {}).get("qrz_logbook", {})
        if not (cfg.get("username") and cfg.get("password")):
            QMessageBox.information(
                self, title, "Bitte zuerst Benutzername und Passwort unter "
                "Datei → Konfigurieren… bei QRZ.com eintragen.")
            return
        todo = incomplete(self.hub.store.get_all())
        if not todo:
            QMessageBox.information(self, title, "Alle QSOs haben Name und QTH.")
            return
        calls = len({q.call.upper() for q in todo})
        if QMessageBox.question(
                self, title,
                f"{len(todo)} QSO(s) ohne Name oder QTH, {calls} Rufzeichen bei "
                "QRZ.com nachschlagen?\n\nNur leere Felder werden gefüllt, und "
                "nur in der Datenbank des Hubs. Abbrechen ist jederzeit "
                "möglich, Gefülltes bleibt.") != QMessageBox.StandardButton.Yes:
            return

        stop = self._fill_stop = threading.Event()
        self._fill_count = 0
        dialog = self._fill_dialog = QProgressDialog(
            "Frage QRZ.com ab…", "Abbrechen", 0, calls, self)
        dialog.setWindowTitle(title)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.canceled.connect(stop.set)
        dialog.show()
        lookup = QrzXmlLookup(cfg["username"], cfg["password"])

        def _work() -> None:
            try:
                error = fill_missing(
                    self.hub.store, lookup, todo, stop=stop,
                    on_updated=self._bridge.fill_updated.emit,
                    on_progress=self._bridge.fill_progress.emit)
            except Exception as exc:
                log.exception("Filling name/QTH failed")
                error = str(exc)
            self._bridge.fill_done.emit(error)

        self._fill_thread = threading.Thread(
            target=_work, name="fill-names", daemon=True)
        self._fill_thread.start()

    def _on_fill_updated(self, qso: QSO) -> None:
        self._fill_count += 1
        self._update_row(qso)

    def _on_fill_progress(self, done: int, total: int) -> None:
        if self._fill_stop is not None and not self._fill_stop.is_set():
            self._fill_dialog.setLabelText(
                f"{done} von {total} Rufzeichen, {self._fill_count} QSO(s) ergänzt")
            self._fill_dialog.setValue(done)

    def _on_fill_done(self, error: str) -> None:
        cancelled = self._fill_stop.is_set()
        self._fill_stop = None
        self._fill_dialog.canceled.disconnect()    # closing is no cancelling
        self._fill_dialog.close()
        self._fill_dialog.deleteLater()
        text = f"{self._fill_count} QSO(s) ergänzt."
        if cancelled:
            text = "Abgebrochen. " + text
        if error:
            QMessageBox.warning(self, "Fehlende Namen/QTH ergänzen",
                                f"{error}\n\n{text}")
        else:
            QMessageBox.information(self, "Fehlende Namen/QTH ergänzen", text)

    def _stop_filling(self) -> None:
        """Before the store closes."""
        if self._fill_stop is not None:
            self._fill_stop.set()
            self._fill_thread.join(2)

    def _run_callsign_lookup(self, qsos: list[QSO], service: str) -> None:
        """Look up callsign data for a list of QSOs in a background thread."""
        import threading
        from ..utils.callsign_lookup import QrzXmlLookup, HamqthXmlLookup, QrzRuScraper

        if service == "qrz":
            cfg = self._config.get("sources", {}).get("qrz_logbook", {})
            lookup = QrzXmlLookup(cfg["username"], cfg["password"])
            label = "QRZ.com"
        elif service == "qrzru":
            lookup = QrzRuScraper()
            label = "QRZ.ru"
        else:
            cfg = self._config.get("outputs", {}).get("hamqth_upload", {})
            lookup = HamqthXmlLookup(cfg["username"], cfg["password"])
            label = "HamQTH"

        self.statusBar().showMessage(
            f"Rufzeichen-Lookup via {label} ({len(qsos)} QSO(s))…", 0)

        def _worker() -> None:
            cache: dict[str, dict | Exception] = {}
            results: list[tuple] = []
            # (qso, field, new value): differs from the log, the user decides
            differing: list[tuple] = []
            # summary: callsign → (filled_fields: list[str], error_msg | None)
            summary: dict[str, tuple[list[str], str | None]] = {}
            for qso in qsos:
                call = qso.call.upper()
                if call not in cache:
                    try:
                        cache[call] = lookup.lookup(call)
                    except Exception as exc:
                        log.warning("Lookup %s fehlgeschlagen: %s", call, exc)
                        cache[call] = exc
                raw = cache[call]
                if isinstance(raw, Exception):
                    summary[call] = ([], str(raw))
                    continue
                fields: dict = raw
                if not fields:
                    summary.setdefault(call, ([], None))
                    continue
                changed = False
                prev_fields, prev_err = summary.get(call, ([], None))
                newly_filled: list[str] = list(prev_fields)
                for attr, val in fields.items():
                    old = getattr(qso, attr, None)
                    if not val:
                        continue
                    if not old:
                        setattr(qso, attr, val)
                        changed = True
                        newly_filled.append(attr)
                    elif differs(attr, old, val):
                        differing.append((qso, attr, val))
                summary[call] = (newly_filled, prev_err)
                if changed:
                    qso._from_update = True   # overwrite existing DB values
                    qso._source = ""          # don't re-append source label
                    updated_qso, _ = self.hub.store.insert_or_merge(qso)
                    results.append((qso_key(qso), updated_qso))
            self._bridge.lookup_results_ready.emit((results, summary, differing))

        threading.Thread(
            target=_worker, name="callsign-lookup", daemon=True).start()

    def _on_lookup_results(self, payload: tuple) -> None:
        """Called in the main thread after a callsign lookup completes."""
        from PyQt6.QtWidgets import QMessageBox
        results, summary, differing = payload
        for key, updated_qso in results:
            self._update_row(updated_qso)

        n_updated = len(results)
        self.statusBar().showMessage(
            f"Lookup abgeschlossen: {n_updated} QSO(s) aktualisiert", 6000)

        # Build a human-readable per-callsign summary
        lines: list[str] = []
        for call in sorted(summary):
            filled_fields, err = summary[call]
            if err:
                lines.append(f"{call}: Fehler — {err}")
            elif filled_fields:
                fields_str = ", ".join(filled_fields)
                lines.append(f"{call}: {fields_str}")
            elif any(q.call.upper() == call for q, _, _ in differing):
                lines.append(f"{call}: abweichende Angaben (nächstes Fenster)")
            else:
                lines.append(f"{call}: nicht gefunden / keine neuen Daten")

        if lines:
            QMessageBox.information(
                self, "Rufzeichen-Lookup — Ergebnis",
                "\n".join(lines))
        if differing:
            from .replace_dialog import ReplaceDialog
            dialog = ReplaceDialog(differing, parent=self)
            if dialog.exec():
                self._replace_fields(dialog.chosen())

    def _replace_fields(self, chosen: list[tuple]) -> None:
        """Write the lookup values the user confirmed."""
        per_qso: dict[int, tuple] = {}
        for qso, attr, val in chosen:
            per_qso.setdefault(id(qso), (qso, {}))[1][attr] = val
        for qso, values in per_qso.values():
            # only what identifies the contact, plus the confirmed values
            update = QSO(**{name: getattr(qso, name) for name in (
                "call", "qso_date", "time_on", "band", "mode",
                "station_callsign", "my_gridsquare", "sat_name",
                "prop_mode", "stx")})
            for attr, val in values.items():
                setattr(update, attr, val)
            update._from_update = True
            stored, _ = self.hub.store.insert_or_merge(update)
            self._update_row(stored)
        if per_qso:
            self.statusBar().showMessage(
                f"{len(per_qso)} QSO(s) geändert", 6000)

    def _on_qlog_fix_encoding(self) -> None:
        """Repair mis-decoded text in the QLog database, after confirmation."""
        from PyQt6.QtWidgets import QMessageBox
        from ..core import qlog_writer

        cfg = self._config.get("sources", {}).get("qlog", {})
        path = Path(cfg.get("db_path") or qlog_writer._DEFAULT_DB).expanduser()
        try:
            changes = qlog_writer.plan_encoding_fixes(path)
            if not changes:
                QMessageBox.information(self, "QLog", "Nichts zu ändern.")
                return
            dialog = QlogOverwriteDialog(
                changes, self, hint="alles andere bleibt, wie es ist. "
                "Bitte QLog vorher beenden.", lookups=self._lookup_services())
            if not dialog.exec() or not dialog.selected():
                return
            backup_path = qlog_writer.backup_qlog_db(path)
            done = qlog_writer.apply_overwrites(dialog.selected(), path)
        except Exception as exc:
            QMessageBox.critical(self, "QLog – Fehler", str(exc))
            return
        QMessageBox.information(
            self, "QLog", f"{done} Wert(e) korrigiert.\nSicherung: {backup_path}")

    def _on_export_all_to_qlog_backup(self) -> None:
        self._export_all_to_qlog(do_backup=True)

    def _export_all_to_qlog(self, do_backup: bool) -> None:
        """Write all QSOs from the hub store to QLog with optional backup."""
        from PyQt6.QtWidgets import QMessageBox
        from ..core.qlog_writer import _DEFAULT_DB

        qlog_cfg = self._config.get("sources", {}).get("qlog", {})
        db_path = Path(qlog_cfg.get("db_path", str(_DEFAULT_DB))).expanduser()

        label = "mit Backup" if do_backup else "ohne Backup"
        all_qsos = self.hub.store.get_all()
        n = len(all_qsos)
        if not n:
            QMessageBox.information(self, "QLog Export", "Keine QSOs im Hub vorhanden.")
            return

        confirm = QMessageBox.question(
            self, "Alle QSOs → QLog",
            f"{n} QSO(s) in\n{db_path}\nschreiben ({label})?\n\n"
            "Bitte QLog vorher beenden.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        self._write_to_qlog(all_qsos, do_backup=do_backup)
