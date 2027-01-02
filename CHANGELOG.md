# Changelog

## v0.9.48 — 2027-01-02

### Neu
- Name und QTH neu geloggter QSOs lassen sich automatisch von QRZ.com ergänzen, bevor das QSO gespeichert und hochgeladen wird (Einstellungen → QRZ.com, braucht Benutzername und Passwort).
- Werkzeuge → Fehlende Namen/QTH ergänzen: füllt leere Namen und QTH des ganzen Bestands von QRZ.com.
- Cabrillo-Export der markierten QSOs für Contest-Abgaben (Rechtsklick oder Werkzeuge).
- eQSL-Upload: QTH-Nickname je eigenem Locator (`JO41=Zuhause, JO31=Portabel`).

### Fixes
- LoTW-Upload prüft den Locator wie TQSL: Ein genauerer Locator im Log (z. B. 8-stellig) passt nicht mehr zu einem gröberen Standort; das QSO wartet dann, statt von TQSL abgelehnt zu werden.
- Tägliche Datenbank-Sicherungen verdrängen die Sicherungen vor „Duplikate bereinigen“ und „Neu aufbauen“ nicht mehr.
- Fehlt `db_path` bei QLog, wird der richtige Standardpfad verwendet.
- LoTW liefert jetzt mit, unter welchem eigenen Rufzeichen ein QSO bestätigt wurde; Bestätigungen landen damit auch bei mehreren Rufzeichen am richtigen Eintrag. „/P“ und Ähnliches zählen als dasselbe Rufzeichen.
- LoTW: Die Einstellung `qsl_only` ist entfallen; LoTW kannte den dafür gesendeten Parameter nicht.

## v0.9.47 — 2027-01-02

### Fixes
- LoTW, eQSL, QRZ.com und Wavelog merken sich den Lesestand erst, wenn die abgerufenen QSOs gespeichert sind; bisher konnten bei einem Absturz oder Schreibfehler QSOs dauerhaft fehlen.
- Log4OM: Eine `0` in Feldern wie CQ-/ITU-Zone, DXCC, Frequenz oder Leistung wird nicht mehr als Wert übernommen.

## v0.9.46 — 2027-01-02

### Neu
- Neues Aussehen: Seitenleiste als Karten mit Schiebeschaltern, ruhigere Tabelle, Band und Mode als farbige Etiketten, QSL-Status als Zeichen (✓ ja, ? angefordert, ✕ ungültig, · nein).
- Kennzahlen über der Tabelle: QSOs, heute, Anteil bestätigt, Länder (abschaltbar unter Ansicht → Kennzahlen anzeigen).
- Filter zum Anklicken unter dem Suchfeld: Alle, Heute, Ohne Bestätigung, die häufigsten Bänder und Modes.

### Fixes
- Ohne Fenster (`--no-gui`) laufen nur noch die eingeschalteten Quellen und Ausgaben; bisher wurde auch Abgeschaltetes gestartet.
- ADIF-Dateien und FLdigi-Log: Ein gerade halb geschriebenes QSO wird erst gelesen, wenn es vollständig ist.
- ADIF-Export: Die bisherige Datei bleibt erhalten, bis die neue vollständig geschrieben ist.
- Wird QLog, Log4OM oder CQRLOG aus- und wieder eingeschaltet, warten die Online-Dienste nicht mehr endlos auf das Laden.

## v0.9.44 — 2027-01-02

### Fixes
- Ist die Datenbank kurz gesperrt (oder die Platte voll), geht ein gerade empfangenes QSO nicht mehr verloren: Der Hub versucht es erneut.
- „Duplikate bereinigen“ läuft ganz oder gar nicht; ein Abbruch mittendrin lässt die Datenbank unverändert.
- Wird ein QSO in QLog korrigiert, während sein Upload noch wartet, geht die korrigierte Fassung raus; bisher konnte der Upload verloren gehen.
- HamQTH und HRDLog.net: QSOs unter einem fremden Stationsrufzeichen (etwa Clubstation) werden nicht mehr ins eigene Log hochgeladen. /P und Ähnliches zählen als eigenes Rufzeichen.

## v0.9.43 — 2027-01-02

### Fixes
- Wavelog, HRDLog.net und HamQTH: Antwortet statt des Dienstes eine Webseite, gilt das QSO nicht mehr als hochgeladen.
- Der Rufzeichen-Lookup überschreibt Locator, Name oder QTH aus dem Log nicht mehr ungefragt.
- CQRLOG-Quelle: Spaltennamen, Port (64000) und Datenbankname (cqrlog001) stimmen jetzt; bisher konnte sie nicht funktionieren.
- FLdigi-Quelle: Vorgabe ist jetzt das Logbuch von FLdigi (`logbook.adif`, unter Windows `logbook.adi`).

### Neu
- Weichen die Werte des Lookups vom Log ab, fragt ein Fenster, welche ersetzt werden sollen.

## v0.9.42 — 2027-01-02

### Neu
- QSO-Karte neu gestaltet: Band und Mode im Kopf, Angaben als Kacheln, Entfernung mit Kompass. Sie folgt dem hellen oder dunklen Design.
- Die Bereiche der Seitenleiste lassen sich an der Überschrift in eine eigene Reihenfolge ziehen.

### Fixes
- Eine in QLog korrigierte gesendete Seriennummer ändert das QSO, statt ein zweites anzulegen.
- Sind die Wavelog-Stationsprofile oder TQSL-Standorte gerade nicht lesbar, wird nicht mit dem Heimatstandort hochgeladen und nicht „Abgelehnt“ gemeldet.
- Log4OM: Ein neues QSO wird auch nach dem Löschen des letzten erkannt.

## v0.9.41 — 2027-01-02

### Fixes
- Will tqsl ein QSO nicht signieren, verschwindet es nicht mehr still aus der LoTW-Warteschlange. Es bleibt mit der Begründung unter **Werkzeuge → Wartende Uploads**.
- Antwortet LoTW oder eQSL beim Abruf mit einer Fehlerseite, bleibt das Abrufdatum stehen.

### Neu
- LoTW und eQSL holen beim ersten Mal, einmal pro Woche und mit **↻** alle Bestätigungen seit 1970.

### Achtung
- Der erste Abruf nach dem Update kann einige Minuten dauern. Ältere LoTW-Bestätigungen ohne QSO im Log erscheinen als neue Zeilen.
- Die Einstellung „Abrufen seit: … Tage“ entfällt.

## v0.9.40 — 2027-01-02

### Fixes
- Ein Contest-Dupe mit anderer gesendeter Seriennummer bleibt als eigenes QSO erhalten.
- Eine Bestätigung eines Online-Dienstes mit abweichendem eigenem Locator erzeugt keine zweite Zeile mehr; der Locator aus dem Logbuch gilt.
- Der Wavelog-Upload-Status wird ADIF-konform als `APP_WAVELOG_QSO_UPLOAD_STATUS` geschrieben.

## v0.9.39 — 2027-01-02

### Fixes
- Die Warnung vor **Datenbank neu aufbauen** nennt, was verloren geht, und zählt die QSOs, die nur per UDP oder Peer-Sync ankamen.
- **▶** bei einer Datei-Ausgabe meldet in der Statusleiste, was geschrieben wurde.
- Bei verschiedenen Rufzeichen ist im Dialog zum Zusammenführen **Abbrechen** vorgewählt.
- Englische Statusmeldungen und Feldnamen sind jetzt deutsch.
- Die Bedienungsanleitung nennt die richtige Log-Datei (`~/adif_hub.log`).

## v0.9.38 — 2027-01-02

### Neu
- Solange eine Quelle oder Ausgabe einen Fehler hat, steht unten rechts **⚠ n Fehler**; ein Klick listet die Fehler auf.

### Fixes
- Die Log4OM-2-Quelle liest Datenbanken von Log4OM wieder: Sie bricht nicht mehr ab, übernimmt Datum und Uhrzeit, rechnet die Frequenz von kHz in MHz um und liest Stationsrufzeichen und QSL-Bestätigungen. Gegen eine echte Log4OM-Datei noch nicht getestet.
- **Alle Quellen starten/stoppen** schaltet auch die Schalter in der Seitenleiste um.
- **Via UDP senden** sendet auch gespeicherte QSOs und ist bei ausgeschalteter UDP-Ausgabe ausgegraut.

## v0.9.37 — 2027-01-02

### Fixes
- Portabel-QSOs werden nicht mehr unter dem Heimatstandort zu LoTW oder Wavelog hochgeladen. Der Hub wählt den TQSL-Standort bzw. das Wavelog-Stationsprofil passend zu Rufzeichen und Locator des QSOs.

### Achtung
- Gibt es keinen passenden Standort, wird das QSO nicht gesendet und steht unter **Werkzeuge → Wartende Uploads**. Das gilt auch bei abweichendem Locator ohne `/P`.

## v0.9.36 — 2027-01-01

### Neu
- Vor **Felder löschen** und **Zeilen zusammenführen** wird der alte Stand gesichert. **Werkzeuge → Gelöschte oder geänderte QSOs wiederherstellen…** holt ihn zurück; später eingetroffene Bestätigungen bleiben erhalten.

## v0.9.35 — 2027-01-01

### Fixes
- Von QRZ.com oder HamQTH abgelehnte QSOs verschwinden nicht mehr aus **Werkzeuge → Wartende Uploads**. Sie bleiben dort mit dem Grund und werden erst auf „Erneut versuchen“ wieder gesendet.
- Nach einem erfolgreichen QRZ.com-Upload wird der Upload-Status gesetzt.

### Achtung
- Vor diesem Update abgelehnte QSOs erscheinen nicht nachträglich in der Liste.

## v0.9.34 — 2027-01-01

### Fixes
- Wird in QLog Mode, eigenes Rufzeichen, eigener Locator, Satellit oder Ausbreitungsart korrigiert, ändert der Hub das vorhandene QSO, statt ein zweites anzulegen.
- Korrekturen in QLog werden auch erkannt, wenn der Hub währenddessen geschlossen war.
- Ein neuer Kontakt, dem QLog die Nummer eines gelöschten gibt, überschreibt nicht mehr den alten.

### Achtung
- Vor diesem Update vorgenommene Korrekturen werden nicht nachträglich erkannt; vorhandene Doppel bitte von Hand löschen.
- Eine bereits hochgeladene falsche Fassung bleibt beim Online-Dienst stehen; die korrigierte wird nicht automatisch neu gesendet.

## v0.9.33 — 2027-01-01

### Fixes
- Bei aktiver Suche trafen Löschen und Rechtsklick-Aktionen auch ausgeblendete QSOs (seit v0.9.32). Bitte aktualisieren. Versehentlich Gelöschtes: **Werkzeuge → Gelöschte QSOs wiederherstellen**.

## v0.9.32 — 2027-01-01

### Schneller
- Import und erneutes Einlesen großer Logbücher sind deutlich schneller.
- Die Tabelle baut sich viel schneller auf.

### Intern
- Tabelle auf `QTableView` mit eigenem Modell; die großen Module sind aufgeteilt.
- Prüfung auf fehlende Importe und unbekannte Namen vor den Tests (`pyflakes`).
- Peer-Sync: Legt die Gegenstelle vorzeitig auf, erscheint kein Traceback mehr.

## v0.9.31 — 2027-01-01

### Neu
- Doppelklick auf ein QSO zeigt eine kompakte Karte mit den wichtigsten Daten, Entfernung und Richtung, Bestätigungen und Fundorten.

## v0.9.30 — 2027-01-01

### Fixes
- Absturz bei „OK“ im Konfigurationsdialog (seit v0.9.29).
- WSJT-X und MSHV empfingen per UDP nichts (seit v0.9.29).
- Rechtsklick-Menü und Export konnten die falschen QSOs treffen, wenn sich die Tabelle bei offenem Fenster verschob.
- Export „Nur die angezeigten (0)“ exportierte alles.
- Nach Sortieren und Spaltenwechsel war die Tabelle leer.
- Werte mit `|` wurden beim Zusammenführen abgeschnitten.
- Peer-Sync: Schlüssel bleibt, auch wenn die Dateirechte nicht änderbar sind; Wiederholungsschutz gilt auch nach einem Neustart.
- Passwörter bleiben erhalten, wenn der Schlüsselbund das Speichern ablehnt.
- „I“ (ignorieren) wird nicht überschrieben; Rufzeichen wie `VP2E/K1A`.
- Kleinigkeiten: „eben“ bei Ausgaben, Quelle nach dem Wiederherstellen, Datums-Hinweise in der Suche, deutsche Texte in „Wartende Uploads“, Umlaute im eQSL-QTH-Nickname.

## v0.9.29 — 2027-01-01

### Neu
- Suche: deutsche Datumsangaben, `land:=niger` für genaue Treffer, Hinweis bei Tippfehlern.
- ADIF-Export: alle, angezeigte oder markierte QSOs. Nach „Anzeige leeren“ holt „Neu laden“ alles zurück.
- Auch normales Löschen speichert vorher eine Sicherung.
- Häufige Fehlermeldungen in verständlichem Deutsch.

### Fixes
- Tabelle: bei anderer Sortierung konnten Aktualisierungen in der falschen Zeile landen; zusammengeführte Rufzeichen mit `/P` standen doppelt da.
- eQSL-Bestätigungen für VARA-QSOs und abweichende Rufzeichen-Zusätze werden zugeordnet; der Upload-Vermerk kommt bei VARA an.
- eQSL-Upload: Stopp bei abgelehnter Anmeldung, abgelehnte QSOs bleiben sichtbar, fremde Stationsrufzeichen und private Felder werden nicht gesendet.
- Gelöschte Passwörter kommen nicht mehr zurück.
- Wavelog lädt nach der Mode-Umstellung alte QSOs nicht erneut hoch.
- Rufzeichen wie `EA8/G4X`, DCL-Bestätigungen, `|` in unbekannten ADIF-Feldern.
- Eingeschaltete Ausgaben sehen eingeschaltet aus; „eben“ erscheint bei lokalen Quellen erst nach einem QSO.

### Achtung
- Peer-Sync: Anfragen sind jetzt gegen Wiederholung geschützt. Beide Seiten brauchen diese Version.

## v0.9.28 — 2027-01-01

### Neu
- Seitenleiste: lokale Quellen nach Vorrang (Funksoftware vor Logbuchprogrammen), die Online-Dienste stehen ganz unten.

## v0.9.27 — 2027-01-01

### Neu
- Die Suche geht über alle Felder und versteht mehrere Begriffe, Feldangaben (`band:40m`), Ausschlüsse (`-quelle:lotw`) und Zeiträume (`datum:2026-01..2026-06`).
- **Filter…** (`Strg+Umschalt+F`): Auswahlfenster für Zeitraum, Band, Mode, Land und Quelle.
- README: Hinweis, dass ADIF Hub ein Hobbyprojekt ohne Gewähr ist.

## v0.9.26 — 2027-01-01

### Neu
- eQSL-Upload für neu geloggte QSOs, standardmäßig aus (**Datei → Konfigurieren… → eQSL**).

## v0.9.25 — 2027-01-01

### Neu
- „Ansicht → Nur ohne Bestätigung“ (`Strg+Umschalt+B`) zeigt QSOs, für die noch keine Bestätigung angekommen ist.

## v0.9.24 — 2027-01-01

### Fixes
- Wavelog: Upload- und QSL-Status, den Wavelog erst später setzt (z. B. LoTW-Upload), wird bei jedem Abruf übernommen.
- Eine LoTW-Bestätigung setzt auch „an LoTW gesendet“.

## v0.9.23 — 2027-01-01

### Fixes
- Beim Neueinlesen lokaler Logs wird jedes Programm, in dem das QSO steht, als Quelle ergänzt (z. B. fehlte `QL` bei QSOs aus WSJT-X).

## v0.9.22 — 2027-01-01

### Neu
- Spalte „Source“: Badges für HRDLog (`HR`) und Club Log (`CL`).

### Fixes
- Spalte „Source“ zeigt, wo das QSO liegt: Bei Online-Diensten zählt der Upload, nicht die Bestätigung.

## v0.9.21 — 2027-01-01

### Fixes
- Spalte „Source“: Die Badges stehen in jeder Zeile in derselben Reihenfolge (Radio-Software, Logbücher, Online-Dienste).

## v0.9.20 — 2027-01-01

### Neu
- Die ADIF-Mode-Tabelle lässt sich mit `tools/update_adif_modes.py` aktualisieren; ein wöchentlicher Job meldet Änderungen, und gespeicherte QSOs werden bei neuer Tabelle erneut angeglichen.

### Fixes
- HRDLog: QSOs, die nur Online-Dienste kennen, werden nicht mehr hochgeladen.
- Fehlt bei einem Online-Eintrag nur ein Rufzeichen-Zusatz (`/P`, `OE/` …), wird er mit dem lokalen zusammengeführt; es gilt das lokale Rufzeichen. Vorhandene Doppel werden beim Start bereinigt.
- Bandangaben wie `80M` werden einheitlich als `80m` geführt.
- Ein QSO, das zuerst online bekannt war und später aus einem lokalen Log gelesen wird, erhält die lokale Quelle.

## v0.9.19 — 2027-01-01

### Fixes
- VARA-QSOs erschienen doppelt (QLog: `DYNAMIC` + `VARA HF`, QRZ.com: `VARA HF`). Vorhandene Doppel werden beim Start zusammengeführt.
- Alle Submodes aus ADIF 3.1.8 (u. a. FT2, JTTY, FREEDATA, PSK31, C4FM) werden in beiden Schreibweisen als dasselbe QSO erkannt und ADIF-konform als Mode + Submode exportiert.
- HRDLog: Nach einem Timeout steht auch ein bereits vorhandenes QSO im Log.

## v0.9.18 — 2027-01-01

### Neu
- Fehlt einem aktivierten Upload eine Angabe (z. B. das Rufzeichen bei HRDLog), steht links ein Hinweis, statt dass der Dienst stillschweigend fehlt.

### Fixes
- HRDLog: Die „Pause Bulk-Upload“ wirkt jetzt auch beim Erstabgleich.

## v0.9.17 — 2027-01-01

### Fixes
- Source-Badge „HQ“ erscheint auch bei QSOs, die ADIF Hub selbst zu HamQTH hochgeladen hat; bereits hochgeladene werden beim nächsten Abgleich nachgetragen.

## v0.9.16 — 2026-12-29

### Neu
- „Ansicht → Design“: System, Hell oder Dunkel.

### Fixes
- Bei hellem System-Theme waren die Namen eingeschalteter lokaler Quellen und Ausgaben kaum lesbar.
- Die QSL-Spalten haben im hellen Design eigene Farben.

## v0.9.15 — 2026-12-29

### Fixes
- Fehlgeschlagene Uploads von FT4, Q65, FST4, JS8 und QLog-Zeiten mit Sekundenbruchteilen werden wieder wiederholt.
- Wird das erste Einlesen eines Logs abgebrochen, gilt der Rest beim nächsten Start nicht mehr als neu geloggt (kein Massen-Upload).
- CQRLOG: Stoppen während des Einlesens reicht das Log nicht mehr als neue Kontakte weiter.
- Online-Löschen: Enter löscht nicht mehr. Einträge, die auch zu einem behaltenen QSO gehören, sind nicht angehakt. Wartende Uploads entfallen nur für wirklich gelöschte QSOs, gelöschte werden nicht wieder hochgeladen.
- Beim Beenden während des Löschens fragt das Programm nach.
- Der Löschdialog nennt die nicht eingerichteten Dienste, Fehlermeldungen sind verständlich.
- Leerer Kasten „Online-Dienste“ beim ersten Start ist beschriftet.

- Ein `DATA`/`MFSK` aus dem Logbuch ersetzt keinen genauen Mode mehr.
- QRZ.com-Bestätigungen werden auch bei leicht abweichender Uhrzeit zugeordnet.
- Löschen entfernt nicht mehr zwei Tabellenzeilen, die sich nur im eigenen Rufzeichen unterscheiden.
- „Duplikate bereinigen“ sichert vorher die Datenbank.
- Online-Suche mit Fortschrittsfenster und „Abbrechen“; Tooltips der Seitenleiste auf Deutsch; Datei-Ausgaben haben ▶ statt ↓.

### Neu
- „Werkzeuge → Gelöschte QSOs wiederherstellen…“ liest die Sicherung gelöschter QSOs wieder ein.

## v0.9.14 — 2026-12-29

### Neu
- QRZ.com-Bestätigungen: neue Spalte „QRZR“ (die bisherige Spalte „QRZ“ heißt „QRZS“). Bei jedem Abruf fragt der Hub auch nach bestätigten QSOs, damit später bestätigte ankommen.

### Änderungen
- Das Programm schließt deutlich schneller, auch während des Starts: Die Quellen reagieren sofort auf das Stoppen, und noch nicht verarbeiteter Logbuch-Verlauf wird beim nächsten Start neu gelesen.
- Seitenleiste neu geordnet: Online-Dienste mit einer Zeile je Dienst (↓ Abrufen, ↑ Hochladen), darunter lokale Quellen und lokale Ausgaben.

## v0.9.13 — 2026-12-29

### Fixes
- Ein Eintrag, der nur aus Online-Diensten stammt und sich allein im Mode unterscheidet (z. B. FSQ statt FT2), wird mit dem Logbuch-QSO zusammengeführt. Bedingung: gleiche Rapporte, Frequenz (±1 kHz) und Zeit (±2 Minuten).

### Neu
- „Löschen (auch online)…“ im Kontextmenü: löscht QSOs lokal und bei QRZ.com, Wavelog, HamQTH und HRDLog. Vor dem Löschen zeigt ein Dialog die Treffer; eine ADIF-Kopie landet im Ordner `backups`.

## v0.9.12 — 2026-12-28

### Fixes
- Der HamQTH-Abgleich lädt keine QSOs mehr hoch, die nur aus Online-Diensten stammen.

## v0.9.11 — 2026-12-28

### Neu
- HamQTH-Abgleich: Nach dem Laden der Logs fragt der Hub für jedes QSO ohne Status bei HamQTH nach. Vorhandene bekommen die Quelle „HamQTH“ und „Y“, fehlende werden hochgeladen. Die Ergebnisse bleiben bei „Datenbank neu aufbauen“ erhalten.

## v0.9.10 — 2026-12-28

### Fixes
- Die Tabelle zeigt ein QSO nicht mehr doppelt, wenn QLog seine Uhrzeit mit Sekundenbruchteilen speichert.

## v0.9.9 — 2026-12-28

### Fixes
- Die Spalte „HamQTH“ wird nach einem erfolgreichen Upload gesetzt (auch wenn HamQTH das QSO schon hatte).

## v0.9.8 — 2026-12-28

### Fixes
- QRZ.com und andere Online-Dienste überschreiben Name, QTH und Adresse aus dem Logbuch nicht mehr (dort kamen falsch kodierte Texte an).
- `LSB`/`USB` als Mode (QRZ.com) wird als `SSB` mit Submode erkannt und nicht mehr doppelt angelegt.
- Die Tabelle zeigt ein QSO nicht mehr doppelt, wenn es während des Ladens aktualisiert wird.

## v0.9.7 — 2026-12-28

### Fixes
- Der LoTW-Abruf löst keine Uploads mehr aus. Der Wavelog-Abgleich beim Start lädt keine Kontakte hoch, die nur aus Online-Diensten stammen.
- LoTW- und QRZ.com-Einträge werden mit vorhandenen QSOs bis 30 Minuten Zeitabweichung zusammengeführt statt doppelt angelegt.
- LoTW-Upload in der AppImage: `tqsl` startet mit den Bibliotheken des Systems.

## v0.9.6 — 2026-12-28

### Fixes
- Die Spalte „Wavelog“ zeigt wieder an, welche QSOs in Wavelog sind: Der Abruf setzt den Status, und beim Start wird er für bereits gemerkte Uploads nachgetragen.
- Der QRZ.com-Abruf liest die Antwort wieder; bisher kamen keine QSOs an. Fehlermeldungen von QRZ.com werden angezeigt.

### Geändert
- Der Button „Datenbank leeren“ entfällt; dafür gibt es Werkzeuge → Datenbank neu aufbauen.
- „Datenbank neu aufbauen“ ruft LoTW und eQSL seit dem 01.01.1970 ab statt nur den eingestellten Zeitraum.

## v0.9.5 — 2026-12-28

### Fixes
- Frisch empfangene QSOs lassen sich wieder löschen und zusammenführen.
- „OK“ im Konfigurationsdialog verwirft keine Einstellungen mehr.
- QSL- und Upload-Status werden nicht mehr von `Y`/`V` auf `N` zurückgesetzt; QLog erhält Bestätigungen auch für vorhandene Kontakte.
- Verschiedenes eigenes Rufzeichen, Standort oder Satellit ergibt wieder getrennte QSOs.
- Korrekturen aus QLog und dem Zusammenführen-Dialog werden übernommen.
- ADIF: `QSLRDATE`/`QSLSDATE`, FT4/Q65 als Submode von MFSK, volle Frequenzgenauigkeit, alle Bänder.
- eQSL-Daten der Gegenstation landen nicht mehr in den eigenen Feldern.
- Ein längerer Locator eines anderen Orts ersetzt den vorhandenen nicht mehr.

### Geändert
- Gelöschte QSOs kommen beim erneuten Einlesen der Logs nicht wieder.
- Oberfläche durchgehend deutsch, Konfigurationsdialog mit Seitenliste, Quellen als erkennbare Schalter, Fehler in der Statusleiste, Entf-Taste zum Löschen.
- „Alle QSOs → QLog schreiben (ohne Backup)“ entfällt.

---

## v0.9.4 — 2026-12-27

### Neu
- **Tools → Wartende Uploads**: zeigt offene Uploads mit Fehlergrund; *Erneut versuchen* für markierte oder alle.

---

## v0.9.3 — 2026-12-27

### Neu
- In den Vorher-Nachher-Listen (QLog, Wavelog) lässt sich der neue Wert bearbeiten oder per Rechtsklick bei QRZ.com, HamQTH oder QRZ.ru nachschlagen.

---

## v0.9.2 — 2026-12-27

### Neu
- **Tools → QLog: falsch kodierte Einträge suchen**: repariert falsch dargestellte Umlaute und Sonderzeichen direkt in QLog, mit Vorher-Nachher-Liste und Sicherung.

---

## v0.9.1 — 2026-12-27

### Fixes
- FT4-Kontakte, die ein Programm als „MFSK16“ führt, werden als derselbe Kontakt erkannt und als FT4 angezeigt. Vorhandene Doppeleinträge werden beim Start einmalig zusammengeführt.
- Keine Fehlermeldung mehr, wenn das Fenster während des Ladens geschlossen wird.

---

## v0.9.0 — 2026-12-27

### Neu
- **Vorhandene QSOs in Wavelog ändern** (Name, QTH, Grid) über die API v2, mit eigenem v2-Token: Rechtsklick → *In Wavelog aktualisieren* oder *Tools → Wavelog: falsch kodierte Einträge suchen*. Vorher-Nachher-Liste; die alten Werte werden in `backups/` gespeichert.
- Warnung, wenn ein v2-Token im Feld für den API-Key steht.

---

## v0.8.0 — 2026-12-27

### Neu
- **Automatische Sicherung** der Datenbank: einmal täglich beim Start und vor „Datenbank leeren“. Die letzten 7 liegen in `~/.local/share/adif_hub/backups/`.
- **Tools → Datenbank neu aufbauen**: sichert, leert, setzt die Abrufmarken zurück und liest beim nächsten Start alles neu ein.

### Intern
- Die Tests laufen vor jedem Build auf GitHub.

---

## v0.7.3 — 2026-12-27

### Fixes
- **In QLog schreiben** legte für vorhandene Kontakte Doppeleinträge an, weil die Startzeit als Text verglichen wurde. Jetzt wird auf die Sekunde (bzw. bei gleichem Band und Mode bis 120 s) zugeordnet.
- Die QLog-Sicherung enthält auch Änderungen, die noch in der WAL-Datei stehen.

### Neu
- *In QLog schreiben* zeigt abweichende Werte für Name, QTH und Grid als Vorher-Nachher-Liste und überschreibt die angehakten.

---

## v0.7.2 — 2026-12-27

### Fixes
- Dateidialoge zeigen versteckte Ordner wie `~/.local` und starten im Ordner des eingetragenen Pfads.

### Neu
- Abgeschnittene Texte in Name, QTH, Country und Comment erscheinen beim Überfahren als Tooltip.
- Schmale Status- und Zonenspalten mit Kürzeln (`CQ`, `ITU`, `LoS`, `eQS` …), zentrierten Werten und vollem Namen als Tooltip.
- Geänderte Spaltenbreiten werden gespeichert und beim Start wiederhergestellt.
- Spalten lassen sich nicht schmaler ziehen als ihre Überschrift.
- Seitenleiste ein-/ausblenden: Knopf links neben der Suche, *View → Seitenleiste anzeigen* oder `F9`. Der Zustand wird gespeichert.

---

## v0.7.1 — 2026-12-27

### Verbesserungen
- Deutlich kleinere AppImage/EXE: nur noch die benötigten Teile von PyQt6 werden eingepackt.
- Weniger Arbeitsspeicher: Der QSO-Zwischenspeicher wird nach 30 Sekunden freigegeben.
- Toten Code und doppelten Code im Hauptfenster entfernt.

---

## v0.7.0 — 2026-12-27

### Neu
- **Zeichensatz-Reparatur beim Einlesen**: Falsch gelesene Umlaute und Sonderzeichen (`STÃ‰PHANE` → `STÉPHANE`) werden aus allen Quellen korrigiert, bevor sie gespeichert werden.
- **LoTW-Upload von Hand**: QSOs markieren → Rechtsklick → *Zu LoTW hochladen*. Erfolgreich übertragene QSOs (auch automatische) erhalten `LOTW_QSL_SENT = Y`.

### Fixes
- Linux-AppImage: Menükategorie `Network;HamRadio;`, damit der Eintrag nicht unter „Sonstiges“ landet.

---

## v0.6.0 — 2026-12-27

### Neu
- **Update-Prüfung**: ADIF Hub fragt beim Start bei GitHub nach einer neueren Version und zeigt unten rechts einen Link. Manuell über *Help → Nach Updates suchen…*, abschaltbar über *Help → Beim Start nach Updates suchen*.
- **Updates über Gear Lever / AppImageUpdate**: Das Linux-AppImage enthält die Update-Adresse; zum Release gehört eine `.zsync`-Datei.

---

## v0.5.2 — 2026-12-27

### Fixes
- Linux-AppImage: richtiges Programm-Icon statt eines grünen Vierecks.

---

## v0.5.1 — 2026-12-27

### Wichtig
- **LoTW-Upload hat bisher nichts hochgeladen**: `tqsl` wurde ohne `-u` aufgerufen und hat nur signiert, ADIF Hub meldete trotzdem Erfolg. Bereits als „hochgeladen“ gemeldete QSOs bitte einmal von Hand mit TQSL aus dem ADIF-Log hochladen.

### Fixes
- Beenden (X, Strg+Q, Tray) stürzte in v0.5.0 ab.
- Nach dem Speichern der Einstellungen wurden QSOs doppelt ausgegeben und hochgeladen.
- Wavelog-/HRDLog-Abgleich und Online-Quellen starten erst, wenn die lokalen Logs gespeichert sind.
- Quellen-Prioritäten greifen (WSJT-X/MSHV/FLdigi vor Logbuch-Programmen vor Online-Diensten); bei gleichem Rang bleibt der vorhandene Name/QTH.
- Upload-Rückmeldungen setzen nur noch das Statusfeld und überschreiben keine neueren Daten.
- Umlaute in ADIF-Feldern werden nicht mehr abgeschnitten.
- Wavelog: ein einzelner Live-Upload ersetzt nicht mehr die Baseline (verhindert Komplett-Upload des Logs).
- CQRLOG: leere Spalten nicht mehr als „None“; neue QSOs werden zuverlässig gesehen.
- Peer-Sync: ein hängender Client blockiert den Server nicht mehr; Größenlimit für Anfragen.

### Geändert
- **QSOs, die bei geschlossenem Hub geloggt wurden**, werden jetzt auch an LoTW, QRZ.com, HamQTH, Wavelog, HRDLog und in die ADIF-Datei ausgegeben (nicht an den UDP-Feed).
- Fehlgeschlagene LoTW-, QRZ.com- und HamQTH-Uploads bleiben gespeichert und werden wiederholt (beim Start und alle 15 Minuten ohne neue QSOs).
- Beim Start werden aus den lokalen Logs auch leere Felder ergänzt und neue QSL-Bestätigungen übernommen. Vorhandene Werte bleiben.

---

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
