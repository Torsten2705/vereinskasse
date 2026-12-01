# Handoff – Vereinskasse

Stand: 30.11.2026 · Repository: https://github.com/Torsten2705/vereinskasse (öffentlich, Branch `main`)

Diese Datei ist der Einstieg für die nächste Arbeitssitzung (Mensch oder Claude). Zuerst diese Datei lesen, dann `README.md`.

## Worum es geht

Abrechnungs-App für einen Verein. Mitglieder melden sich am Tresen per Chip (RFID) oder 4-stelliger PIN an,
scannen Getränke und Speisen per Barcode und buchen sie auf ihren **Deckel**. Bezahlt wird später bar und
von einem Vorstand bestätigt. Dazu gehören Lagerbestand, Berichte und Exporte für Kassenwart und Finanzamt (GoBD).

## Technik in Kürze

- **Python 3.9+, nur Standardbibliothek**, kein pip. Webserver `http.server` + SQLite. Ziel: Raspberry Pi oder Mini-PC mit Touchscreen.
- `server.py`: Router (`@route`), alle API-Endpunkte (`/api/kasse/*`, `/api/admin/*`), statische Dateien.
- `db.py`: Schema und Migrationen (in `conn()`), Hashkette, PIN-HMAC, Gastzugänge, Backups, Demo-Daten.
- `static/kasse.*`: Kassenoberfläche (Touch, hell im Vereinsdesign). `static/admin.*`: Verwaltung. `static/design.js`: Vereinsfarbe und Wappen für beide.
- Start: `python3 server.py [--demo] [--port 8080]`. Die Datenbank liegt in `daten/vereinskasse.db` (Pfad per Umgebungsvariable `VEREINSKASSE_DB` änderbar).
- `daten/` ist per `.gitignore` ausgeschlossen (DB, `pin.key`, Backups). **Niemals einchecken.**
- Scanner und Chip-Leser arbeiten als USB-Tastatur (HID): Code + Enter. Die Kasse fängt das global per `keydown` ab.

## Wichtige Entscheidungen (mit dem Nutzer abgestimmt)

| Thema | Entscheidung |
|---|---|
| Plattform | Web-App auf Mini-PC/Raspberry Pi, Verwaltung im Browser |
| Bezahlmodell | **Deckel** pro Mitglied, später bezahlen |
| Zahlarten | Bar (Hauptfall). Überweisung und PayPal nur als manuelle Erfassung in der Verwaltung. Echte PayPal-Anbindung **später** |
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

- `mitglieder`: rolle ∈ mitglied/gast/vorstand/admin, `chip_uid`, `pin_hash` (HMAC, UNIQUE), `pin_temporaer`, `gast_pin` (Klartext, nur bei Gästen), `ausgegeben_von`/`ausgegeben_am` (Gäste)
- `artikel`: Preis Mitglied/Gast in Cent, `mwst_satz`, `bestand`, `mindestbestand`, `schnelltaste`
- `journal`: typ ∈ verkauf/storno/zahlung/zahlung_storno. `betrag_cent` > 0 = Forderung, < 0 = Zahlung. Saldo = SUM(betrag_cent)
- `lagerbewegungen`, `protokoll`, `zahlung_pruefung`, `einstellungen`

## Testen

- Demo: `VEREINSKASSE_DB=/tmp/test.db python3 server.py --demo --port 8099`
- Demo-Zugänge: 1001 Anna (Admin, Chip 0001234567, PIN 1357) · 1002 Bernd (Vorstand, 0002345678, 2468) · 1003 Clara (Mitglied, 0003456789, 3579) · 1004 Dieter (Mitglied, 0004567890, ohne PIN) · Gäste G001–G010 (PINs in der Verwaltung)
- Demo-Barcodes: 4001234567890 Pils, …891 Weizen, …892 Cola, …893 Wasser, …894 Apfelschorle, …895 Chips, …896 Schokoriegel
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
8. Kein Ausgaben-Modul (Barkasse-Ausgaben werden im Kassenblatt handschriftlich eingetragen).

## Arbeitsweise mit dem Nutzer

- Kommunikation auf **Deutsch**, Oberfläche und Code-Bezeichner auf Deutsch.
- Der Nutzer gibt Anforderungen oft während der Arbeit nach. Einordnen, kurz bestätigen, mit einbauen.
- Rückfragen nur bei echten Entscheidungen (z. B. Haftung, Sichtbarkeit), sonst vernünftigen Standard wählen und nennen.
