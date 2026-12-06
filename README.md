# Vereinskasse

Abrechnungssystem für Getränke, Speisen und Snacks im Vereinsheim.
Mitglieder melden sich mit Chip (oder nur mit ihrer 4-stelligen PIN) an, scannen ihre Artikel und buchen sie auf ihren **Deckel**.
Bezahlt wird später (bar), und ein **Vorstandsmitglied bestätigt** jede Zahlung.

Benötigt nur **Python 3.9 oder neuer**. Es müssen keine weiteren Pakete installiert werden, die Datenbank ist SQLite.

## Starten

```bash
python3 server.py            # normaler Betrieb, Port 8080
python3 server.py --demo     # mit Demo-Artikeln und -Mitgliedern (nur bei leerer Datenbank)
```

- **Kasse** (Touchscreen am Tresen): `http://<rechner>:8080/`
- **Verwaltung** (Vorstand/Admin, auch vom Handy im WLAN): `http://<rechner>:8080/admin`

Beim ersten Aufruf der Verwaltung ohne Demo-Daten erscheint die **Ersteinrichtung** für den ersten Admin.
Danach unter *Einstellungen → Vereinsdesign* das Vereinslogo hochladen und die Vereinsfarbe setzen.

Demo-Zugänge (nur mit `--demo`):

| Nr.  | Name            | Rolle    | Chip       | PIN  |
|------|-----------------|----------|------------|------|
| 1001 | Anna Becker     | Admin    | 0001234567 | 1357 |
| 1002 | Bernd Schulz    | Vorstand | 0002345678 | 2468 |
| 1003 | Clara Wagner    | Mitglied | 0003456789 | 3579 |
| 1004 | Dieter Hoffmann | Mitglied | 0004567890 | (keine, wird beim ersten Login festgelegt) |
| 1005 | Emil Jung       | Mitglied, 16 Jahre (Jugendschutz) | 0005678901 | 4826 |

Dazu 10 Gastzugänge G001–G010 (PINs in der Verwaltung unter *Mitglieder & Deckel → Gastzugänge*) und das Vereinskonto V001 „Bewirtung“.

## Funktionen

**Kasse**
- Anmeldung per Chip, ersatzweise **nur mit der 4-stelligen PIN** (ohne Mitgliedsnummer)
- Jede PIN ist eindeutig. Mitglieder legen ihre PIN selbst fest (bei der ersten Chip-Anmeldung) und können sie ändern. Zurücksetzen kann nur der Admin (es gibt dann eine Einmal-PIN).
- Schutz gegen Ausprobieren: Nach 5 falschen PINs innerhalb von 10 Minuten ist die PIN-Anmeldung am Gerät 2 Minuten gesperrt. Die Anmeldung per Chip funktioniert weiter. Beide Werte sind einstellbar.
- Artikel per Barcode scannen, Artikel ohne Barcode (Bratwurst, Kaffee …) über Schnelltasten
- **Deckel-Limit:** Ab einem Höchstbetrag (Standard 50 €, je Mitglied änderbar) bucht die Kasse erst nach einer Zahlung wieder.
- **Jugendschutz:** Artikel können „ab 16“ oder „ab 18“ sein. Mitglieder mit eingetragenem Geburtsdatum unter dieser Grenze bekommen sie nicht.
- **Runde ausgeben:** Artikel scannen, „Runde ausgeben“ antippen, Anzahl Personen eingeben. Alles landet auf dem eigenen Deckel.
- **Bewirtung:** Vorstand und Admin können statt auf den eigenen Deckel auf ein Vereinskonto buchen (z. B. Freibier beim Sommerfest).
- Schalter „Für einen Gast“: berechnet den Gastpreis auf den Deckel des Mitglieds
- **Vereinsgäste:** Jedes Mitglied kann über „Gast-PIN ausgeben“ einen freien Gastzugang ausgeben und bekommt die PIN angezeigt. Der Gast bucht damit auf seinen eigenen Gast-Deckel zum Gastpreis. Gäste sind Gäste des Vereins: Das ausgebende Mitglied wird nur zur Nachvollziehbarkeit gespeichert und haftet nicht.
- **Gäste bezahlen auch ohne Vorstand:** Bei Gästen darf jedes Vereinsmitglied die Barzahlung mit Chip oder PIN bestätigen (nicht der Gast selbst). Solche Zahlungen erscheinen in der Verwaltung als „bitte prüfen“, bis ein Vorstand sie abhakt. Ist der Gast-Deckel bezahlt, wird der Zugang automatisch beendet und bekommt eine neue PIN.
- **Mein Konto:** Verzehr je Artikel und alle Buchungen nach Tagen, wählbar „Seit letzter Abrechnung“ (auch über mehrere Monate), „Dieser Monat“, „Letzter Monat“, „Letzte 3 Monate“ oder „Dieses Jahr“.
- **Beleg:** Nach dem Buchen und Bezahlen auf Wunsch (oder immer) einen Beleg bzw. eine Quittung auf einem 80-mm-Bondrucker drucken, mit MwSt-Ausweis.
- Chip erneut vorhalten = buchen und abmelden. Ohne Eingabe wird nach 20 s ein gefüllter Warenkorb gebucht und abgemeldet (einstellbar).
- Eigene letzte Buchung innerhalb von 5 Minuten selbst stornieren
- Deckel bar bezahlen (Mitglieder): Ein Vorstandsmitglied bestätigt mit eigenem Chip oder eigener PIN (**Vier-Augen-Prinzip**)
- **PayPal:** Statt bar kann das Mitglied einen QR-Code mit dem Handy scannen (PayPal.me-Link des Vereins mit Betrag) und tippt danach „Ich habe bezahlt“. Standard: Der Deckel wird ausgeglichen, sobald ein Vorstand den Eingang im PayPal-Konto bestätigt. Einstellbar: sofort gutschreiben, der Vorstand prüft danach. Der QR-Code wird ohne Internet direkt von der Kasse erzeugt (`qr.py`).

**Verwaltung** (Anmeldung mit Mitgliedsnummer + PIN)
- **Übersicht:** offene Deckel, Umsatz, Zahlungseingang, Bargeld in der Kasse, Bewirtung, Deckel über dem Limit, Nachbestellliste, Prüfliste für Gastzahlungen, Warnung bei überfälliger externer Sicherung
- **Mitglieder:** anlegen, Chip zuordnen (Feld anklicken und Chip an den Leser halten), Rollen, Geburtsdatum, E-Mail, eigenes Deckel-Limit, PIN-Reset, Zahlung erfassen (bar, Überweisung, PayPal), Kontoauszug für beliebigen Zeitraum drucken
- **Datenschutz (DSGVO):** *Auskunft* erstellt alle gespeicherten Daten eines Mitglieds als Datei. *Austritt* löscht Chip, PIN, E-Mail und Geburtsdatum. Name, Mitgliedsnummer und Buchungen bleiben wegen der 10-jährigen Aufbewahrungspflicht erhalten.
- **Gutschrift / Freigetränk:** Ein Mitglied bekommt einen Betrag gutgeschrieben (z. B. Helfer), belastet wird ein Vereinskonto.
- **Startgeld:** Startgeld für ein Turnier auf den Deckel mehrerer Teilnehmer buchen
- **Vereinskonten:** für Bewirtung und Gutschriften, zählen nicht zum Umsatz und nicht zu den offenen Deckeln
- Gastzugänge: Vorrat anlegen (z. B. 30 Stück, jeder mit eigener PIN), Status (frei / aktiv, ausgegeben durch wen und seit wann), manuell beenden, PIN-Liste drucken
- Artikel: Mitglieds- und Gastpreis, MwSt-Satz, Mindestbestand, Schnelltaste, Altersgrenze
- **Barcode-Etiketten:** Artikel ohne Barcode bekommen einen internen Code (EAN-13 mit Präfix 20). Etiketten mit Name, Preis und Barcode lassen sich auf A4 (3 × 8) drucken.
- Lager: Der Bestand wird bei jedem Verkauf und Storno automatisch mitgeführt. **Wareneingang scannen:** Barcode scannen, Menge antippen (+6, +12, +24 …), fertig. Ein unbekannter Barcode öffnet direkt „Neuer Artikel“. Dazu Inventur (Differenz oder Schwund/Bruch) und alle Lagerbewegungen.
- **Barkasse:** Ausgaben (mit Beleg-Nr. und Empfänger), Einlagen (z. B. Wechselgeld) und Entnahmen (z. B. Bankeinzahlung) erfassen. Das System kennt jederzeit den Soll-Bestand.
- **Tagesabschluss:** Bargeld nach Scheinen und Münzen zählen. Das System vergleicht mit dem Soll und verlangt bei einer Differenz eine Erklärung.
- **Statistik:** meistverkaufte Artikel, Umsatz nach Wochentag, Uhrzeit und Monat, Einkaufshilfe („reicht noch ca. X Tage“)
- Buchungsjournal mit Filtern, Storno nur als Gegenbuchung mit Pflicht-Begründung
- **Kassenblatt** für den Kassenwart (druckbar bzw. als PDF): Anfangsbestand aus dem letzten Tagesabschluss, je Tag Bareinnahmen mit Belegnummer, Ausgaben, Einlagen, Entnahmen und Tagesabschlüsse, laufender Kassenbestand, Unterschriftsfelder
- Kassenbericht (Umsatz nach Steuersatz, Zahlungseingänge, Umsatz je Artikel, Startgelder, Vereinsbewirtung, offene Deckel, Lager)
- CSV-Export für Kassenwart/Steuerberater (Journal, Umsatz je Artikel, offene Deckel, Lagerbewegungen, Barkasse, Änderungsprotokoll)
- **Kontoauszug per E-Mail:** an alle Mitglieder mit E-Mail-Adresse, auf Knopfdruck oder automatisch am 1. jedes Monats für den Vormonat (Mailserver unter *Einstellungen*)
- Änderungsprotokoll für Preise, Mitglieder, PINs, Gastzugänge, Barkasse und Einstellungen

## Nachvollziehbarkeit (GoBD)

- **Unveränderbar:** Buchungen, Lagerbewegungen, Barkasse, Tagesabschlüsse, Prüfvermerke und das Protokoll können per Datenbank-Trigger weder geändert noch gelöscht werden. Korrekturen gibt es nur als Storno-Gegenbuchung.
- **Manipulationserkennung:** Jede Buchung und jeder Protokolleintrag ist per SHA-256-Hashkette mit dem vorherigen verkettet. Unter *Berichte → Unveränderbarkeit prüfen* wird die Kette kontrolliert.
- Jede Buchung speichert Zeitpunkt, Mitglied, Artikelname, Preis und MwSt-Satz zum Buchungszeitpunkt sowie wer erfasst und wer bestätigt hat.
- **Sicherung:** Die Datenbank wird täglich automatisch nach `daten/backups/` gesichert, zusammen mit `pin.key` (Schlüssel für die PINs, ohne ihn funktionieren die PINs nach einer Wiederherstellung nicht). Zusätzlich kann unter *Einstellungen* ein Ordner auf einem USB-Stick oder Netzlaufwerk eingetragen werden. Dorthin wird stündlich kopiert, und die Übersicht warnt, wenn das länger nicht geklappt hat. Die Aufbewahrungsfrist beträgt 10 Jahre.
- Ältere Datenbanken werden beim Start automatisch auf den neuen Stand gebracht. Daten und Prüfkette bleiben dabei erhalten.

> ⚠️ **Wichtig – bitte mit dem Steuerberater klären:** Elektronische Kassensysteme unterliegen in Deutschland ggf. der
> **Kassensicherungsverordnung (§ 146a AO)**: zertifizierte technische Sicherheitseinrichtung (TSE), Meldung beim
> Finanzamt und Belegausgabepflicht. Ob und wie das für euren Verein gilt (z. B. Zweckbetrieb oder wirtschaftlicher
> Geschäftsbetrieb, Umsatzgrenzen, Abrechnung über Mitgliederkonten statt Barverkauf), kann ich nicht verbindlich beurteilen.
> Die Hashkette ersetzt **keine** zertifizierte TSE. Falls eine TSE nötig ist, lässt sich eine Cloud-TSE (z. B. fiskaly, Deutsche Fiskal)
> später anbinden. Auch die steuerliche Behandlung von Vereinsbewirtung, Freigetränken und Startgeldern bitte dort abklären.

## Hardware

- **Rechner:** Raspberry Pi 4/5 oder ein beliebiger Mini-PC mit Touchscreen (ab 10")
- **Barcodescanner:** jeder USB-Scanner im Tastatur-Modus (HID) mit Enter als Abschluss (Standard bei fast allen Geräten)
- **Chip-Leser:** USB-RFID-Leser im Tastatur-Modus (125 kHz EM4100 oder 13,56 MHz MIFARE, passend zu euren Chips), Ausgabe mit Enter
- **Bondrucker (optional):** 80-mm-Thermodrucker, der unter Linux als Drucker eingerichtet ist (CUPS)
- **Etiketten (optional):** A4-Bögen mit 3 × 8 Etiketten (70 × 37 mm)
- Kein Treiber nötig für Scanner und Leser: Beide Geräte „tippen“ den Code einfach ein.

## Einrichtung auf dem Raspberry Pi

```bash
git clone https://github.com/Torsten2705/vereinskasse.git /opt/vereinskasse
```

Autostart als Dienst (`/etc/systemd/system/vereinskasse.service`):

```ini
[Unit]
Description=Vereinskasse
After=network.target

[Service]
WorkingDirectory=/opt/vereinskasse
ExecStart=/usr/bin/python3 /opt/vereinskasse/server.py --port 8080
Restart=always
User=pi

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now vereinskasse
```

Kiosk-Modus für den Touchscreen (Autostart des Desktops). `--kiosk-printing` druckt Belege ohne Rückfrage auf dem Standarddrucker:

```bash
chromium-browser --kiosk --kiosk-printing --noerrdialogs --disable-infobars http://localhost:8080/
```

Aktualisieren auf eine neue Version:

```bash
cd /opt/vereinskasse && git pull && sudo systemctl restart vereinskasse
```

**Sicherheit:** Die Verwaltung ist nur durch PIN geschützt. Den Rechner deshalb nur im Vereins-WLAN betreiben und nicht ins Internet freigeben.

## Dateien

- `server.py`: Webserver und Schnittstelle (API)
- `db.py`: Datenbankschema, Migrationen, Hashkette, Backups
- `static/kasse.*`: Kassenoberfläche
- `static/admin.*`, `static/admin-erweiterungen.js`: Verwaltung
- `static/design.js`: Vereinsfarbe und Wappen für Kasse und Verwaltung
- `qr.py`: QR-Code-Erzeuger für den PayPal-Link (ohne Fremdbibliotheken)
- `daten/`: Datenbank, PIN-Schlüssel, Logo und Sicherungen (wird automatisch angelegt, gehört **nicht** ins Repository)
