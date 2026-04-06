# Changelog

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
