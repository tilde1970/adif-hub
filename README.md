# ADIF Hub

Zentraler ADIF-Aggregator für Amateur-Funk-Logging unter Linux und Windows, geschrieben in Python mit einer PyQt6-GUI.

![ADIF Hub Screenshot](docs/screenshot.png)

Sammelt QSOs aus mehreren Quellen gleichzeitig (Radio-Software, Logbuch-Programme, Online-Dienste), normalisiert sie in ein gemeinsames Datenmodell, führt Duplikate zusammen und leitet sie an mehrere Ausgaben weiter. Alle QSOs werden in einer lokalen SQLite-Datenbank gespeichert.

Eine vollständige Bedienungsanleitung steht in **[HILFE.md](HILFE.md)**.

---

## Quellen (Sources)

| Quelle | Transport | Tier | Hinweise |
|--------|-----------|------|---------|
| **WSJT-X** | UDP | 1 | Dekodiert `QSO Logged`-Pakete (Schema v2) in Echtzeit |
| **WSJT-X ADIF** | Datei-Watch | 1 | Liest `wsjtx_log.adi` kontinuierlich mit |
| **MSHV** | UDP | 1 | Identisches Protokoll wie WSJT-X (VHF/Schwachlicht) |
| **MSHV ADIF** | Datei-Watch | 1 | Liest `~/MSHV/log/mshvlog.adi` kontinuierlich mit |
| **FLdigi** | Datei-Watch | 1 | Verfolgt `~/.fldigi/logs/fldigi.adif` |
| **QLog** | SQLite-Poll | 2 | Liest QLog-DB read-only; erkennt Feldänderungen |
| **Log4OM 2** | SQLite-Poll | 2 | Automatische Tabellen- und Spaltenerkennung |
| **CQRLOG** | MySQL-Poll | 2 | Liest `cqrlog_main` via `pymysql` |
| **ADIF-Dateien** | Import/Watch | 1 | Einmaliger Bulk-Import oder kontinuierliches Mitlesen |
| **LoTW** | HTTPS API | 3 | Ruft bestätigte QSLs periodisch ab (gedrosselt) |
| **eQSL** | HTTPS API | 3 | Ruft eingehende QSLs periodisch ab (gedrosselt) |
| **QRZ.com Logbook** | HTTPS API | 3 | Ruft das QRZ.com-Logbuch und die Bestätigungen periodisch ab (gedrosselt) |
| **Wavelog** | HTTPS API | 3 | Ruft QSOs und Upload-Status periodisch ab (gedrosselt) |

Tier 1 = höchste Daten-Autorität (Radio-Software), Tier 3 = niedrigste (Online-Dienste).
Online-Quellen (Tier 3) werden nach dem ersten Abruf gedrosselt: nach einem erfolgreichen Abruf wartet die Quelle mindestens `poll_hours` Stunden — auch nach einem Neustart.

## Ausgaben (Outputs)

| Ausgabe | Beschreibung |
|---------|--------------|
| **ADIF-Datei** | Hängt jedes neue QSO an eine `.adi`-Datei an (oder: manueller Export-Modus) |
| **UDP-Feed** | Sendet jedes QSO als ADIF-Record via UDP (z. B. für GridTracker) |
| **UAAC-Export** | UAAC-kompatible ADIF-Datei (optional: Mindestanzahl Quellen) |
| **LoTW Upload** | Batch-Upload via `tqsl` (Linux & Windows) |
| **Wavelog** | Echtzeit-Upload via REST-API |
| **QRZ.com Upload** | Echtzeit-Upload ins QRZ.com-Logbuch |
| **HRDLog Upload** | Echtzeit-Upload ins HRDLog.net-Logbuch |
| **HamQTH Upload** | Echtzeit-Upload via HamQTH |

---

## GUI-Funktionen

### QSO-Tabelle
- Alle ADIF-Felder als wählbare Spalten (Werkzeuge → Spalten…)
- Drag & Drop Spaltenreihenfolge, persistente Spaltenbreiten
- **Farbige Source-Badges** in der Source-Spalte: `WX` `WA` `QL` `LT` `EQ` … mit Tier-Farbcodierung und Hover-Tooltip
- **QSL-Status-Farben**: Grün=Y, Amber=R, Grau=N, Rot=I für alle QSL-Statusfelder
- Volltextsuche / Filter
- Sortierung nach beliebiger Spalte

### Rechtsklick-Menü
- **Felder löschen** — einzelne Felder eines QSOs leeren
- **Zeilen zusammenführen** (bei genau 2 ausgewählten QSOs) — Keeper wählen, Felder einzeln entscheiden
- **In QLog schreiben** — direkt in QLog-SQLite exportieren (optional mit DB-Backup)
- **Rufzeichen nachschlagen** — fehlende Felder aus QRZ.com XML-API oder HamQTH befüllen
- **QSO löschen** — lokal, auf Wunsch auch bei QRZ.com, Wavelog, HamQTH und HRDLog

### Quellen-Panel
- Online-Dienste: eine Zeile je Dienst mit getrennten Schaltern für ↓ Abrufen und ↑ Hochladen
- Farbige Status-Punkte (grün=aktiv, amber=verbindet, grau=inaktiv, blau=gedrosselt, rot=Fehler)
- Klick auf Schaltfläche: Quelle ein-/ausschalten (Zustand wird gespeichert)
- Relativer Zeitstempel des letzten Empfangs, bei gedrosselten Online-Quellen stattdessen Countdown bis zum nächsten Abruf (⏳Nm)
- ▶-Schaltfläche bei Datei-Ausgaben: sofort schreiben

### Log-Viewer
- **Hilfe → Log anzeigen…** (`Strg+L`)
- Zeigt alle Meldungen seit Programmstart + neue Meldungen live
- Farbcodierung nach Level: DEBUG=grau, INFO=weiß, WARNING=gelb, ERROR=rot

### Manueller Export
- ADIF und UAAC können auf `manual: true` gesetzt werden
- `Strg+E` — alle manuellen Outputs sofort schreiben (vollständiger Store-Snapshot)

---

## QSOs nach QLog übertragen

1. QSOs in der Tabelle markieren (`Strg+A` für alle)
2. Rechtsklick → **In QLog schreiben** (Backup empfohlen)
3. QLog neu starten (QLog cached seine DB im Speicher)

| Fall | Ergebnis |
|------|----------|
| QSO noch nicht in QLog | Neu eingefügt |
| QSO vorhanden, Felder fehlen | Fehlende Felder ergänzt |
| QSO vorhanden, alle Felder gesetzt | Übersprungen |

Standardpfad: `~/.local/share/hamradio/QLog/qlog.db` — unter *Konfigurieren → QLog* anpassbar.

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
- PyQt6 ≥ 6.4
- PyYAML ≥ 6.0
- `pymysql` *(optional, nur für CQRLOG)*
- `tqsl` Binary *(optional, nur für LoTW-Upload)*

---

## Konfiguration

Beim ersten Start über **Datei → Konfigurieren…** einrichten, oder manuell:

```bash
mkdir -p ~/.config/adif_hub
cp config/config.yaml ~/.config/adif_hub/config.yaml
```

Die Konfigurationsdatei liegt unter `~/.config/adif_hub/config.yaml`.

> **Sicherheit:** Passwörter und API-Keys werden im OS-Schlüsselbund (GNOME Keyring, KWallet, macOS Keychain, Windows Credential Manager) gespeichert — `config.yaml` enthält nur die unkritischen Einstellungen. Bestehende Klartext-Secrets aus der YAML werden beim ersten Start automatisch in den Schlüsselbund migriert und aus der Datei entfernt. Ist kein Schlüsselbund verfügbar (z. B. headless ohne DBus), fällt ADIF Hub transparent auf die alte YAML-Speicherung zurück — dann weiterhin `chmod 600 ~/.config/adif_hub/config.yaml` empfohlen.

**Alle Quellen und Ausgaben starten inaktiv** — die Aktivierung erfolgt über die Schaltflächen im GUI. Der Zustand wird über Neustarts hinweg gespeichert.

### Kommandozeilenoptionen

```
python main.py [--config PFAD] [--no-gui] [--log-level DEBUG|INFO|WARNING|ERROR]
```

### Peer-to-Peer Sync

Zwei ADIF-Hub-Instanzen im LAN synchronisieren:

1. *Konfigurieren → Peer Sync* — Sync-Server aktivieren (Port 7373)
2. Anderen Rechner als Peer-Host eintragen
3. `~/.config/adif_hub/sync_key.txt` auf beide Rechner kopieren
4. **Sync → Jetzt synchronisieren** (`Strg+Shift+S`)

---

## Projektstruktur

```
adif_hub/
├── core/
│   ├── qso.py              # Typisierter QSO-Datentyp (ADIF 3.x Felder)
│   ├── adif_parser.py      # Streaming ADIF Parser + Writer
│   ├── store.py            # SQLite-Schicht (Deduplizierung, Merge, Migration)
│   ├── hub.py              # Thread-sicherer Event-Bus
│   └── qlog_writer.py      # QLog-Datenbank-Exporter
├── sources/
│   ├── base.py             # Abstrakte BaseSource (start/stop/status/throttle)
│   ├── wsjtx.py            # WSJT-X UDP Listener
│   ├── mshv.py             # MSHV UDP Listener
│   ├── fldigi.py           # FLdigi Datei-Tail
│   ├── cqrlog.py           # CQRLOG MySQL Poller
│   ├── qlog.py             # QLog SQLite Poller
│   ├── adif_file.py        # ADIF-Datei Import/Watch
│   ├── lotw_eqsl.py        # LoTW + eQSL API Poller (mit Throttling)
│   ├── qrz_logbook.py      # QRZ.com Logbuch Poller (mit Throttling)
│   └── log4om.py           # Log4OM 2 SQLite Poller
├── outputs/
│   ├── adif_writer.py      # ADIF-Datei Ausgabe (auto/manuell)
│   ├── udp_feed.py         # Echtzeit UDP Broadcast
│   ├── uaac.py             # UAAC ADIF Export (auto/manuell, Debounce)
│   ├── lotw_upload.py      # LoTW Upload via tqsl
│   ├── wavelog.py          # Wavelog REST API Upload
│   ├── qrz_upload.py       # QRZ.com Logbuch Upload
│   └── hamqth_upload.py    # HamQTH Echtzeit-Upload
├── sync/
│   └── peer.py             # Peer-to-Peer LAN Sync (HTTP + HMAC)
├── utils/
│   └── callsign_lookup.py  # QRZ.com + HamQTH XML-API Lookup
├── gui/
│   ├── main_window.py      # Hauptfenster, Tray-Icon, Menü, Log-Viewer
│   ├── status_widget.py    # Status-Punkte + Quellen-Panel
│   └── config_dialog.py    # Konfigurationsdialog
├── resources/
│   └── icon.py             # Programmatisch erzeugtes App-Icon
└── builder.py              # Baut Sources/Outputs aus Konfiguration
```

---

## Tests

```bash
.venv/bin/pytest tests/ -v
```

---

## Lizenz

MIT
