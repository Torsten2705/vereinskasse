# Handoff – Vereinskasse

Stand: 06.12.2026 · Repository: https://github.com/Torsten2705/vereinskasse (öffentlich, Branch `main`)

Diese Datei ist der Einstieg für die nächste Arbeitssitzung (Mensch oder Claude). Zuerst diese Datei lesen, dann `README.md`.

## Aktueller Stand (06.12.2026)

- **Code:** PayPal ist eingebaut (siehe Entscheidungen). Alles bis auf den letzten Handoff-Commit ist auf GitHub, wenn der Nutzer dem Push zugestimmt hat (`git status` prüfen).
  Per API-Test und im Browser geprüft, **nicht** mit echter Hardware (Scanner, Chip-Leser, Bondrucker, Etiketten).
- **Billardtisch-Zeitabrechnung:** vom Nutzer bewusst zurückgestellt.
- **Präsentation für den Vorstand:** Folien-Artifact https://claude.ai/artifact/Rk9uBBFLZDYLnt53b6WvVy, **21 Folien**
  (u. a. „Die Vorteile auf einen Blick“, „Bar oder per PayPal“, „So erfüllt die Kasse die GoBD“ als Tabelle mit offenen Punkten),
  Full-HD-Bildschirmfotos, Sprechernotizen. Privat, bis der Nutzer sie über *Teilen* freigibt.
  Offene Platzhalter: `[€__]`, `[__]`, `[__] %` (PayPal-Gebühr), `[Datum]` auf „Technik und Kosten“ und „Nächste Schritte“.
- **Erklärvideo:** 4:19 min, Full HD, Stimme Anna (macOS-Systemstimme), Untertitel, Tipp-Animationen, leise Musik.
  Teile: Vorteile → Am Tresen → Bezahlen (bar/PayPal) → Vorstand & Kassenwart → Finanzamt & Steuern (inkl. TSE-Hinweis).
  Neu erzeugen: `werkzeuge/video/LIESMICH.md`. Der PayPal-QR im Video ist ein markierter Beispiel-Code ohne Konto.
- **Dateien beim Nutzer:** `~/Desktop/Claude Sitzungen/` enthält diese Datei als Kopie, die PDF der Präsentation (21 Seiten),
  `Vereinskasse PBC – Erklärvideo (Full HD).mp4` (~81 MB), `… (klein, zum Verschicken).mp4` (~23 MB, 720p) und das Logo.
- **Nächster sinnvoller Schritt:** Vorstand entscheidet (TSE, Budget, Preise/Altersgrenzen, Rollen, Abrechnung/Limit, Start,
  PayPal-Konto). Danach: **Verfahrensdokumentation** erstellen (GoBD-Pflicht, noch offen), Hardware beschaffen, Raspberry Pi einrichten.

## Worum es geht

Abrechnungs-App für einen Verein. Mitglieder melden sich am Tresen per Chip (RFID) oder 4-stelliger PIN an,
scannen Getränke und Speisen per Barcode und buchen sie auf ihren **Deckel**. Bezahlt wird später bar und
von einem Vorstand bestätigt. Dazu gehören Lagerbestand, Berichte und Exporte für Kassenwart und Finanzamt (GoBD).

## Technik in Kürze

- **Python 3.9+, nur Standardbibliothek**, kein pip. Webserver `http.server` + SQLite. Ziel: Raspberry Pi oder Mini-PC mit Touchscreen.
- `server.py`: Router (`@route`), alle API-Endpunkte (`/api/kasse/*`, `/api/admin/*`), statische Dateien.
- `db.py`: Schema und Migrationen (in `conn()`), Hashkette, PIN-HMAC, Gastzugänge, Backups, Demo-Daten.
- `static/kasse.*`: Kassenoberfläche (Touch, hell im Vereinsdesign). `static/admin.*`: Verwaltung. `static/design.js`: Vereinsfarbe und Wappen für beide.
- `static/admin-erweiterungen.js`: wird nach `admin.js` geladen und hängt sich an dessen `SEITEN`/Hilfsfunktionen: Barkasse, Statistik, Vereinskonten, Gutschrift, Startgeld, Etiketten (EAN-13-SVG), Einstellungen für Limit/Beleg/Sicherung/E-Mail/PayPal.
- `qr.py`: eigener QR-Code-Erzeuger (Byte-Modus, Stufe M, Version 1–10), geprüft mit der macOS-QR-Erkennung (CIDetector).
- `tests/test_paypal.py`: API-Test des PayPal-Ablaufs gegen eine laufende Demo (`--demo --port 8099`).
- `werkzeuge/video/`: Erzeugung des Erklärvideos (siehe LIESMICH.md).
- `db.py` → `_migrieren()`: Tabellen, deren Definition in `SCHEMA` sich geändert hat (mitglieder, artikel, journal, kassenabschluss), werden beim Start neu aufgebaut (Daten und Hashkette bleiben). Neue Spalten/CHECKs also einfach in `SCHEMA` eintragen.
- Start: `python3 server.py [--demo] [--port 8080]`. Die Datenbank liegt in `daten/vereinskasse.db` (Pfad per Umgebungsvariable `VEREINSKASSE_DB` änderbar).
- `daten/` ist per `.gitignore` ausgeschlossen (DB, `pin.key`, Backups). **Niemals einchecken.**
- Scanner und Chip-Leser arbeiten als USB-Tastatur (HID): Code + Enter. Die Kasse fängt das global per `keydown` ab.

## Wichtige Entscheidungen (mit dem Nutzer abgestimmt)

| Thema | Entscheidung |
|---|---|
| Plattform | Web-App auf Mini-PC/Raspberry Pi, Verwaltung im Browser |
| Bezahlmodell | **Deckel** pro Mitglied, später bezahlen |
| Zahlarten | Bar (Vorstand bestätigt) und **PayPal per QR-Code** an der Kasse. Überweisung zusätzlich manuell in der Verwaltung |
| PayPal | QR-Code mit `paypal.me/<Name>/<Betrag>EUR`, lokal erzeugt. Mitglied tippt „Ich habe bezahlt“ → `paypal_meldungen` (offen). **Standard: Gutschrift erst nach Bestätigung durch Vorstand** (Nutzer hat die Frage offen gelassen, daher die vorsichtige Variante); Einstellung `paypal_sofort=1` bucht sofort mit Prüfliste. `paypal_me` leer = Knopf ausgeblendet (Verein hat noch **kein** PayPal-Konto); `BEISPIEL…` = Vorführmodus ohne echtes Konto |
| Anmeldung Kasse | Chip **oder nur PIN** (ohne Mitgliedsnummer, das wissen die meisten nicht) |
| PIN | 4 Ziffern, selbst gewählt, **global eindeutig**, nur der Admin kann zurücksetzen (Einmal-PIN). Gespeichert als HMAC mit Schlüssel in `daten/pin.key` |
| PIN-Schutz | Gerätweite Sperre: 5 Fehlversuche in 10 Min. → PIN-Login 2 Min. gesperrt (Chip geht weiter). Eine abgelehnte „PIN schon vergeben“ zählt als Fehlversuch |
| Auto-Abmeldung | **20 s** (einstellbar). Gefüllter Warenkorb wird bei Timeout **gebucht** (Ware ist ja entnommen) |
| Bezahlung Mitglied | Bestätigung durch Vorstand/Admin, Vier-Augen-Prinzip (nicht die eigene Zahlung) |
| Gäste | **Vereinsgäste**, nicht Gäste eines Mitglieds. Admin legt einen Vorrat an (z. B. 30 Stück mit fester PIN). **Jedes Mitglied** kann an der Kasse einen Zugang ausgeben (nur protokolliert, keine Haftung). Nicht ausgegebene Zugänge können sich nicht anmelden |
| Bezahlung Gast | Auch **ohne Vorstand**: Jedes Mitglied darf bestätigen → Zahlung bekommt „Prüfung offen“, der Vorstand hakt sie in der Übersicht ab. Bei Saldo 0 wird der Gastzugang automatisch beendet und bekommt eine neue PIN |
| Verzehr-Übersicht | Kasse → Mein Konto: „Seit letzter Abrechnung“ (seit der Deckel zuletzt 0 war, auch über mehrere Monate), Monat, Vormonat, 3 Monate, Jahr |
| Kassenblatt | Druckbar: Bareinnahmen je Tag mit Beleg-Nr., laufender Bestand, Ausgaben-Leerzeilen, Unterschriften |
| Lager | Automatisch bei Verkauf/Storno. „Wareneingang scannen“ (+6/+12/+24, unbekannter Barcode → neuer Artikel), Inventur, Schwund |
| Deckel-Limit | Standard 50 € (Einstellung `deckel_limit_euro`, 0 = aus), je Mitglied überschreibbar (`deckel_limit_cent`, 0 = kein Limit). Vereinskonten haben nie ein Limit |
| Jugendschutz | Artikel `altersgrenze` 0/16/18. Greift nur, wenn das Geburtsdatum eingetragen ist (unbekannt = erlaubt). Geprüft beim Scannen und beim Buchen |
| Runde ausgeben | Multipliziert die Mengen im Warenkorb mit N Personen, alles auf den eigenen Deckel, Notiz „Runde für N Personen“ |
| Bewirtung | Vereinskonten = Mitglieder mit `rolle='konto'` (V001 „Bewirtung“ wird automatisch angelegt). Nur Vorstand/Admin buchen an der Kasse darauf. Zählen **nicht** als Umsatz (`UMSATZ`-Bedingung in server.py), eigener Abschnitt im Bericht |
| Gutschrift | Zwei Journalzeilen `typ='gutschrift'` mit gleicher Bon-Nr.: Mitglied −X, Vereinskonto +X. Storno storniert beide. Vier-Augen gilt |
| Startgeld | `typ='startgeld'` je Teilnehmer, ohne MwSt, eigener Abschnitt im Bericht |
| Barkasse | Tabelle `barkasse` (ausgabe/einlage/entnahme/storno, Betrag = Wirkung auf den Bestand). Soll-Bestand = letzter Tagesabschluss + Barzahlungen + Barkasse **seit den im Abschluss gespeicherten IDs** (`journal_bis_id`, `barkasse_bis_id`, nicht per Uhrzeit) |
| Tagesabschluss | Zählung nach Stückelung, Differenz braucht Erklärung, unveränderbar |
| Beleg | Einstellung `beleg_modus` aus/frage/immer. Druck per `window.print()` mit 80-mm-Druck-CSS, im Kiosk mit `--kiosk-printing` ohne Dialog |
| E-Mail | Kontoauszug als Text-Mail über SMTP (`smtplib`), Passwort wird nie an die Oberfläche zurückgegeben. Automatisch am 1. des Monats, wenn `mail_automatisch=1` |
| Sicherung extern | `backup_ziel` (USB/Netzlaufwerk), stündlich kopiert, Warnung in der Übersicht nach 2 Tagen ohne Erfolg |
| DSGVO | Austritt löscht Chip/PIN/E-Mail/Geburtsdatum, Name und Buchungen bleiben (Aufbewahrung 10 Jahre). Auskunft als JSON |
| Etiketten | Interne Barcodes `20` + 10-stellige Artikel-ID + Prüfziffer (EAN-13), Druck A4 3 × 8 |
| Rechte | Admin: alles. Vorstand: Zahlungen, Artikel/Lager, Berichte, Storno, Gastzahlungen prüfen. Mitglieder/PIN-Reset/Einstellungen/Backup **nur Admin** |

## Design (Vereinsdesign PBC Gelnhausen)

- Der Verein ist der **PBC Gelnhausen e.V.** (Pool-Billard-Club). Vereinsfarben: Blau **#386FB1** und Weiß. Das Wappen ist ein blaues Schild mit Löwe, Lorbeer, Sternen und 8er-Kugel.
- Kasse ist **hell** (weiße Karten auf hellblauem Grund). Startbildschirm und Kopfleisten in dunklem Vereinsblau mit diagonaler Trikot-Schärpe. Titel in Großbuchstaben mit schmaler Schrift. Bewusst **nicht** im früheren dunkel-grünen Standard-Look.
- `static/design.js` (für Kasse und Verwaltung) setzt `--verein` aus der Einstellung `vereinsfarbe` und füllt alle `[data-wappen]`-Platzhalter mit dem Logo. Ohne Logo zeichnet es ein Ersatz-Wappen mit Initialen. Abstufungen per CSS `color-mix()`.
- Das Logo lädt der Admin unter Einstellungen → Vereinsdesign hoch (PNG/JPG/WebP, max. 2 MB, **kein SVG** wegen möglicher Skripte). Es liegt als `daten/logo.png` und ist damit **nicht im öffentlichen Repo**. Ausgeliefert wird es unter `/logo`.
- Das Logo stammt vom CueScore-Profil des Vereins. Der weiße Sechseck-Rand von CueScore gehört **nicht** zum Logo (Hinweis des Nutzers) und wurde entfernt (Hintergrund transparent gemacht und zugeschnitten). Auf dem echten System muss das Logo einmal in den Einstellungen hochgeladen werden.

## GoBD / Nachvollziehbarkeit

- `journal`, `lagerbewegungen`, `protokoll`, `zahlung_pruefung` sind **append-only** (SQLite-Trigger blockieren UPDATE/DELETE).
- Korrektur nur per Storno-Gegenbuchung mit Begründung.
- `journal` und `protokoll` sind per SHA-256-Hashkette verkettet. Prüfung unter Verwaltung → Berichte → „Unveränderbarkeit prüfen“.
- Beträge in Cent (int). Preis und MwSt werden zum Buchungszeitpunkt in die Buchung kopiert.
- ⚠️ **Offen und wichtig:** Kassensicherungsverordnung (§ 146a AO, TSE) ist **nicht** umgesetzt. Der Nutzer soll das mit dem Steuerberater klären. Die Hashkette ersetzt keine zertifizierte TSE. Falls eine TSE nötig ist: Cloud-TSE anbinden (z. B. fiskaly).

## Datenmodell (Kurzfassung)

- `mitglieder`: rolle ∈ mitglied/gast/vorstand/admin/konto, `chip_uid`, `pin_hash` (HMAC, UNIQUE), `pin_temporaer`, `gast_pin` (Klartext, nur bei Gästen), `ausgegeben_von`/`ausgegeben_am` (Gäste), `geburtsdatum`, `email`, `deckel_limit_cent`, `ausgetreten_am`
- `artikel`: Preis Mitglied/Gast in Cent, `mwst_satz`, `bestand`, `mindestbestand`, `schnelltaste`, `altersgrenze`
- `journal`: typ ∈ verkauf/storno/zahlung/zahlung_storno/gutschrift/startgeld. `betrag_cent` > 0 = Forderung, < 0 = Zahlung/Gutschrift. Saldo = SUM(betrag_cent). Umsatz = verkauf/storno **mit** `artikel_id`, ohne Vereinskonten
- `barkasse`, `kassenabschluss` (mit `journal_bis_id`/`barkasse_bis_id`), `lagerbewegungen`, `protokoll`, `zahlung_pruefung`, `paypal_meldungen` (offen/bestaetigt/abgelehnt), `einstellungen`

## Testen

- Demo: `VEREINSKASSE_DB=/tmp/test.db python3 server.py --demo --port 8099`
- Demo-Zugänge: 1001 Anna (Admin, Chip 0001234567, PIN 1357) · 1002 Bernd (Vorstand, 0002345678, 2468) · 1003 Clara (Mitglied, 0003456789, 3579, E-Mail clara@example.org) · 1004 Dieter (Mitglied, 0004567890, ohne PIN) · 1005 Emil (16 Jahre, 0005678901, 4826) · Gäste G001–G010 · Vereinskonto V001
- Demo-Barcodes: 4001234567890 Pils (16+), …891 Weizen (16+), …892 Cola, …893 Wasser, …894 Apfelschorle, …895 Chips, …896 Schokoriegel, …897 Kräuterlikör (18+). Die Prüfziffern der Demo-Codes sind ausgedacht und ungültig, echte Artikel haben echte EANs
- E-Mail lokal testen: `python3 -u -m smtpd -n -c DebuggingServer 127.0.0.1:1025` (Python 3.9) und in den Einstellungen Server 127.0.0.1, Port 1025, ohne TLS
- Ein API-Testskript für alle Funktionen gab es am 01.12.2026 (Jugendschutz, Limit, Runde, Bewirtung, Gutschrift, Startgeld, Storno, Barkasse, Abschluss, Etiketten, Statistik, Austritt, Auskunft, Mail, Sicherung). Es lag nur im temporären Ordner, ist also **nicht im Repo**
- Im Browser einen Scan simulieren: `KeyboardEvent("keydown")` je Zeichen + Enter dispatchen. Das „type“ des Browser-Tools löst keine keydown-Events aus.
- Die PIN-Sperre liegt im Speicher: Ein Server-Neustart setzt sie zurück (praktisch beim Testen).
- Es gibt noch **keine automatisierten Tests im Repo**. Bisher wurde manuell per API-Skript und im Browser getestet.

## Offene Punkte / Ideen

1. **TSE/KassenSichV** mit dem Steuerberater klären (siehe oben).
2. **Mit echter Hardware testen** (USB-Barcodescanner, RFID-Leser, welcher Chiptyp: 125 kHz oder MIFARE).
3. PayPal-Anbindung, damit Mitglieder selbst bezahlen können (gewünscht, „später“).
4. Raspberry-Pi-Einrichtung: systemd-Dienst und Chromium im Kiosk-Modus (Anleitung in der README, noch nicht praktisch erprobt).
5. Ggf. Gastname beim Ausgeben erfassen (bisher nur „Gast 01“ …).
6. Automatisierte Tests ins Repo aufnehmen (die API-Testskripte lagen nur in einem temporären Ordner).
7. Die Verwaltung ist nur per PIN geschützt, also **nicht ins Internet freigeben**. Für Fernzugriff später VPN oder HTTPS mit stärkerer Anmeldung.
8. Billardtisch-Zeitabrechnung: vom Nutzer **vorerst zurückgestellt** (01.12.2026).
9. Bondrucker und Etikettendruck mit echter Hardware testen. Die Druckränder hängen vom Drucker ab.
10. Steuerliche Behandlung von Bewirtung, Freigetränken und Startgeldern mit dem Steuerberater klären.
11. **Verfahrensdokumentation** nach GoBD erstellen (Beschreibung von System, Abläufen, Rollen, Sicherung). In der Präsentation als offen markiert.
12. PayPal: Vereinskonto (am besten Geschäftskonto) anlegen, Name in den Einstellungen eintragen, Gebühren klären; entscheiden, ob „sofort gutschreiben“.

## Arbeitsweise mit dem Nutzer

- Kommunikation auf **Deutsch**, Oberfläche und Code-Bezeichner auf Deutsch.
- Der Nutzer gibt Anforderungen oft während der Arbeit nach. Einordnen, kurz bestätigen, mit einbauen.
- Rückfragen nur bei echten Entscheidungen (z. B. Haftung, Sichtbarkeit), sonst vernünftigen Standard wählen und nennen.
