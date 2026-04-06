# ADIF Hub

Zentraler ADIF-Aggregator für Amateur-Funk-Logging unter Linux, geschrieben in Python mit einer PyQt6-GUI.

Sammelt QSOs aus mehreren Quellen in Echtzeit, normalisiert sie in ein gemeinsames Datenmodell und leitet sie gleichzeitig an mehrere Ausgaben weiter. Alle QSOs werden in einer lokalen SQLite-Datenbank gespeichert und können jederzeit als vollständige ADIF-Datei exportiert werden.

---

## Quellen (Sources)

| Quelle | Transport | Hinweise |
|--------|-----------|----------|
| **WSJT-X** | UDP | Dekodiert `QSO Logged`-Pakete (Schema v2) |
| **WSJT-X ADIF** | Datei-Watch | Liest `wsjtx_log.adi` laufend mit |
| **FLdigi** | Datei-Watch | Verfolgt `~/.fldigi/logs/fldigi.adif` auf neue Einträge |
| **CQRLOG** | MySQL-Poll | Liest `cqrlog_main` via `pymysql` |
| **QLog** | SQLite-Poll | Liest QLog-Datenbank (read-only); erkennt Feldänderungen (Name, QTH, QSL-Status u. a.) und synchronisiert sie automatisch zurück |
| **ADIF-Dateien** | Import/Watch | Einmaliger Bulk-Import oder kontinuierliches Mitlesen |
| **LoTW** | HTTPS API | Ruft bestätigte QSLs periodisch ab |
| **eQSL** | HTTPS API | Ruft eingehende QSLs periodisch ab |
| **QRZ.com Logbook** | HTTPS API | Ruft das QRZ.com-Logbuch periodisch ab (Paginierung via `AFTERLOGID`) |
| **Log4OM 2** | SQLite-Poll | Liest die Log4OM-SQLite-Datenbank mit automatischer Tabellen- und Spaltenerkennung |

## Ausgaben (Outputs)

| Ausgabe | Beschreibung |
|---------|--------------|
| **ADIF-Datei** | Hängt jedes neue QSO an eine `.adi`-Datei an |
| **UDP-Feed** | Sendet jedes QSO als ADIF-Record via UDP (z. B. für GridTracker) |
| **UAAC-Export** | Pflegt eine UAAC-kompatible ADIF-Datei |
| **LoTW Upload** | Batch-Upload via `tqsl` |
| **Wavelog** | Echtzeit-Upload an eine Wavelog-Instanz via REST-API |
| **QRZ.com Upload** | Echtzeit-Upload ins QRZ.com-Logbuch via `ACTION=INSERT` |
| **Club Log Upload** | Echtzeit-Upload via `clublog.org/realtime.php` |
| **HamQTH Upload** | Echtzeit-Upload via `hamqth.com/qso_realtime.php` |

---

## Anforderungen

- Python 3.11+
- PyQt6
- PyYAML
- `pymysql` *(optional, nur für CQRLOG)*
- `tqsl` Binary *(optional, nur für LoTW-Upload)*

---

## Schnellstart

```bash
git clone https://github.com/tilde1970/adif-hub.git
cd adif-hub
./run.sh          # erstellt .venv, installiert Abhängigkeiten, startet GUI
```

Oder manuell:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[cqrlog]"
python main.py
```

Headless-Modus (ohne GUI):

```bash
python main.py --no-gui
```

---

## Konfiguration

Beim ersten Start alle Dienste manuell konfigurieren und in der Konfigurationsdatei eintragen:

```bash
mkdir -p ~/.config/adif_hub
cp config/config.yaml ~/.config/adif_hub/config.yaml
```

Alternativ über **Datei → Konfigurieren…** im GUI.

Die Konfigurationsdatei liegt unter `~/.config/adif_hub/config.yaml`.  
Passwörter werden dort im Klartext gespeichert — Dateiberechtigungen eng halten (`chmod 600`).

### Aktivierung von Diensten

**Alle Quellen und Ausgaben starten beim ersten Start inaktiv** — unabhängig davon, ob sie in der Konfigurationsdatei auf `enabled: true` gesetzt sind.

Die Aktivierung erfolgt ausschließlich über die Schaltflächen im GUI. Der jeweilige Zustand (aktiv/inaktiv) wird danach automatisch in der Konfiguration gespeichert und bei jedem Neustart wiederhergestellt.

> Beispiel: QLog ist in der config.yaml mit `enabled: true` konfiguriert.  
> Beim ersten Start ist der Button trotzdem ausgeschalten. Erst nach manueller Aktivierung im GUI  
> bleibt er bei jedem weiteren Neustart automatisch aktiv.

Der persistente Zustand wird im Abschnitt `ui.enabled_sources` / `ui.enabled_outputs` der Konfigurationsdatei gespeichert.

### QSL-Status & Feldsynchronisation

Wenn in **QLog** ein Feld nachträglich geändert wird (z. B. Name, QTH, QSL-Status, LoTW-Bestätigung), erkennt ADIF Hub dies automatisch über Hash-basiertes Change-Detection und überschreibt das entsprechende Feld in der Hub-Datenbank. Identitätsfelder (Call, Band, Mode, Datum/Zeit) werden dabei nie überschrieben.

### ADIF-Export

Über **Werkzeuge → ADIF exportieren…** kann jederzeit eine vollständige ADIF-Datei aus dem gesamten Hub-Bestand erzeugt werden.

### Duplikat-Bereinigung

**Werkzeuge → Duplikate bereinigen…** führt eine Zusammenführung aller doppelten QSOs durch (gleicher Call + Band + Mode + Datum/Zeit innerhalb des konfigurierten Zeitfensters).

---

## Projektstruktur

```
adif_hub/
├── core/
│   ├── qso.py              # Typisierter QSO-Datentyp (ADIF 3.x Felder)
│   ├── adif_parser.py      # Streaming ADIF Parser + Writer
│   ├── store.py            # SQLite-Datenbankschicht (Deduplizierung, Merge)
│   └── hub.py              # Thread-sicherer Event-Bus
├── sources/
│   ├── base.py             # Abstrakte BaseSource (start/stop/status)
│   ├── wsjtx.py            # WSJT-X UDP Listener
│   ├── fldigi.py           # FLdigi Datei-Tail
│   ├── cqrlog.py           # CQRLOG MySQL Poller
│   ├── qlog.py             # QLog SQLite Poller (Hash-basierte Änderungserkennung)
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
│   └── hamqth_upload.py    # HamQTH Echtzeit-Upload
├── gui/
│   ├── main_window.py      # Hauptfenster, Tray-Icon, Menü
│   ├── status_widget.py    # Ampel-Statusanzeigen
│   └── config_dialog.py    # Konfigurationsdialog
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
