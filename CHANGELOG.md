# Changelog

## v0.5.0 — 2026-12-27

### Neu
- **Status „gedrosselt“**: Online-Quellen zeigen einen blauen Punkt mit Countdown bis zum nächsten Abruf; die ↻-Schaltfläche ruft sofort ab.
- **Einstellungen**: Unter Passwort- und API-Key-Feldern steht ein Hinweis, wenn ein Wert im Schlüsselbund gespeichert ist.

### Geändert
- **Fenster schließen (X)** beendet ADIF Hub, statt ihn in den Tray zu minimieren.
- **Schnellerer Start**: Tray, Tabelle, UAAC-Ausgabe und Schlüsselbund werden parallel bzw. verzögert geladen.

### Fixes
- **Fehlende QSOs nach Neustart**: WSJT-X-, MSHV- und FLdigi-Logs sowie QLog, Log4OM und CQRLOG werden beim Start vollständig gelesen und fehlende QSOs ergänzt. Vorhandene Einträge bleiben unverändert. Im Hub gelöschte QSOs, die noch in einem Quell-Log stehen, erscheinen dadurch wieder.
- **HamQTH-Upload**: korrektes Kommando und Auswertung über den HTTP-Status.
- **eQSL**: Datumsformat der Abfrage korrigiert, Fehlermeldung des Servers wird angezeigt.
- Versionsnummer in „About“ und im ADIF-Header stammt aus dem Paket.

### Entfernt
- Club Log (Quelle und Upload).

---

## v0.4.0 — 2026-08-04

### Neu

#### Sicherheit
- **Passwörter/API-Keys im OS-Schlüsselbund**: Alle Zugangsdaten (LoTW, eQSL, Club Log, QRZ.com, Wavelog, HamQTH, HRDLog, CQRLOG) werden jetzt im OS-Keyring (GNOME Keyring / KWallet / macOS Keychain / Windows Credential Manager) gespeichert statt im Klartext in `config.yaml`. Bestehende Klartext-Secrets werden beim ersten Start automatisch migriert und aus der YAML entfernt. Ohne verfügbaren Keyring (z. B. headless ohne DBus) fällt ADIF Hub transparent auf die alte Klartext-Speicherung zurück.

#### Quellen
- **Wavelog-Abruf**: Neue Quelle, die QSOs inkl. Upload-Status-Feldern (`LOTW_QSL_SENT`, `EQSL_QSL_SENT`, `QRZCOM_QSO_UPLOAD_STATUS`, …) über die Wavelog-REST-API abruft und die lokale Anzeige aktualisiert. URL/API-Key/Station Profile ID werden mit dem bestehenden Wavelog-Upload-Ausgang geteilt.

### Fixes
- **LoTW-Upload**: Ein dauerhafter tqsl-Konfigurationsfehler (z. B. fehlende `station_location`) blockiert jetzt zuverlässig die Warteschlange statt jede folgende QSO einzeln erneut fehlschlagen zu lassen; Zurücksetzen durch Aus-/Wiedereinschalten der Ausgabe im GUI.

---

## v0.3.0 — 2026-04-09

### Neu

#### GUI
- **Log-Viewer** (`Hilfe → Log anzeigen…` / `Strg+L`): Zeigt alle Meldungen seit Programmstart (aus Datei geladen) sowie neue Meldungen live; farbcodiert nach Level (DEBUG=grau, INFO=weiß, WARNING=gelb, ERROR=rot); minimierbares Fenster mit Titelleisten-Schaltfläche
- **Farbige Status-Punkte** im Quellen/Ausgaben-Panel: Kompakter 10 px Kreis statt farbigem Schaltflächen-Hintergrund; Farben: grün=aktiv, amber=verbindet, grau=inaktiv, rot=Fehler; Deaktivierung dimmt Punkt und Label
- **Source-Badges** in der QSO-Tabelle: Statt Text „WSJT-X ADIF+QLog+eQSL" zeigt die Source-Spalte farbige Mini-Badges pro Quelle (`WA`, `QL`, `EQ` …) mit Tier-Farbcodierung; Hover-Tooltip zeigt vollständigen Quelltext
- **Zeilen-Zusammenführungsdialog**: Genau zwei QSOs auswählen → Rechtsklick → „Zeilen zusammenführen…" — Keeper wählen, je Feld zwischen QSO A und B entscheiden

#### Ausgaben
- **Manueller Exportmodus** für ADIF und UAAC (`manual: true` in der Konfiguration): Datei wird nicht automatisch bei jedem QSO geschrieben; Schreiben via ↓-Schaltfläche im Panel oder `Strg+E` (schreibt alle manuellen Outputs auf einmal)
- **UAAC-Debounce**: UAAC-Datei wird nicht mehr bei jedem einzelnen QSO neu geschrieben, sondern 1 s nach dem letzten Ereignis (threading.Timer)
- `write_now()` erzeugt immer einen vollständigen Snapshot aller QSOs aus der Datenbank

#### Online-Quellen — Throttling
- **Persistente Poll-Zeit** für LoTW, eQSL, ClubLog und QRZ.com Logbuch: Der Zeitpunkt des letzten erfolgreichen Abrufs wird in `~/.local/share/adif_hub/{quelle}_last_poll.txt` gespeichert
- Beim App-Neustart innerhalb des konfigurierten `poll_hours`-Fensters wartet die Quelle die Restzeit ab (Status: „Nächster Abruf in N Min.") statt sofort erneut zu fetchen

### Fixes
- **ADIF-Watch Quellname**: `AdifFileSource` schrieb neue QSOs in der Tail-Watch-Phase mit dem rohen Dateinamen (`wsjtx_log.adi`) statt dem konfigurierten Label (`WSJT-X ADIF`) als `_source`-Wert — behoben; alle Pfade (History-Import, Tail-Watch) nutzen jetzt einheitlich `label or filename`
- **DB-Migration bei Start**: `QsoStore._migrate_source_names()` bereinigt einmalig bestehende Legacy-`_source`-Werte (`wsjtx_log.adi` → `WSJT-X ADIF`, `mshvlog.adi` → `MSHV ADIF`) und dedupliziert zusammengesetzte Strings

---

## v0.2.0 — 2026-04-06

### Neu

#### Peer-to-Peer LAN Sync
- Zwei ADIF-Hub-Instanzen können direkt im LAN synchronisiert werden (z. B. Shack-PC ↔ Portabel-Laptop)
- HTTP-Server mit HMAC-SHA256-Authentifizierung — kein Sync ohne passenden Schlüssel
- Schlüssel wird beim ersten Start automatisch generiert (`~/.config/adif_hub/sync_key.txt`)
- Neuer Tab „Peer Sync" im Konfigurationsdialog
- Menü **Sync → Jetzt synchronisieren** (`Ctrl+Shift+S`), Ergebnis in der Statusleiste

#### Windows-Unterstützung
- Automatische Erkennung des tqsl-Pfads auf Windows (`Program Files (x86)\ARRL\tQSL\tqsl.exe`)
- GitHub Actions baut `ADIF-Hub-Windows.zip` bei jedem Release-Tag

#### CI/CD
- GitHub Actions Workflow für Linux AppImage (`ADIF-Hub-x86_64.AppImage`)
- GitHub Actions Workflow für Windows ZIP (`ADIF-Hub-Windows.zip`)
- Artefakte werden automatisch ans GitHub Release angehängt

#### UAAC-Filter
- Neues `min_sources`-Setting: nur QSOs exportieren, die von mindestens N Quellen bestätigt wurden
- Im Config-Dialog unter „Ausgaben → UAAC" einstellbar

### Fixes
- GUI fror nach dem Schließen des Konfigurationsdialogs ein — LoTW/eQSL-Threads schliefen stundenlang; jetzt via `threading.Event` sofort unterbrechbar
- UAAC-Datei wurde nicht angelegt, wenn keine neuen Live-QSOs ankamen — bestehende Store-QSOs werden beim Start vorgeladen
- Club Log: `loadedsince.php` existiert nicht (HTTP 404) — Upload-Output schreibt `clublog_qso_upload_status = Y` direkt nach erfolgreichem Upload zurück in den Store

---

## v0.1.0 — 2026-04-06

Erster stabiler Release.

### Features

#### QSL-Status
- Traffic-Light-Farben für QSL-Felder in der Tabelle (Y=grün, R=amber, N=grau, I=rot)
- Strikte Trennung: `qsl_sent`/`qsl_rcvd` (Papier-QSL) vs. `eqsl_qsl_*` / `lotw_qsl_*`
- LoTW- und eQSL-Importe überschreiben keine generischen QSL-Felder mehr

#### Neue Integrationen
- **eQSL** — HTML-Redirect-Fix, robuste Fehlerbehandlung
- **Club Log Upload** — Real-Time API (`clublog.org/realtime.php`)
- **HamLog.eu** — Upload-Output mit API-Key
- **QRZ.com Logbook** — Download-Quelle mit Paginierung
- **Log4OM 2** — SQLite-Quelle mit automatischer Tabellen-/Spaltenerkennung
- **HamQTH** — Upload-Output
- **Rufzeichen-Lookup** — QRZ.com + HamQTH via Rechtsklick-Menü

#### Konfigurationsdialog
- Komplett überarbeitet: 14 Tabs, jeder Dienst hat seinen eigenen Tab
- Log-Level-Änderung wirkt sofort ohne Neustart

#### GUI
- Alle ADIF-Felder als wählbare Tabellenspalten
- Drag & Drop Spaltenreihenfolge
- Rechtsklick: QSO löschen, direkt in QLog schreiben, Rufzeichen-Lookup
- Status-Panel: Sync-Zeitstempel inline neben Button
- Programmatisch erzeugtes App-Icon (Antenne + Signalbögen)

#### QLog-Integration
- Hash-basierte Änderungserkennung (kein `updated_at`-Feld nötig)
- Felder aus anderen Quellen werden zurück in QLog gemergt
- On-Demand-Export mit optionalem DB-Backup

#### Kernverbesserungen
- Streaming ADIF-Parser mit `mmap` und robuster Encoding-Erkennung
- SQLite WAL-Mode + separate Read-Connection für bessere Concurrency
- `deduplicate()`: Bug bei `_merged`-Zähler behoben
- Aktivierungszustand aller Dienste wird über Neustarts hinweg gespeichert


### Neu

#### Peer-to-Peer LAN Sync
- Zwei ADIF-Hub-Instanzen können direkt im LAN synchronisiert werden (z. B. Shack-PC ↔ Portabel-Laptop)
- HTTP-Server mit HMAC-SHA256-Authentifizierung — kein Sync ohne passenden Schlüssel
- Schlüssel wird beim ersten Start automatisch generiert (`~/.config/adif_hub/sync_key.txt`)
- Neuer Tab „Peer Sync" im Konfigurationsdialog
- Menü **Sync → Jetzt synchronisieren** (`Ctrl+Shift+S`), Ergebnis in der Statusleiste

#### Windows-Unterstützung
- Automatische Erkennung des tqsl-Pfads auf Windows (`Program Files (x86)\ARRL\tQSL\tqsl.exe`)
- GitHub Actions baut `ADIF-Hub-Windows.zip` bei jedem Release-Tag

#### CI/CD
- GitHub Actions Workflow für Linux AppImage (`ADIF-Hub-x86_64.AppImage`)
- GitHub Actions Workflow für Windows ZIP (`ADIF-Hub-Windows.zip`)
- Artefakte werden automatisch ans GitHub Release angehängt

#### UAAC-Filter
- Neues `min_sources`-Setting: nur QSOs exportieren, die von mindestens N Quellen bestätigt wurden
- Im Config-Dialog unter „Ausgaben → UAAC" einstellbar

### Fixes
- GUI fror nach dem Schließen des Konfigurationsdialogs ein — LoTW/eQSL-Threads schliefen stundenlang; jetzt via `threading.Event` sofort unterbrechbar
- UAAC-Datei wurde nicht angelegt, wenn keine neuen Live-QSOs ankamen — bestehende Store-QSOs werden beim Start vorgeladen
- Club Log: `loadedsince.php` existiert nicht (HTTP 404) — Upload-Output schreibt `clublog_qso_upload_status = Y` direkt nach erfolgreichem Upload zurück in den Store

---

## v0.1.0 — 2026-04-06

Erster stabiler Release.

### Features

#### QSL-Status
- Traffic-Light-Farben für QSL-Felder in der Tabelle (Y=grün, R=amber, N=grau, I=rot)
- Strikte Trennung: `qsl_sent`/`qsl_rcvd` (Papier-QSL) vs. `eqsl_qsl_*` / `lotw_qsl_*`
- LoTW- und eQSL-Importe überschreiben keine generischen QSL-Felder mehr

#### Neue Integrationen
- **eQSL** — HTML-Redirect-Fix, robuste Fehlerbehandlung
- **Club Log Upload** — Real-Time API (`clublog.org/realtime.php`)
- **HamLog.eu** — Upload-Output mit API-Key
- **QRZ.com Logbook** — Download-Quelle mit Paginierung
- **Log4OM 2** — SQLite-Quelle mit automatischer Tabellen-/Spaltenerkennung
- **HamQTH** — Upload-Output
- **Rufzeichen-Lookup** — QRZ.com + HamQTH via Rechtsklick-Menü

#### Konfigurationsdialog
- Komplett überarbeitet: 14 Tabs, jeder Dienst hat seinen eigenen Tab
- Log-Level-Änderung wirkt sofort ohne Neustart

#### GUI
- Alle ADIF-Felder als wählbare Tabellenspalten
- Drag & Drop Spaltenreihenfolge
- Rechtsklick: QSO löschen, direkt in QLog schreiben, Rufzeichen-Lookup
- Status-Panel: Sync-Zeitstempel inline neben Button
- Programmatisch erzeugtes App-Icon (Antenne + Signalbögen)

#### QLog-Integration
- Hash-basierte Änderungserkennung (kein `updated_at`-Feld nötig)
- Felder aus anderen Quellen werden zurück in QLog gemergt
- On-Demand-Export mit optionalem DB-Backup

#### Kernverbesserungen
- Streaming ADIF-Parser mit `mmap` und robuster Encoding-Erkennung
- SQLite WAL-Mode + separate Read-Connection für bessere Concurrency
- `deduplicate()`: Bug bei `_merged`-Zähler behoben
- Aktivierungszustand aller Dienste wird über Neustarts hinweg gespeichert
