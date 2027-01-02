# ADIF Hub — Bedienungsanleitung

## Inhaltsverzeichnis

1. [Was ist ADIF Hub?](#was-ist-adif-hub)
2. [Schnellstart](#schnellstart)
3. [Hauptfenster](#hauptfenster)
4. [Quellen-Panel](#quellen-panel)
5. [QSO-Tabelle](#qso-tabelle)
6. [Ausgaben-Panel](#ausgaben-panel)
7. [Rechtsklick-Menü](#rechtsklick-menü)
8. [Tastenkürzel](#tastenkürzel)
9. [Konfigurationsdialog](#konfigurationsdialog)
10. [Log-Viewer](#log-viewer)
11. [Dateipfade](#dateipfade)
12. [Fehlerbehebung](#fehlerbehebung)

---

## Was ist ADIF Hub?

ADIF Hub ist ein zentraler ADIF-Aggregator für Amateurfunk unter Linux und Windows. Er sammelt QSOs gleichzeitig aus mehreren Logging-Programmen, Logbüchern und Online-Diensten, normalisiert sie in ein gemeinsames Datenmodell und leitet sie weiter an ADIF-Dateien, UDP-Feeds, Online-Logbücher und andere Ausgaben.

**Kernprinzipien:**
- Eingehende Daten **löschen keine QSOs**: Sie werden mit bestehenden zusammengeführt (Merge-Logik). Gelöscht wird nur auf deinen Befehl.
- Felder mit höherer Quellenpriorität (Tier 1: Radio-Software) überschreiben Felder niedrigerer Priorität (Tier 3: Online-Dienste)
- Bestehende Felder werden **nur dann überschrieben**, wenn die neue Quelle höhere Autorität hat
- Alle QSOs werden lokal in einer SQLite-Datenbank gespeichert

---

## Schnellstart

1. **Programm starten** — `./run.sh` (Linux) oder `ADIF-Hub.exe` (Windows)
2. **WSJT-X konfigurieren** — in WSJT-X unter *Datei → Einstellungen → Meldung*: UDP-Serveradresse `127.0.0.1`, Port `2237`
3. **Quellen aktivieren** — im linken Panel auf den Namen einer lokalen Quelle oder bei einem Online-Dienst auf ↓ klicken (grüner Punkt = aktiv)
4. **Erstes QSO erscheint** — sobald WSJT-X ein QSO loggt, taucht es in der Tabelle auf

Für weitere Dienste (LoTW, eQSL, Logbuch-Programme): *Datei → Konfigurieren…* öffnen.

---

## Hauptfenster

Das Hauptfenster ist in drei Bereiche aufgeteilt:

```
┌─────────────────────────────────────────────────────────┐
│  Menüleiste  (Datei | Ansicht | Quellen | … | Hilfe)    │
├──────────────┬──────────────────────────────────────────┤
│ Lokale       │                                          │
│ Quellen      │         QSO-Tabelle                      │
│ Lokale       │                                          │
│ Ausgaben     │                                          │
│ Online-      │                                          │
│ Dienste ↓ ↑  │                                          │
├──────────────┴──────────────────────────────────────────┤
│  Statusleiste                                           │
└─────────────────────────────────────────────────────────┘
```

Das Splitter-Trennstück zwischen Panel und Tabelle ist mit der Maus verschiebbar.

### Menüleiste

| Menü | Eintrag | Funktion |
|------|---------|---------|
| Datei | Konfigurieren… | Konfigurationsdialog öffnen |
| Datei | Beenden | Programm beenden |
| Ansicht | Spalten auswählen… | Tabellenspalten auswählen und anordnen |
| Ansicht | Suchen… | In das Suchfeld springen |
| Ansicht | Filter… | Auswahlfenster für Zeitraum, Band, Mode, Land, Quelle |
| Ansicht | Nur ohne Bestätigung | Nur noch nirgends bestätigte QSOs zeigen |
| Ansicht | Seitenleiste anzeigen | Quellen und Ausgaben ein-/ausblenden |
| Ansicht | Design → System / Hell / Dunkel | Farben wie das Betriebssystem oder fest hell bzw. dunkel |
| Quellen | Alle Quellen starten / stoppen | Alle Quellen ein- oder ausschalten |
| Werkzeuge | Gelöschte oder geänderte QSOs wiederherstellen… | Sicherung `geloescht_….adi` oder `geaendert_….adi` wieder einlesen |
| Werkzeuge | Lokale Ausgaben jetzt schreiben | ADIF/UAAC sofort schreiben (`Strg+E`) |
| Werkzeuge | Datenbank neu aufbauen… | Siehe unten |
| Werkzeuge | Fehlende Namen/QTH ergänzen… | Name und QTH des ganzen Bestands von QRZ.com (siehe *Rufzeichen-Lookup*) |
| Werkzeuge | Markierte QSOs als Cabrillo exportieren… | Contest-Log (siehe unten) |
| Werkzeuge | Wartende Uploads… | Siehe unten |
| Werkzeuge | QLog: falsch kodierte Einträge suchen… | Umlaute in QLog reparieren (siehe unten) |
| Werkzeuge | Wavelog … | Wartung des Wavelog-Bestands und der Upload-Merkliste |
| Werkzeuge | HRDLog.net — Ausstehende QSOs hochladen… | Fehlende QSOs zu HRDLog senden |
| Werkzeuge | Alle QSOs → QLog schreiben (mit Backup)… | Ganzen Bestand nach QLog übertragen |
| Sync | Jetzt synchronisieren | Peer-Sync auslösen (`Strg+Umschalt+S`) |
| Hilfe | Bedienungsanleitung… | Diese Hilfe (`F1`) |
| Hilfe | Log anzeigen… | Log-Viewer öffnen (`Strg+L`) |
| Hilfe | Nach Updates suchen… | Neue Version suchen |
| Hilfe | Über ADIF Hub | Versionsinformation |

Die Bereiche der Seitenleiste (*Lokale Quellen*, *Lokale Ausgaben*, *Online-Dienste*) lassen sich an der Überschrift nach oben oder unten ziehen. Die Reihenfolge bleibt gespeichert.

---

## Quellen-Panel

Das linke Panel hat drei Kästen: **Lokale Quellen**, **Lokale Ausgaben** und ganz unten **Online-Dienste**.

### Lokale Quellen

Die Zeit rechts zeigt das letzte live empfangene QSO; ohne Eintrag kam seit dem Start noch keines.

Sortiert nach Vorrang: zuerst Funksoftware und ADIF-Dateien (WSJT-X, MSHV, FLdigi), darunter die Logbuchprogramme (QLog, Log4OM, CQRLOG).

### Aufbau einer Zeile (lokal)

```
● ADIF → log.adi  [▶]  eben
▲   ▲              ▲    ▲
│   │              │    └── Zeitstempel (letzter Empfang)
│   │              └─────── Export-Schaltfläche (nur bei Datei-Ausgaben: sofort schreiben)
│   └────────────────────── Name der Quelle (Klick = Ein/Aus)
└────────────────────────── Farbiger Status-Punkt
```

### Online-Dienste

Eine Zeile je Dienst. **↓** ruft QSOs ab, **↑** lädt hoch; beides lässt sich getrennt schalten (ausgefüllt = ein).

```
QRZ.com   ● [↓] 5 Min. [↻]  ● [↑] eben
HamQTH         –            ● [↑] 2 Std.
```

| Dienst | ↓ Abrufen | ↑ Hochladen |
|--------|-----------|-------------|
| QRZ.com, Wavelog, LoTW | ja | ja |
| eQSL | ja | ja |
| HamQTH, HRDLog | – | ja |

- **–** bedeutet: gibt es nicht. Ein blasser Pfeil bedeutet: noch nicht unter *Datei → Konfigurieren…* eingerichtet.
- **↻** ruft sofort ab, ohne die Wartezeit abzuwarten.
- Maus über dem Pfeil zeigt Status oder Fehlermeldung.
- Ein Dienst erscheint, sobald mindestens eine Richtung eingerichtet ist.

### Status-Punkt Farben

| Farbe | Bedeutung |
|-------|-----------|
| 🟢 Grün | Aktiv — empfängt Daten |
| 🟡 Gelb/Amber | Verbindet — Datei wird geladen, API-Anmeldung läuft |
| ⚫ Grau (hell) | Inaktiv — gestartet, wartet auf Daten |
| 🔵 Blau | Gedrosselt — wartet auf `poll_hours` bis zum nächsten Online-Abruf (kein Fehler) |
| 🔴 Rot | Fehler — Details im Tooltip (Maus über Schaltfläche) |
| ⚫ Grau (dunkel) | Manuell deaktiviert |

Solange eine Quelle oder Ausgabe einen Fehler hat, steht unten rechts **⚠ n Fehler**. Ein Klick darauf listet die Fehler auf.

### Quelle ein- und ausschalten

Klick auf den Namen oder den Schiebeschalter schaltet die Quelle ein oder aus. Wer eine Quelle im Konfigurationsdialog neu aktiviert, hat sie damit auch eingeschaltet; Ausgaben werden immer von Hand eingeschaltet. Der Zustand wird beim Beenden gespeichert und beim nächsten Start wiederhergestellt.

### Zeitstempel

Neben jeder aktiven Quelle steht die Relativzeit seit dem letzten empfangenen QSO:
- `eben` = vor weniger als 1 Minute
- `5 Min.` = vor ca. 5 Minuten
- `2 Std.` = vor ca. 2 Stunden
- `1d` = vor ca. 1 Tag

Bei gedrosselten Online-Quellen (blauer Punkt) steht dort stattdessen ein Countdown bis zum nächsten Abruf, z. B. `⏳12m`.

### Abschnitte

Unter **Lokale Quellen** stehen Radio-Software und Logbuch-Programme (WSJT-X, QLog, FLdigi …), unter **Lokale Ausgaben** ADIF-Datei, UAAC und UDP.

Online-Quellen werden nach dem ersten Abruf **gedrosselt**: nach einem erfolgreichen Abruf wartet die Quelle mindestens `poll_hours` (Standard: 6 Stunden) bis zum nächsten Abruf — auch nach einem Programmneustart. Der Status zeigt während der Wartezeit „Nächster Abruf in N Min."

---

## QSO-Tabelle

### Spalten

Kürzel der schmalen Spalten (S = gesendet, R = empfangen): `CQ` CQ-Zone, `ITU` ITU-Zone, `QSS`/`QSR` QSL, `LoS`/`LoR` LoTW, `eQS`/`eQR` eQSL, `DCS`/`DCR` DCL, `CL` ClubLog, `HRD` HRDLog, `QRZS` bei QRZ.com im Log, `QRZR` von QRZ.com bestätigt, `QRZd` von QRZ.com heruntergeladen (standardmäßig ausgeblendet), `HQTH` HamQTH, `WL` Wavelog. Der volle Name erscheint beim Überfahren mit der Maus. Ebenso zeigen abgeschnittene Zellen in Name, QTH, Country und Comment ihren ganzen Inhalt.

Welche Spalten angezeigt werden, ist über **Ansicht → Spalten auswählen…** (`Strg+Umschalt+C`) einstellbar. Standardmäßig sichtbar sind: Datum, Zeit, Rufzeichen, Band, Mode, Frequenz, Rapporte, Grid, Name, Land, DXCC, CQ- und ITU-Zone, State, QTH, IOTA, SOTA, WWFF, POTA, Comment, Source. Die QSL- und Upload-Spalten (auch `QRZS`/`QRZR`) schaltest du hier ein; `QRZR` füllt sich erst durch den QRZ.com-Abruf (↓).

Spalten sind per Drag & Drop im Tabellenkopf umsortierbar. Breiten werden automatisch gespeichert; schmaler als ihre Überschrift lässt sich eine Spalte nicht ziehen.

### QSO-Karte

Ein **Doppelklick** auf eine Zeile zeigt das QSO kompakt auf einer Karte: Rufzeichen, Name und QTH, Band und Mode im Kopf, Zeit, Frequenz, Rapporte, Locator, Entfernung und Richtung mit Kompass (wenn beide Locator bekannt sind), Bestätigungen und wo das QSO liegt. Die Karte folgt dem hellen oder dunklen Design. Leere Angaben werden weggelassen. `Esc` schließt die Karte.

### Sortierung

Klick auf den Spaltenkopf sortiert auf- oder absteigend. Standard: nach Datum absteigend (neueste oben). Die Sortierung nach der Datumsspalte berücksichtigt automatisch die Uhrzeit als sekundäres Sortierkriterium.

### Suche / Filter

Das Suchfeld über der Tabelle filtert nach **allen Feldern**, auch nach ausgeblendeten. Groß-/Kleinschreibung spielt keine Rolle. Mehrere Begriffe müssen alle zutreffen.

| Eingabe | findet |
|---------|--------|
| `krefeld` | in allen Feldern |
| `band:40m` `mode:ft8` `call:dl` `grid:jo31` `land:japan` | nur im genannten Feld (auch `name`, `qth`, `freq`, `kommentar`, `dxcc`, `cq`, `itu`, `pota`, `sota`, `wwff`, `iota` oder ein ADIF-Feldname) |
| `-ft8` | alles ohne diesen Begriff |
| `"bad bentheim"` | genau diese Wortfolge |
| `datum:2026-12` | Jahr, Monat oder Tag |
| `datum:2026-01-01..2026-06-30` | Zeitraum, ein Ende darf offen bleiben |
| `quelle:qrz` `-quelle:lotw` | liegt dort bzw. nicht dort (Name oder Badge-Kürzel) |
| `land:=niger` `mode:=fm` | das Feld genau so (nicht „Nigeria“, nicht „VARA FM“) |

Die eigenen Stationsdaten (eigenes Rufzeichen, `my_…`-Felder) werden ohne Feldangabe nicht durchsucht, sonst träfe z. B. das eigene Präfix jedes QSO. Mit Feldangabe geht es: `my_gridsquare:jo41`.

Unter dem Suchfeld liegen Filter zum Anklicken: **Alle**, **Heute** (UTC), **Ohne Bestätigung** sowie die zwei häufigsten Bänder und Modes. Darüber stehen Kennzahlen zu allen angezeigten QSOs (abschaltbar unter *Ansicht → Kennzahlen anzeigen*).

**+ Filter…** (`Strg+Umschalt+F`) öffnet ein Auswahlfenster für Zeitraum (mit Kalender), Band, Mode, Land und Quelle. Es schreibt die passenden Begriffe ins Suchfeld. Daten gehen auch deutsch (`datum:31.12.2026`, `datum:12.2026`); bei Tippfehlern steht ein Hinweis neben der Trefferzahl.

**Anzeige leeren** leert nur die Tabelle, **Neu laden** holt alles zurück. **ADIF exportieren…** fragt bei aktivem Filter oder mehreren markierten Zeilen, was exportiert werden soll.

**Ansicht → Nur ohne Bestätigung** (`Strg+Umschalt+B`) zeigt nur QSOs, für die noch nirgends eine Bestätigung vorliegt: weder LoTW noch eQSL, QRZ.com, DCL oder Papier-QSL. Die Suche lässt sich damit kombinieren.

### Source-Badges (Quellen-Kennzeichen)

Die **Source**-Spalte zeigt für jedes QSO farbige Mini-Badges, die zeigen, wo das QSO liegt: in lokalen Programmen und bei Online-Diensten. Bei Online-Diensten zählt, ob das QSO dort hochgeladen ist (bzw. im eigenen Logbuch dort gefunden wurde); ob es bestätigt ist, zeigen nur die QSL-Spalten:

| Badge | Quelle | Bedeutung |
|-------|--------|-----------|
| `WX` 🟢 | WSJT-X | UDP-Echtzeit-Empfang |
| `WA` 🟢 | WSJT-X ADIF | ADIF-Datei-Watch |
| `MH` 🟢 | MSHV | UDP-Echtzeit-Empfang |
| `MA` 🟢 | MSHV ADIF | ADIF-Datei-Watch |
| `FL` 🟢 | FLdigi | Datei-Watch |
| `QL` 🔵 | QLog | SQLite-Datenbankpoll |
| `L4` 🔵 | Log4OM | SQLite-Datenbankpoll |
| `CQ` 🔵 | CQRLOG | MySQL-Datenbankpoll |
| `LT` 🟠 | LoTW | Bei ARRL Logbook of the World hochgeladen |
| `EQ` 🟡 | eQSL | Bei eQSL.cc hochgeladen |
| `QR` 🔴 | QRZ.com | QRZ.com Logbuch |
| `WL` | Wavelog | Wavelog-Logbuch |
| `HQ` 🟣 | HamQTH | QSO liegt bei HamQTH (hochgeladen oder dort gefunden; HamQTH kann nicht abgerufen werden) |
| `HR` 🟤 | HRDLog | Bei HRDLog.net hochgeladen |
| `CL` ⚫ | Club Log | Bei Club Log hochgeladen |

QSOs, die nur Online-Dienste kennen, werden nicht zu HRDLog hochgeladen. Fehlt online nur ein Rufzeichen-Zusatz (`/P`, `OE/` …), wird der Eintrag mit dem lokalen zusammengeführt; es gilt das Rufzeichen aus dem lokalen Log.

Grüne Badges = Tier-1 (Radio-Software), Blaue = Tier-2 (Logbuch-Programme), Warme Farben = Tier-3 (Online-Dienste).

Hovern über eine Source-Zelle zeigt den vollständigen Quelltext als Tooltip.

### QSL-Status-Zeichen

Die QSL-Statusspalten (QSL Sent/Rcvd, LoTW, eQSL, Wavelog, ClubLog …) zeigen Zeichen; der Tooltip nennt die Bedeutung:

| Zeichen | ADIF-Wert | Bedeutung |
|---------|-----------|-----------|
| ✓ grün | `Y` | Ja / bestätigt |
| ✓✓ grün | `V` | Verifiziert |
| ? orange | `R` | Angefragt |
| · grau | `N` | Nicht gesendet / nicht empfangen |
| ✕ rot | `I` | Ungültig |

### Zeilen auswählen

- Einzelklick: Zeile auswählen
- `Strg+Klick`: Mehrfachauswahl
- `Shift+Klick`: Bereich auswählen
- `Strg+A`: Alle auswählen

---

## Ausgaben-Panel

Lokale Ausgaben funktionieren wie Quellen: Schaltfläche klicken zum Ein-/Ausschalten. Uploads zu Online-Diensten schaltet der ↑-Pfeil bei den Online-Diensten.

### Manueller Exportmodus

ADIF- und UAAC-Ausgaben können auf manuellen Export umgeschaltet werden (`manual: true` in der Konfiguration). In diesem Modus wird die Datei **nicht automatisch bei jedem QSO** geschrieben. Stattdessen gibt es zwei Wege zum manuellen Schreiben:

1. **▶-Schaltfläche** neben der Ausgabe im Panel — schreibt nur diese Ausgabe
2. **Strg+E** — schreibt alle aktivierten manuellen Ausgaben gleichzeitig

`write_now()` erstellt immer einen **vollständigen Snapshot** aller QSOs aus der Datenbank, unabhängig vom Modus.

---

## Rechtsklick-Menü

Rechtsklick auf eine oder mehrere markierte Tabellenzeilen öffnet das Kontextmenü.

### Einzelnes QSO ausgewählt

| Eintrag | Funktion |
|---------|---------|
| Via UDP senden | QSO erneut an den UDP-Feed schicken (nur bei eingeschalteter UDP-Ausgabe) |
| Felder löschen… | Dialog zum Leeren einzelner Felder |
| In QLog schreiben | QSO direkt in QLog-Datenbank exportieren |
| Rufzeichen nachschlagen → QRZ.com | Fehlende Felder aus QRZ.com-XML-API befüllen |
| Rufzeichen nachschlagen → HamQTH | Fehlende Felder aus HamQTH-XML-API befüllen |
| Rufzeichen nachschlagen → QRZ.ru | Ohne Zugangsdaten nachschlagen |
| Löschen | QSO aus der Datenbank entfernen; vorher entsteht eine Sicherung (*Werkzeuge → Gelöschte oder geänderte QSOs wiederherstellen*) |
| Löschen (auch online)… | QSO lokal und bei den Online-Diensten löschen, auch bei mehreren markierten Zeilen (siehe unten) |

### Zwei QSOs ausgewählt

| Eintrag | Funktion |
|---------|---------|
| Zeilen zusammenführen… | Merge-Dialog: Keeper wählen + Felder einzeln auswählen |
| In QLog schreiben | Beide QSOs in QLog exportieren |
| Löschen (2 QSOs) | Beide QSOs nur im Hub löschen |
| Löschen (auch online)… (2 QSOs) | Beide auch bei den Diensten löschen |

### Mehrere QSOs ausgewählt

| Eintrag | Funktion |
|---------|---------|
| In QLog schreiben (N QSOs) | Markierte QSOs nach QLog; vorhandene werden ergänzt, abweichende Werte für Name, QTH und Grid nach Rückfrage überschrieben |
| Rufzeichen nachschlagen → … | Alle markierten Rufzeichen nachschlagen (gecacht pro Call) |
| Löschen (N QSOs) | Alle markierten QSOs nur im Hub löschen |
| Löschen (auch online)… (N QSOs) | Auch bei den Diensten löschen |

### Cabrillo-Log für Conteste

QSOs des Contests markieren (z. B. über die Suche eingrenzen, dann `Strg+A`), dann Rechtsklick → **Als Cabrillo exportieren…** oder im Menü *Werkzeuge*. Im Dialog:

- **Contest:** Für CQ WW, CQ WPX, WAG, IARU HF und WW Digi ist der Austausch vorbelegt; andere Namen lassen sich eintippen.
- **Gesendet:** fester Text (z. B. die Zone), `#` für die laufende Nummer (eine im Log stehende `STX` hat Vorrang), `{grid}` für den eigenen Locator. Leer: `STX_STRING`/`STX` aus dem Log.
- **Empfangen:** `SRX` aus dem Log, CQ-/ITU-Zone, Locator, State oder DOK.

Fehlt ein Wert, steht `?` in der Zeile, und der Hub nennt die betroffenen QSOs. Punkte (`CLAIMED-SCORE`) werden nicht berechnet. Vor dem Einreichen die Datei gegen die Ausschreibung prüfen.

### Löschen (auch online)

Der Hub sucht die markierten QSOs zuerst bei den Diensten, für die Zugangsdaten eingetragen sind (auch wenn Quelle oder Ausgabe gerade ausgeschaltet ist). Ein Dialog zeigt die Treffer; erst „Endgültig löschen“ entfernt sie.

| Dienst | Löschen | Hinweis |
|--------|---------|---------|
| QRZ.com | ja | Logbook-API-Key, QRZ-Abo nötig |
| Wavelog | ja | v2-Token mit `qso:read` und `qso:delete` |
| HamQTH | ja | Weichen Uhrzeit oder Mode ab, bitte dort von Hand löschen |
| HRDLog | ja | keine Suche möglich, der Löschauftrag wird direkt gesendet |
| LoTW | nein | LoTW bietet kein Löschen an |
| eQSL, Club Log | nein | bitte auf der Webseite löschen |

- Gelöscht wird nur, was in Rufzeichen, Band, Mode und Zeit (±2 Minuten) passt.
- Bleibt zur selben Zeit ein zweiter Eintrag mit demselben Rufzeichen stehen (Dublette mit falschem Mode), fasst der Hub HamQTH und HRDLog nicht an: Dort ließe sich nicht sicher unterscheiden.
- Schlägt Suche oder Löschen bei einem Dienst fehl, bleibt das QSO lokal erhalten, samt seinen wartenden Uploads.
- **behalten?** (ohne Haken): Der Online-Eintrag passt auch zu einem QSO, das du nicht löschst. Haken nur setzen, wenn er wirklich weg soll.
- Enter bricht den Dialog ab; gelöscht wird nur mit Klick auf „… endgültig löschen“.
- Versehentlich gelöscht: **Werkzeuge → Gelöschte oder geänderte QSOs wiederherstellen…** holt die QSOs in den Hub zurück. Bei den Online-Diensten bleiben sie gelöscht.
- Vorher wird eine ADIF-Kopie nach `~/.local/share/adif_hub/backups/geloescht_….adi` geschrieben (mit den lokalen Daten).
- Logbuchprogramme (QLog, Log4OM, CQRLOG) und bereits geschriebene ADIF-Dateien bleiben unverändert.

### Zeilen zusammenführen (Merge-Dialog)

Wenn genau zwei Zeilen ausgewählt sind, öffnet „Zeilen zusammenführen…" einen Dialog:

- **Keeper**: Das QSO das als Basis dient (Pflichtfelder Call, Band, Datum, Mode bleiben erhalten)
- **Felder**: Für jeden unterschiedlichen Feldwert können Radio-Buttons zwischen QSO A und QSO B wählen
- Nach Bestätigung wird das nicht-gewählte QSO gelöscht

Haben die beiden QSOs verschiedene Rufzeichen, warnt der Dialog.

### Rückgängig machen

Vor **Felder löschen** und **Zusammenführen** speichert der Hub den alten Stand nach `~/.local/share/adif_hub/backups/geaendert_….adi`. **Werkzeuge → Gelöschte oder geänderte QSOs wiederherstellen…** schreibt genau diesen Stand zurück; Bestätigungen, die erst danach dazugekommen sind, bleiben erhalten.

### Wann gelten zwei QSOs als dasselbe?

Gleiches Rufzeichen, Band und Mode innerhalb von zwei Minuten. Unterscheiden sich eigenes Rufzeichen, eigener Locator (erste 4 Zeichen), Satellit oder Ausbreitungsart, bleiben es zwei Kontakte. Ebenso bei zwei verschiedenen gesendeten Seriennummern (`STX`): Ein Contest-Dupe bleibt so im Log.

Weicht bei einem Eintrag, der nur aus Online-Diensten stammt, allein der eigene Locator ab, ist es derselbe Kontakt; der Locator aus dem Logbuch gilt. Die Dienste tragen dort den bei ihnen eingestellten Standort ein.

Ausnahme: Stammt ein Eintrag nur aus Online-Diensten und unterscheidet sich allein im Mode, wird er zusammengeführt, wenn auch beide Rapporte und die Frequenz (±1 kHz) passen. Der Mode aus dem Logbuch gilt. Vorhandene Dubletten räumt die Schaltfläche **Duplikate bereinigen** unter der Tabelle auf; vorher sichert sie die Datenbank.

Korrekturen in QLog (auch Rufzeichen, Mode, Rapport, Frequenz und Locator) übernimmt der Hub, auch wenn er währenddessen geschlossen war. Ein Status wie LoTW `Y` wird dabei nie auf `N` zurückgesetzt.

### Gelöschte QSOs

Gelöschte Kontakte übernimmt der Hub beim erneuten Einlesen der Logs nicht wieder. „Datenbank neu aufbauen“ vergisst diese Merkliste. Wird derselbe Kontakt in WSJT-X oder MSHV neu geloggt, ist er wieder da.

### Rufzeichen-Lookup

Für den QRZ.com-Lookup werden **Benutzername und Passwort** (nicht der Logbuch-API-Key!) benötigt — unter *Konfigurieren → QRZ.com Logbook → Benutzername/Passwort*.

Für HamQTH werden Benutzername und Passwort unter *Konfigurieren → HamQTH* eingetragen.

**Werkzeuge → Fehlende Namen/QTH ergänzen…** schlägt alle QSOs ohne Name oder QTH bei QRZ.com nach, jedes Rufzeichen einmal. Gefüllt werden nur leere Felder, und nur in der Datenbank des Hubs: Das Logbuch und schon erfolgte Uploads bleiben, wie sie sind. Bei „/P“ und Ähnlichem ohne eigene QRZ.com-Seite wird nur der Name übernommen. Der Lauf lässt sich abbrechen; Gefülltes bleibt.

**HamQTH-Abgleich:** Ist der HamQTH-Ausgang an, fragt der Hub nach dem Laden der Logs für jedes QSO ohne Status bei HamQTH nach, eines pro Sekunde (bei einem großen Log dauert das Stunden). Vorhandene QSOs bekommen die Quelle „HamQTH“ und „Y“, fehlende werden hochgeladen, außer sie stammen nur aus Online-Diensten (LoTW, eQSL, QRZ.com). QSOs mit einem anderen eigenen Rufzeichen bleiben außen vor. Die Ergebnisse bleiben bei „Datenbank neu aufbauen“ erhalten.

Der Lookup befüllt leere Felder sofort. Weicht ein Wert vom Log ab, zeigt ein Fenster beide nebeneinander; ersetzt wird nur, was du ankreuzt. Befüllte Felder: Name, QTH, Grid, Country, DXCC, CQ/ITU-Zone, State, Continent, IOTA, Lat/Lon, E-Mail, Web.

---

## Tastenkürzel

| Tastenkürzel | Funktion |
|-------------|---------|
| `Strg+E` | Alle manuellen Outputs jetzt schreiben |
| `Strg+L` | Log-Viewer öffnen |
| `Strg+Umschalt+C` | Spalten-Auswahldialog öffnen |
| `F9` | Seitenleiste ein-/ausblenden |
| `Strg+Umschalt+S` | Peer-Sync jetzt auslösen |
| `Strg+A` | Alle Tabellenzeilen auswählen |
| `Strg+F` | Suchfeld |
| `Strg+Umschalt+F` | Filter-Fenster |
| `Strg+Umschalt+B` | Nur ohne Bestätigung |
| `Strg+,` | Konfigurieren |
| `Strg+Q` | Beenden |
| `F1` | Hilfe |
| `Entf` | Ausgewählte QSOs löschen (mit Bestätigung) |

### Falsch kodierte Einträge in QLog reparieren

**Werkzeuge → QLog: falsch kodierte Einträge suchen** zeigt falsch dargestellte Umlaute und Sonderzeichen mit Vorher und Nachher. Geändert wird nur, was angehakt ist; vorher legt der Hub eine Sicherung neben der `qlog.db` an. Bitte QLog dafür beenden. QLog markiert geänderte QSOs bei manchen Online-Diensten als „geändert“.

**Abgeschnittene Werte** in diesen Listen lassen sich per Doppelklick auf „Nachher“ von Hand ändern oder per Rechtsklick online nachschlagen (Name, QTH, Grid; auch für mehrere markierte Zeilen). Die Dienste liefern die heutigen Angaben.

### Einträge in Wavelog ändern

Dafür braucht es ein **v2-Token** (beginnt mit `wl2_`, Rechte `qso:read` und `qso:write`), einzutragen unter *Konfiguration → Wavelog → v2-Token*. Upload und Abruf nutzen weiter den normalen API-Key.

- Rechtsklick → **In Wavelog aktualisieren**: überträgt Name, QTH und Grid der markierten QSOs.
- **Werkzeuge → Wavelog: falsch kodierte Einträge suchen**: repariert falsch dargestellte Umlaute und Sonderzeichen.

Geändert wird nur, was in der Vorher-Nachher-Liste angehakt ist. Die alten Werte stehen danach in `~/.local/share/adif_hub/backups/wavelog_vorher_….json`. Wavelog markiert geänderte QSOs für ClubLog und HRDLog als geändert, wie bei einer Bearbeitung in der Weboberfläche.

### eQSL-Upload

Unter **Datei → Konfigurieren… → eQSL** einschaltbar, standardmäßig aus. Es gelten Benutzername und Passwort des eQSL-Abrufs; der *QTH Nickname* ist nur nötig, wenn es zum Rufzeichen mehrere eQSL-Konten gibt. Bei mehreren Standorten lässt er sich nach eigenem Locator angeben: `JO41=Zuhause, JO31=Portabel`; ein Eintrag ohne `=` gilt für alle anderen Orte. Passt keiner, bleibt das QSO unter *Wartende Uploads*. Hochgeladen werden neu geloggte QSOs, die noch nicht als gesendet markiert sind. Ein älteres Log wird nicht nachträglich hochgeladen. Lädt schon ein anderes Programm (z. B. Wavelog) zu eQSL hoch, bleibt der Upload besser aus.

Weist eQSL die Anmeldung ab, wird nichts mehr gesendet, bis Passwort geändert oder in *Wartende Uploads* auf *Erneut versuchen* geklickt wird. Abgelehnte QSOs bleiben dort mit dem Grund stehen. QSOs mit einem anderen Stationsrufzeichen als dem Konto werden nicht gesendet.

### Wartende Uploads

**Werkzeuge → Wartende Uploads** zeigt, was noch nicht übertragen wurde, mit dem Grund. *Erneut versuchen* gilt für die markierten Zeilen, ohne Markierung für alle. LoTW, QRZ.com, HamQTH und eQSL merken sich offene Uploads über den Neustart hinaus; bei Wavelog und HRDLog erscheinen nur Fehlschläge seit dem Programmstart. Lehnt eQSL, QRZ.com oder HamQTH ein QSO ab oder will tqsl es nicht signieren (etwa weil Locator oder Datum nicht zum Zertifikat oder Standort passen), bleibt es mit dem Grund („Abgelehnt: …“) in der Liste und wird erst auf *Erneut versuchen* wieder gesendet. Bei den übrigen Diensten erscheinen endgültig abgelehnte QSOs unter Umständen nicht.

### Sicherung und Neuaufbau

Der Hub sichert die Datenbank einmal täglich beim Start und vor „Datenbank neu aufbauen“ nach `~/.local/share/adif_hub/backups/` (die letzten 7).

**Sicherung zurückspielen:** Hub beenden, die Sicherung als `~/.local/share/adif_hub/qsos.db` kopieren und die Dateien `qsos.db-wal` und `qsos.db-shm` löschen.

**Werkzeuge → Datenbank neu aufbauen** sichert, leert und liest beim nächsten Start alle aktiven Quellen vollständig neu ein. LoTW und eQSL werden dabei seit dem 01.01.1970 abgerufen. Nichts wird erneut hochgeladen. Zurück kommt nur, was in den eingeschalteten Quellen steht: QSOs, die nur per UDP oder Peer-Sync ankamen, gehen verloren (ihre Zahl nennt die Warnung vorher), ebenso Änderungen, die nur im Hub stehen. Gelöschte QSOs können wieder auftauchen.

---

## Konfigurationsdialog

Öffnen über **Datei → Konfigurieren…**. Die Konfiguration wird sofort nach dem Schließen gespeichert.

### Tabs Übersicht

Die Seiten stehen links in drei Gruppen.

| Gruppe | Seite | Inhalt |
|--------|-------|--------|
| Quellen | WSJT-X | UDP-Empfang und `wsjtx_log.adi` |
| Quellen | MSHV | UDP-Empfang und `mshvlog.adi` |
| Quellen | FLdigi | Pfad zur FLdigi-ADIF-Datei |
| Quellen | ADIF-Dateien | Weitere Dateien importieren oder beobachten |
| Quellen | CQRLOG, QLog, Log4OM | Datenbankzugang |
| Online-Dienste | LoTW, eQSL | Zugangsdaten und Abrufintervall |
| Online-Dienste | QRZ.com | API-Key, Lookup-Zugang, Upload |
| Online-Dienste | HamQTH, HRDLog.net | Zugangsdaten und Upload |
| Online-Dienste | Wavelog | URL, API-Key, v2-Token, Station |
| Allgemein | Ausgaben | ADIF-Datei, UDP, UAAC, LoTW-Upload |
| Allgemein | Peer Sync | Sync-Server, Peer-Host und -Port |
| Allgemein | Logging | Log-Level und Log-Datei |

Beim Peer-Sync brauchen beide Seiten dieselbe Programmversion und ungefähr richtig gehende Uhren (höchstens 10 Minuten Abweichung). Das Log wird unverschlüsselt übertragen, also nur im eigenen Netz verwenden.

### Log-Level

Unter *Logging* kann der Detailgrad der Logmeldungen geändert werden:
- `INFO` (Standard) — normale Betriebsmeldungen
- `DEBUG` — ausführliche Diagnosemeldungen (für Fehlersuche)
- `WARNING` / `ERROR` — nur Warnungen oder Fehler

Der Log-Level wird **sofort** wirksam, ohne Neustart.

---

## Log-Viewer

Öffnen über **Hilfe → Log anzeigen…** (`Strg+L`).

Der Log-Viewer zeigt:
- **Alle Meldungen seit Programmstart** (aus der Log-Datei geladen)
- **Neue Meldungen live** (werden alle 500 ms aktualisiert)

### Farbcodierung

| Farbe | Level |
|-------|-------|
| Grau | DEBUG |
| Weiß | INFO |
| Gelb | WARNING |
| Rot | ERROR / CRITICAL |

Das Fenster kann minimiert werden (Titelleisten-Schaltfläche) und bleibt im Hintergrund aktiv. 
---

## Start, Updates und Beenden

Das Schließen des Hauptfensters über das **X** beendet ADIF Hub.

**Updates:** Beim Start fragt ADIF Hub bei GitHub nach einer neueren Version und zeigt sie unten rechts an (abschaltbar unter *Hilfe → Beim Start nach Updates suchen*). Das Linux-AppImage kann außerdem von Gear Lever oder AppImageUpdate aktualisiert werden.

Beim Start liest ADIF Hub die lokalen Logs vollständig ein und ergänzt fehlende QSOs, auch solche, die bei geschlossenem Programm geloggt wurden; diese werden an die aktiven Ausgaben (außer UDP-Feed) weitergegeben. Bei vorhandenen Einträgen werden nur leere Felder gefüllt und neue QSL-Bestätigungen übernommen.

**LoTW nachholen:** QSOs markieren, Rechtsklick → *Zu LoTW hochladen*. Bereits als gesendet markierte werden übersprungen, Duplikate erkennt LoTW selbst.

**Portabelbetrieb (LoTW und Wavelog):** Zu jedem QSO wählt der Hub den TQSL-Standort bzw. das Wavelog-Stationsprofil, dessen Rufzeichen und Locator zu `STATION_CALLSIGN` und `MY_GRIDSQUARE` des QSOs passen; der eingestellte hat Vorrang. Gibt es keinen passenden (z. B. `DL4ABC/P` oder ein anderer Locator), wird das QSO nicht gesendet und steht unter *Werkzeuge → Wartende Uploads*. Dann den Standort in TQSL (für ein `/P`-Rufzeichen mit eigenem Zertifikat) bzw. das Profil in Wavelog anlegen und *Erneut versuchen* wählen.

Fehlgeschlagene LoTW-, QRZ.com- und HamQTH-Uploads bleiben gespeichert und werden später wiederholt.

---

## Dateipfade

### Linux

| Datei | Pfad |
|-------|------|
| Konfiguration | `~/.config/adif_hub/config.yaml` |
| Datenbank | `~/.local/share/adif_hub/qsos.db` |
| Log-Datei | `~/adif_hub.log` (einstellbar unter *Datei → Konfigurieren…*) |
| LoTW State | `~/.local/share/adif_hub/lotw_since.txt` |
| eQSL State | `~/.local/share/adif_hub/eqsl_since.txt` |
| LoTW Poll-Zeit | `~/.local/share/adif_hub/lotw_last_poll.txt` |
| eQSL Poll-Zeit | `~/.local/share/adif_hub/eqsl_last_poll.txt` |
| Letzter vollständiger Abruf | `~/.local/share/adif_hub/lotw_last_full.txt`, `eqsl_last_full.txt` |
| Sync-Schlüssel | `~/.config/adif_hub/sync_key.txt` |

### Windows

Dieselbe Struktur unter `C:\Users\<Benutzername>\.config\adif_hub\` bzw. `C:\Users\<Benutzername>\.local\share\adif_hub\`.

### Konfiguration zurücksetzen

Zum vollständigen Zurücksetzen auf Werkseinstellungen:

```bash
rm ~/.config/adif_hub/config.yaml
# Beim nächsten Start wird die Vorlage aus config/config.yaml kopiert
```

---

## Fehlerbehebung

### WSJT-X sendet keine QSOs

1. In WSJT-X: *Datei → Einstellungen → Meldung* — UDP-Serveradresse muss `127.0.0.1` sein, Port `2237`
2. Sicherstellen, dass ADIF Hub **vor** dem Loggen in WSJT-X läuft
3. WSJT-X Quelle im Panel muss aktiviert sein (grüner Punkt oder eingeschaltete Schaltfläche)
4. Log-Viewer öffnen (`Strg+L`) — eventuelle Fehler erscheinen in Rot

### Was holen LoTW und eQSL ab?

Im eingestellten Abstand nur die seit dem letzten Abruf neu bestätigten QSOs, auch zu alten Kontakten. Beim ersten Mal, dann einmal pro Woche und mit **↻** in der Seitenleiste alle Bestätigungen seit 1970; das kann einige Minuten dauern.

### LoTW / eQSL-Abruf schlägt fehl

- Credentials in *Konfigurieren → LoTW / eQSL* prüfen
- Internetzugang sicherstellen
- Log-Viewer zeigt den genauen Fehlertext — bei eQSL wird, falls kein `.ADI`-Link gefunden wird, die vom Server zurückgegebene Meldung angezeigt (z. B. falsches Passwort, keine neuen QSLs)
- **Throttling**: Nach einem Neustart innerhalb des Poll-Fensters wartet die Quelle automatisch. Status zeigt einen blauen Punkt mit Countdown (`⏳N m`) im Quellen-Panel bzw. „Nächster Abruf in N Min." im Log — das ist kein Fehler

### QSL-Status fehlt nach LoTW-Import

- LoTW setzt `lotw_qsl_rcvd`, nicht `qsl_rcvd` — die Spalten „LoTW Rcvd" und „QSL Rcvd" sind getrennte Felder
- Spalten „LoTW Sent" und „LoTW Rcvd" in *Ansicht → Spalten auswählen…* aktivieren

### Source-Spalte zeigt „wsjtx_log.adi" statt „WSJT-X ADIF"

Das war ein Fehler in älteren Versionen. Beim Start der aktuellen Version wird die Datenbank automatisch bereinigt. Falls das Problem weiterhin auftritt:
1. Log-Viewer öffnen → nach „_source-Migration" suchen
2. Wenn die Meldung fehlt, ist die Datenbank möglicherweise sehr alt — Neustart hilft

### Programm startet, aber GUI erscheint nicht

- Headless-Modus aktiv? `python main.py` ohne `--no-gui` starten
- Auf Linux ohne Display: `DISPLAY=:0 python main.py`

### Datenbank zurücksetzen (alle QSOs löschen)

```bash
rm ~/.local/share/adif_hub/qsos.db
# Beim nächsten Start wird eine neue leere Datenbank erstellt
```

> **Achtung:** Alle QSOs gehen verloren. Vorher per Strg+E eine vollständige ADIF-Datei exportieren.

### Log-Datei analysieren

```bash
tail -f ~/adif_hub.log
# oder
grep ERROR ~/adif_hub.log
```

---

## Kommandozeilenoptionen

```
python main.py [Optionen]

Optionen:
  --config PFAD      Alternative Konfigurationsdatei verwenden
  --no-gui           Headless-Modus (kein Fenster, Strg+C zum Beenden)
  --log-level LEVEL  Log-Level überschreiben (DEBUG|INFO|WARNING|ERROR)
```

Beispiel für headless-Betrieb auf einem Server:

```bash
python main.py --no-gui --log-level INFO
```

Ohne Fenster laufen die Quellen und Ausgaben, die zuletzt im Fenster eingeschaltet waren. Wurde die Konfiguration nie mit Fenster benutzt, laufen alle eingerichteten.
