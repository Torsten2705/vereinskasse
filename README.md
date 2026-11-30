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

- **Kasse**
- Anmeldung per Chip, ersatzweise **nur mit der 4-stelligen PIN** (ohne Mitgliedsnummer)
- Jede PIN ist eindeutig. Mitglieder legen ihre PIN selbst fest (bei der ersten Chip-Anmeldung) und können sie ändern. Zurücksetzen kann nur der Admin (es gibt dann eine Einmal-PIN).
- Schutz gegen Ausprobieren: Nach 5 falschen PINs innerhalb von 10 Minuten ist die PIN-Anmeldung am Gerät 2 Minuten gesperrt. Die Anmeldung per Chip funktioniert weiter. Beide Werte sind einstellbar.
- Artikel per Barcode scannen, Artikel ohne Barcode (Bratwurst, Kaffee …) über Schnelltasten
- Schalter „Für einen Gast“: berechnet den Gastpreis auf den Deckel des Mitglieds
- **Vereinsgäste:** Jedes Mitglied kann über „Gast-PIN ausgeben“ einen freien Gastzugang ausgeben und bekommt die PIN angezeigt. Der Gast bucht damit auf seinen eigenen Gast-Deckel zum Gastpreis. Gäste sind Gäste des Vereins: Das ausgebende Mitglied wird nur zur Nachvollziehbarkeit gespeichert und haftet nicht.
- **Gäste bezahlen auch ohne Vorstand:** Bei Gästen darf jedes Vereinsmitglied die Barzahlung mit Chip oder PIN bestätigen (nicht der Gast selbst). Solche Zahlungen erscheinen in der Verwaltung als „bitte prüfen“, bis ein Vorstand sie abhakt. Ist der Gast-Deckel bezahlt, wird der Zugang automatisch beendet und bekommt eine neue PIN.
- **Mein Konto:** Verzehr je Artikel und alle Buchungen nach Tagen, wählbar „Seit letzter Abrechnung“ (auch über mehrere Monate), „Dieser Monat“, „Letzter Monat“, „Letzte 3 Monate“ oder „Dieses Jahr“.
- Chip erneut vorhalten = buchen und abmelden. Ohne Eingabe wird nach 20 s ein gefüllter Warenkorb gebucht und abgemeldet (einstellbar).
- Eigene letzte Buchung innerhalb von 5 Minuten selbst stornieren
- Deckel bar bezahlen (Mitglieder): Ein Vorstandsmitglied bestätigt mit eigenem Chip oder eigener PIN (**Vier-Augen-Prinzip**)

**Verwaltung** (Anmeldung mit Mitgliedsnummer + PIN)
- Mitglieder: anlegen, Chip zuordnen (Feld anklicken und Chip an den Leser halten), Rollen (Mitglied, Vorstand, Admin), PIN-Reset, Zahlung erfassen (bar, Überweisung, PayPal), Kontoauszug für beliebigen Zeitraum drucken
- Gastzugänge: Vorrat anlegen (z. B. 30 Stück, jeder mit eigener PIN), Status (frei / aktiv, ausgegeben durch wen und seit wann), manuell beenden, PIN-Liste drucken
- **Gastzahlungen prüfen:** Von Mitgliedern bestätigte Gastzahlungen stehen in der Übersicht, bis ein Vorstand sie abhakt. Der Prüfvermerk ist unveränderbar und steht auch im Kassenblatt.
- Artikel: Mitglieds- und Gastpreis, MwSt-Satz, Mindestbestand, Schnelltaste
- Lager: Der Bestand wird bei jedem Verkauf und Storno automatisch mitgeführt. **Wareneingang scannen:** Barcode scannen, Menge antippen (+6, +12, +24 …), fertig. Ein unbekannter Barcode öffnet direkt „Neuer Artikel“. Dazu Inventur (Differenz oder Schwund/Bruch) und alle Lagerbewegungen.
- Warnung bei Mindestbestand in der Übersicht
- Buchungsjournal mit Filtern, Storno nur als Gegenbuchung mit Pflicht-Begründung
- **Kassenblatt** für den Kassenwart (druckbar bzw. als PDF): Anfangsbestand, Bareinnahmen je Tag mit Belegnummer, Mitglied und bestätigendem Vorstand, laufender Kassenbestand, freie Zeilen für Ausgaben, Soll/Ist-Abgleich und Unterschriftsfelder
- Kassenbericht (Umsatz nach Steuersatz, Zahlungseingänge, Umsatz je Artikel, offene Deckel, Lager)
- CSV-Export für Kassenwart/Steuerberater (Journal, Umsatz je Artikel, offene Deckel, Lagerbewegungen, Änderungsprotokoll)
- Änderungsprotokoll für Preise, Mitglieder, PINs, Gastzugänge und Einstellungen

## Nachvollziehbarkeit (GoBD)

- **Unveränderbar:** Buchungen, Lagerbewegungen und das Protokoll können per Datenbank-Trigger weder geändert noch gelöscht werden. Korrekturen gibt es nur als Storno-Gegenbuchung.
- **Manipulationserkennung:** Jede Buchung und jeder Protokolleintrag ist per SHA-256-Hashkette mit dem vorherigen verkettet. Unter *Berichte → Unveränderbarkeit prüfen* wird die Kette kontrolliert.
- Jede Buchung speichert Zeitpunkt, Mitglied, Artikelname, Preis und MwSt-Satz zum Buchungszeitpunkt sowie wer erfasst und wer bestätigt hat.
- **Backups:** Die Datenbank wird täglich automatisch nach `daten/backups/` gesichert, zusammen mit `pin.key` (Schlüssel für die PINs, ohne ihn funktionieren die PINs nach einer Wiederherstellung nicht). Admins können zusätzlich ein Backup herunterladen. **Bitte regelmäßig extern sichern** (USB-Stick, Cloud), denn die Aufbewahrungsfrist beträgt 10 Jahre.

> ⚠️ **Wichtig – bitte mit dem Steuerberater klären:** Elektronische Kassensysteme unterliegen in Deutschland ggf. der
> **Kassensicherungsverordnung (§ 146a AO)**: zertifizierte technische Sicherheitseinrichtung (TSE), Meldung beim
> Finanzamt und Belegausgabepflicht. Ob und wie das für euren Verein gilt (z. B. Zweckbetrieb oder wirtschaftlicher
> Geschäftsbetrieb, Umsatzgrenzen, Abrechnung über Mitgliederkonten statt Barverkauf), kann ich nicht verbindlich beurteilen.
> Die Hashkette ersetzt **keine** zertifizierte TSE. Falls eine TSE nötig ist, lässt sich eine Cloud-TSE (z. B. fiskaly, Deutsche Fiskal)
> später anbinden.

## Hardware

- **Rechner:** Raspberry Pi 4/5 oder ein beliebiger Mini-PC mit Touchscreen (ab 10")
- **Barcodescanner:** jeder USB-Scanner im Tastatur-Modus (HID) mit Enter als Abschluss (Standard bei fast allen Geräten)
- **Chip-Leser:** USB-RFID-Leser im Tastatur-Modus (125 kHz EM4100 oder 13,56 MHz MIFARE, passend zu euren Chips), Ausgabe mit Enter
- Kein Treiber nötig: Beide Geräte „tippen“ den Code einfach ein.

## Einrichtung auf dem Raspberry Pi

```bash
sudo mkdir -p /opt/vereinskasse && sudo chown $USER /opt/vereinskasse
cp -r * /opt/vereinskasse/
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

Kiosk-Modus für den Touchscreen (Autostart des Desktops):

```bash
chromium-browser --kiosk --noerrdialogs --disable-infobars http://localhost:8080/
```

**Sicherheit:** Die Verwaltung ist nur durch PIN geschützt. Den Rechner deshalb nur im Vereins-WLAN betreiben und nicht ins Internet freigeben.

## Dateien

- `server.py`: Webserver und Schnittstelle (API)
- `db.py`: Datenbankschema, Hashkette, Backups
- `static/kasse.*`: Kassenoberfläche
- `static/admin.*`: Verwaltung
- `daten/vereinskasse.db`: die Datenbank (wird automatisch angelegt)
