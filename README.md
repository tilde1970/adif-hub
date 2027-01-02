# ADIF Hub

**Ein Hilfsprogramm, das deine Logbücher und Datenquellen harmonisiert.** Für Funkamateure unter Linux und Windows.

![ADIF Hub mit Testdaten](docs/screenshot.png)

*Die gezeigten QSOs sind erfunden.*

## Wozu das Ganze?

Wer digital und klassisch funkt, hat dasselbe QSO schnell an fünf Stellen: in WSJT-X, im Logbuchprogramm, bei LoTW, bei QRZ.com, bei Wavelog. Überall ist es ein bisschen anders. Hier fehlt der Name, dort die Bestätigung, anderswo wurde es nie hochgeladen.

ADIF Hub ist **kein Logbuch** und will keines ersetzen. Geloggt wird weiter in WSJT-X, QLog, Log4OM und Co. Der Hub sitzt dazwischen: Er liest alle Quellen, gleicht ihre Angaben ab, führt sie zu **einem** Datensatz je QSO zusammen und bringt das Ergebnis dorthin, wo es noch fehlt.

Damit beantwortet er vor allem drei Fragen:

- **Ist alles überall angekommen?** Upload-Status je Dienst, fehlgeschlagene Uploads werden wiederholt.
- **Wer hat bestätigt?** LoTW, eQSL und QRZ.com nebeneinander in einer Tabelle.
- **Woher stammt dieser Eintrag?** Farbige Kennzeichen zeigen jede Quelle.

## Grundsätze

- **Die Daten bleiben bei dir.** Alles liegt in einer lokalen SQLite-Datenbank. Online-Dienste werden nur angesprochen, wenn du sie einrichtest (dazu die abschaltbare Update-Prüfung).
- **Nichts läuft ungefragt.** Alle Quellen und Ausgaben sind anfangs aus; du schaltest sie einzeln ein.
- **Zusammenführen statt überschreiben.** Die Radio-Software gilt für Mode, Frequenz und Rapport, das Logbuch ergänzt Name und QTH, die Online-Dienste liefern Bestätigungen.
- **Gelöscht wird nur auf deinen Befehl.** Auf Wunsch auch beim Online-Dienst, mit Sicherungskopie vorher.

## Bitte vorher lesen

> **ADIF Hub ist ein Hobbyprojekt.** Die Nutzung erfolgt **ohne jede Gewähr** und auf eigenes Risiko. Probiere das Programm nur mit Daten aus, die du **vorher gesichert** hast: dein Logbuch (Datenbank oder ADIF-Export) und, wenn du Uploads oder das Löschen nutzt, auch die Logs bei den Online-Diensten. Was einmal online hochgeladen oder gelöscht ist, lässt sich nicht immer zurücknehmen.

## Schnellstart

1. Paket von den [Releases](https://github.com/tilde1970/adif-hub/releases/latest) laden und starten (siehe [Installation](#installation)).
2. **Datei → Konfigurieren…**: Quellen und Zugangsdaten eintragen.
3. In der Seitenleiste einschalten: lokale Quellen per Klick auf den Namen, Online-Dienste mit **↓** (abrufen) und **↑** (hochladen).

Alles Weitere steht in der **[Bedienungsanleitung (HILFE.md)](HILFE.md)**.

---

## Quellen

| Quelle | Transport | Tier | Hinweise |
|--------|-----------|------|---------|
| **WSJT-X** | UDP | 1 | Dekodiert `QSO Logged`-Pakete (Schema v2) in Echtzeit |
| **WSJT-X ADIF** | Datei-Watch | 1 | Liest `wsjtx_log.adi` kontinuierlich mit |
| **MSHV** | UDP | 1 | Identisches Protokoll wie WSJT-X (VHF/Schwachlicht) |
| **MSHV ADIF** | Datei-Watch | 1 | Liest `~/MSHV/log/mshvlog.adi` kontinuierlich mit |
| **FLdigi** | Datei-Watch | 1 | Verfolgt `~/.fldigi/logs/logbook.adif` |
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

## Ausgaben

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
| **eQSL Upload** | Echtzeit-Upload zu eQSL.cc (standardmäßig aus) |

---

## Funktionen

- **Tabelle** mit frei wählbaren ADIF-Spalten (**Ansicht → Spalten auswählen…**), Suche über alle Felder mit Filter-Fenster, „Nur ohne Bestätigung“, Sortierung und farbigem QSL-Status
- **Zusammenführen** von Dubletten, automatisch und von Hand
- **Name und QTH beim Loggen ergänzen** (QRZ.com, abschaltbar, voreingestellt aus)
- **Rufzeichen nachschlagen** bei QRZ.com, HamQTH oder QRZ.ru, um fehlende Angaben zu ergänzen
- **Löschen** im Hub, auf Wunsch auch bei QRZ.com, Wavelog, HamQTH und HRDLog; gelöschte QSOs lassen sich im Hub wiederherstellen
- **Helles und dunkles Design**, umschaltbar oder wie vom System vorgegeben
- **Manueller Export** für ADIF und UAAC (`manual: true`, Schreiben mit `Strg+E`)
- **Log-Ansicht** (`Strg+L`), Tray-Symbol und Betrieb ohne Oberfläche (`--no-gui`)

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

### Fertige Pakete (GitHub Releases)

| Plattform | Datei |
|-----------|-------|
| Linux x86_64 | `ADIF-Hub-x86_64.AppImage` |
| Windows | `ADIF-Hub.exe` |

Unter Linux die Datei vor dem ersten Start ausführbar machen: `chmod +x ADIF-Hub-x86_64.AppImage`.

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

---

## Anforderungen

Für den Start aus dem Quellcode (die fertigen Pakete bringen Python und Qt mit):

- Python 3.11+
- PyQt6 ≥ 6.4
- PyYAML ≥ 6.0
- keyring ≥ 24.0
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
├── core/       # QSO-Datentyp, ADIF-Parser, Datenbank mit Merge-Logik, Hub
├── sources/    # je Quelle ein Modul
├── outputs/    # je Ausgabe ein Modul
├── gui/        # PyQt6-Oberfläche
├── sync/       # Peer-to-Peer-Sync im LAN
├── utils/      # Rufzeichen-Abfrage
└── builder.py  # baut Quellen und Ausgaben aus der Konfiguration
```

Datenfluss: **Quelle → Hub → Datenbank → Ausgaben**.

---

## Tests

```bash
.venv/bin/pytest tests/ -v
```

---

## Lizenz

MIT
