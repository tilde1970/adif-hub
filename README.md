# ADIF Hub

Zentraler ADIF-Aggregator für Amateur-Funk-Logging unter Linux und Windows, geschrieben in Python mit einer PyQt6-GUI.

Sammelt QSOs aus mehreren Quellen in Echtzeit, normalisiert sie in ein gemeinsames Datenmodell und leitet sie gleichzeitig an mehrere Ausgaben weiter. Alle QSOs werden in einer lokalen SQLite-Datenbank gespeichert und können jederzeit als vollständige ADIF-Datei exportiert werden.

---

## Quellen (Sources)

| Quelle | Transport | Hinweise |
|--------|-----------|----------|
| **WSJT-X** | UDP | Dekodiert `QSO Logged`-Pakete (Schema v2) |
| **WSJT-X ADIF** | Datei-Watch | Liest `wsjtx_log.adi` laufend mit |
| **MSHV** | UDP | Identisches Protokoll wie WSJT-X (LZ2HV, VHF/Schwachlicht) |
| **MSHV ADIF** | Datei-Watch | Liest `~/MSHV/log/mshvlog.adi` laufend mit |
| **FLdigi** | Datei-Watch | Verfolgt `~/.fldigi/logs/fldigi.adif` auf neue Einträge |
| **CQRLOG** | MySQL-Poll | Liest `cqrlog_main` via `pymysql` |
| **QLog** | SQLite-Poll | Liest QLog-Datenbank (read-only); erkennt Feldänderungen und synchronisiert sie zurück |
| **Log4OM 2** | SQLite-Poll | Liest Log4OM-Datenbank mit automatischer Tabellen- und Spaltenerkennung |
| **ADIF-Dateien** | Import/Watch | Einmaliger Bulk-Import oder kontinuierliches Mitlesen |
| **LoTW** | HTTPS API | Ruft bestätigte QSLs periodisch ab |
| **eQSL** | HTTPS API | Ruft eingehende QSLs periodisch ab |
| **QRZ.com Logbook** | HTTPS API | Ruft das QRZ.com-Logbuch periodisch ab |

## Ausgaben (Outputs)

| Ausgabe | Beschreibung |
|---------|--------------|
| **ADIF-Datei** | Hängt jedes neue QSO an eine `.adi`-Datei an |
| **UDP-Feed** | Sendet jedes QSO als ADIF-Record via UDP (z. B. für GridTracker) |
| **UAAC-Export** | Pflegt eine UAAC-kompatible ADIF-Datei (optional: Mindestanzahl Quellen) |
| **LoTW Upload** | Batch-Upload via `tqsl` (Linux & Windows) |
| **Wavelog** | Echtzeit-Upload an eine Wavelog-Instanz via REST-API |
| **QRZ.com Upload** | Echtzeit-Upload ins QRZ.com-Logbuch |
| **Club Log Upload** | Echtzeit-Upload via Club Log Real-Time API |
| **HamQTH Upload** | Echtzeit-Upload via HamQTH |
| **HamLog.eu Upload** | Echtzeit-Upload via HamLog.eu API |

## QSOs nach QLog übertragen

ADIF Hub kann QSOs direkt in QLog's SQLite-Datenbank schreiben — ohne ADIF-Datei-Umweg.

### Einzelne oder mehrere QSOs übertragen

1. QSOs in der Tabelle markieren (Mehrfachauswahl mit `Strg` oder `Shift`)
2. Rechtsklick → **In QLog schreiben**
3. Optional: Checkbox „Backup erstellen" aktiviert vor dem Schreiben eine timestampte Sicherungskopie (`qlog_backup_YYYYMMDD_HHMMSS.db`)

### Verhalten beim Schreiben

| Fall | Ergebnis |
|------|----------|
| QSO noch nicht in QLog | Neu eingefügt (alle verfügbaren Felder) |
| QSO vorhanden, Felder fehlen | Fehlende Felder ergänzt (z. B. Name, QTH, QSL-Status) |
| QSO vorhanden, alle Felder gesetzt | Übersprungen — keine Änderung nötig |

### Wichtig: QLog nach dem Schreiben neu starten

QLog liest seine Datenbank beim Programmstart vollständig ein und cached sie im Speicher. **Änderungen die ADIF Hub schreibt, werden erst nach einem QLog-Neustart in der QLog-Tabelle sichtbar.** Die Daten sind sofort korrekt in der Datenbank gespeichert — `sqlite3 qlog.db "SELECT name, qth FROM contacts WHERE callsign='XY1ZZ'"` zeigt dies — aber QLog aktualisiert seine Tabellenansicht erst beim nächsten Start.

### Alle QSOs auf einmal übertragen (z. B. nach Portabeleinsatz)

1. ADIF Hub starten — alle Quellen sammeln und zusammenführen die QSOs
2. **Strg+A** um alle QSOs in der Tabelle auszuwählen
3. Rechtsklick → **In QLog schreiben** (mit Backup empfohlen)
4. QLog neu starten

### Konfiguration des QLog-Datenbankpfads

Der Standardpfad ist `~/.local/share/hamradio/QLog/qlog.db`. Falls QLog eine andere Datenbankdatei verwendet (z. B. bei Flatpak-Installation), den Pfad unter **Datei → Konfigurieren → QLog** anpassen.

---

## QSL-Status

Jedes QSO zeigt den QSL-Status farblich an:

| Farbe | Bedeutung |
|-------|-----------|
| 🟢 Grün | Bestätigt (Y) |
| 🟡 Amber | Angefragt (R) |
| ⚫ Grau | Nicht gesendet/empfangen (N) |
| 🔴 Rot | Ungültig (I) |

Felder: `QSL`, `LoTW`, `eQSL` — jeweils Sent und Received.

---

## Installation

### Aus Quellcode

```bash
git clone https://github.com/tilde1970/adif-hub.git
cd adif-hub
./run.sh          # erstellt .venv, installiert Abhängigkeiten, startet GUI
```

Oder manuell:

```bash
python3 -m venv .venv
source .venv/bin/activate        # Linux
# .venv\Scripts\activate         # Windows
pip install -e ".[cqrlog]"
python main.py
```

### Fertige Pakete (GitHub Releases)

| Plattform | Datei |
|-----------|-------|
| Linux x86_64 | `ADIF-Hub-x86_64.AppImage` |
| Windows | `ADIF-Hub-Windows.zip` (entpacken, `ADIF-Hub.exe` starten) |

---

## Anforderungen

- Python 3.11+
- PyQt6
- PyYAML
- `pymysql` *(optional, nur für CQRLOG)*
- `tqsl` Binary *(optional, nur für LoTW-Upload)*
  - Linux: im PATH (`sudo apt install tqsl` o. ä.)
  - Windows: wird automatisch unter `Program Files (x86)\ARRL\tQSL\` gesucht

---

## Konfiguration

Beim ersten Start über **Datei → Konfigurieren…** einrichten, oder manuell:

```bash
mkdir -p ~/.config/adif_hub
cp config/config.yaml ~/.config/adif_hub/config.yaml
```

Die Konfigurationsdatei liegt unter `~/.config/adif_hub/config.yaml` (Linux) bzw. `C:\Users\<Name>\.config\adif_hub\config.yaml` (Windows).

> **Sicherheit:** Passwörter werden im Klartext gespeichert — Dateiberechtigungen eng halten.

### Aktivierung von Diensten

**Alle Quellen und Ausgaben starten inaktiv** — unabhängig von `enabled: true` in der Konfiguration. Die Aktivierung erfolgt über die Schaltflächen im GUI. Der Zustand wird automatisch gespeichert und bei jedem Neustart wiederhergestellt.

### Peer-to-Peer Sync

Zwei ADIF-Hub-Instanzen im LAN können nach einem Portabel-Einsatz synchronisiert werden:

1. **Einstellungen → Peer Sync** — Sync-Server auf einem Rechner aktivieren
2. Beim anderen Rechner die IP des ersten als Peer-Host eintragen
3. Schlüsseldatei `~/.config/adif_hub/sync_key.txt` auf beide Rechner kopieren
4. **Sync → Jetzt synchronisieren** (`Ctrl+Shift+S`) auslösen

Der Schlüssel wird automatisch beim ersten Start generiert. Ohne übereinstimmenden Schlüssel werden Verbindungen abgelehnt (HTTP 403).

---

## Projektstruktur

```
adif_hub/
├── core/
│   ├── qso.py              # Typisierter QSO-Datentyp (ADIF 3.x Felder)
│   ├── adif_parser.py      # Streaming ADIF Parser + Writer
│   ├── store.py            # SQLite-Datenbankschicht (Deduplizierung, Merge)
│   ├── hub.py              # Thread-sicherer Event-Bus
│   └── qlog_writer.py      # QLog-Datenbank-Exporter
├── sources/
│   ├── base.py             # Abstrakte BaseSource (start/stop/status)
│   ├── wsjtx.py            # WSJT-X UDP Listener
│   ├── fldigi.py           # FLdigi Datei-Tail
│   ├── cqrlog.py           # CQRLOG MySQL Poller
│   ├── qlog.py             # QLog SQLite Poller
│   ├── adif_file.py        # ADIF-Datei Import/Watch
│   ├── lotw_eqsl.py        # LoTW + eQSL API Poller
│   ├── qrz_logbook.py      # QRZ.com Logbuch Poller
│   └── log4om.py           # Log4OM 2 SQLite Poller
├── outputs/
│   ├── adif_writer.py      # ADIF-Datei Ausgabe
│   ├── udp_feed.py         # Echtzeit UDP Broadcast
│   ├── uaac.py             # UAAC ADIF Export
│   ├── lotw_upload.py      # LoTW Upload via tqsl
│   ├── wavelog.py          # Wavelog REST API Upload
│   ├── qrz_upload.py       # QRZ.com Logbuch Upload
│   ├── clublog_upload.py   # Club Log Echtzeit-Upload
│   ├── hamqth_upload.py    # HamQTH Echtzeit-Upload
│   └── hamlogeu_upload.py  # HamLog.eu Upload
├── sync/
│   └── peer.py             # Peer-to-Peer LAN Sync (HTTP + HMAC)
├── gui/
│   ├── main_window.py      # Hauptfenster, Tray-Icon, Menü
│   ├── status_widget.py    # Ampel-Statusanzeigen
│   └── config_dialog.py    # Konfigurationsdialog (14 Tabs)
├── resources/
│   └── icon.py             # Programmatisch erzeugtes App-Icon
└── builder.py              # Baut Sources/Outputs aus Konfiguration
```

---

## Tests ausführen

```bash
.venv/bin/pytest tests/ -v
```

---

## Lizenz

MIT
