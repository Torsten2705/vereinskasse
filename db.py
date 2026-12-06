"""Datenbank der Vereinskasse (SQLite, nur Python-Standardbibliothek).

Grundsätze für die Nachvollziehbarkeit (GoBD):
- Buchungen (Journal), Lagerbewegungen und das Änderungsprotokoll sind
  "append-only": SQLite-Trigger verbieten UPDATE und DELETE.
- Korrekturen erfolgen ausschließlich über Gegenbuchungen (Storno).
- Journal und Protokoll sind jeweils über eine SHA-256-Hashkette verkettet,
  so dass nachträgliche Manipulationen erkennbar sind.
- Beträge werden in Cent (Ganzzahl) gespeichert.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import threading
from datetime import datetime

DB_PFAD = os.environ.get("VEREINSKASSE_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "daten", "vereinskasse.db"))

LOCK = threading.RLock()
_conn = None

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS mitglieder (
    id              INTEGER PRIMARY KEY,
    mitgliedsnr     TEXT NOT NULL UNIQUE,
    vorname         TEXT NOT NULL,
    nachname        TEXT NOT NULL,
    chip_uid        TEXT UNIQUE,
    pin_hash        TEXT,
    pin_salt        TEXT,
    pin_temporaer   INTEGER NOT NULL DEFAULT 0,   -- 1 = vom Admin vergebene Einmal-PIN, muss geändert werden
    rolle           TEXT NOT NULL DEFAULT 'mitglied'
                    CHECK (rolle IN ('mitglied','gast','vorstand','admin','konto')),  -- konto = Vereinskonto (Bewirtung)
    aktiv           INTEGER NOT NULL DEFAULT 1,
    fehlversuche    INTEGER NOT NULL DEFAULT 0,
    gesperrt_bis    TEXT,
    erstellt_am     TEXT NOT NULL,
    gast_pin        TEXT,
    ausgegeben_von  INTEGER REFERENCES mitglieder(id),
    ausgegeben_am   TEXT,
    geburtsdatum    TEXT,                 -- für den Jugendschutz (JJJJ-MM-TT)
    email           TEXT,                 -- für den Kontoauszug per E-Mail
    deckel_limit_cent INTEGER,            -- eigenes Deckel-Limit; NULL = Vereinsstandard
    ausgetreten_am  TEXT                  -- Austritt: persönliche Daten gelöscht (DSGVO)
);

CREATE TABLE IF NOT EXISTS artikel (
    id                  INTEGER PRIMARY KEY,
    name                TEXT NOT NULL,
    barcode             TEXT UNIQUE,
    kategorie           TEXT NOT NULL DEFAULT 'Getränke',
    preis_mitglied_cent INTEGER NOT NULL CHECK (preis_mitglied_cent >= 0),
    preis_gast_cent     INTEGER NOT NULL CHECK (preis_gast_cent >= 0),
    mwst_satz           REAL NOT NULL DEFAULT 19.0,
    bestand             INTEGER NOT NULL DEFAULT 0,
    mindestbestand      INTEGER NOT NULL DEFAULT 0,
    schnelltaste        INTEGER NOT NULL DEFAULT 0,
    aktiv               INTEGER NOT NULL DEFAULT 1,
    altersgrenze        INTEGER NOT NULL DEFAULT 0   -- 0, 16 (Bier/Wein) oder 18 (Spirituosen)
);

-- Finanzjournal: Verkäufe, Stornos und Zahlungen.
-- betrag_cent > 0 erhöht den Deckel (Forderung), < 0 verringert ihn.
CREATE TABLE IF NOT EXISTS journal (
    id                INTEGER PRIMARY KEY,
    zeit              TEXT NOT NULL,
    typ               TEXT NOT NULL CHECK (typ IN ('verkauf','storno','zahlung','zahlung_storno','gutschrift','startgeld')),
    bon_nr            TEXT,
    mitglied_id       INTEGER NOT NULL REFERENCES mitglieder(id),
    artikel_id        INTEGER REFERENCES artikel(id),
    artikelname       TEXT,
    menge             INTEGER,
    einzelpreis_cent  INTEGER,
    gastpreis         INTEGER NOT NULL DEFAULT 0,
    mwst_satz         REAL,
    betrag_cent       INTEGER NOT NULL,
    zahlart           TEXT,
    bestaetigt_von    INTEGER REFERENCES mitglieder(id),
    erfasst_von       INTEGER REFERENCES mitglieder(id),
    bezug_id          INTEGER REFERENCES journal(id),
    notiz             TEXT,
    prev_hash         TEXT NOT NULL,
    hash              TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_journal_mitglied ON journal(mitglied_id);
CREATE INDEX IF NOT EXISTS idx_journal_zeit ON journal(zeit);

CREATE TABLE IF NOT EXISTS lagerbewegungen (
    id                 INTEGER PRIMARY KEY,
    zeit               TEXT NOT NULL,
    artikel_id         INTEGER NOT NULL REFERENCES artikel(id),
    menge              INTEGER NOT NULL,
    typ                TEXT NOT NULL CHECK (typ IN ('wareneingang','verkauf','storno','inventur','schwund')),
    bestand_nachher    INTEGER NOT NULL,
    einkaufspreis_cent INTEGER,
    benutzer_id        INTEGER REFERENCES mitglieder(id),
    journal_id         INTEGER REFERENCES journal(id),
    notiz              TEXT
);
CREATE INDEX IF NOT EXISTS idx_lager_artikel ON lagerbewegungen(artikel_id);

-- Änderungsprotokoll für Stammdaten (Preise, Mitglieder, PIN-Resets, ...)
CREATE TABLE IF NOT EXISTS protokoll (
    id          INTEGER PRIMARY KEY,
    zeit        TEXT NOT NULL,
    benutzer_id INTEGER REFERENCES mitglieder(id),
    aktion      TEXT NOT NULL,
    details     TEXT NOT NULL,
    prev_hash   TEXT NOT NULL,
    hash        TEXT NOT NULL
);

-- Prüfvermerk des Vorstands für Gastzahlungen, die ein einfaches Mitglied bestätigt hat
CREATE TABLE IF NOT EXISTS zahlung_pruefung (
    journal_id  INTEGER PRIMARY KEY REFERENCES journal(id),
    geprueft_von INTEGER NOT NULL REFERENCES mitglieder(id),
    geprueft_am TEXT NOT NULL,
    notiz       TEXT
);
CREATE TRIGGER IF NOT EXISTS pruefung_kein_update BEFORE UPDATE ON zahlung_pruefung
BEGIN SELECT RAISE(ABORT, 'Prüfvermerke sind unveränderbar.'); END;
CREATE TRIGGER IF NOT EXISTS pruefung_kein_delete BEFORE DELETE ON zahlung_pruefung
BEGIN SELECT RAISE(ABORT, 'Prüfvermerke sind unveränderbar.'); END;

-- Barkasse: Ausgaben, Einlagen (z. B. Wechselgeld) und Entnahmen (z. B. Einzahlung auf die Bank).
-- Korrektur nur per Storno-Zeile (typ 'storno' mit bezug_id).
CREATE TABLE IF NOT EXISTS barkasse (
    id           INTEGER PRIMARY KEY,
    zeit         TEXT NOT NULL,
    datum        TEXT NOT NULL,
    typ          TEXT NOT NULL CHECK (typ IN ('ausgabe','einlage','entnahme','storno')),
    betrag_cent  INTEGER NOT NULL,        -- Wirkung auf den Kassenbestand: Einlage +, Ausgabe/Entnahme -
    zweck        TEXT NOT NULL,
    empfaenger   TEXT,
    beleg_nr     TEXT,
    erfasst_von  INTEGER REFERENCES mitglieder(id),
    bezug_id     INTEGER REFERENCES barkasse(id)
);
CREATE TRIGGER IF NOT EXISTS barkasse_kein_update BEFORE UPDATE ON barkasse
BEGIN SELECT RAISE(ABORT, 'Barkasse ist unveränderbar. Bitte Storno buchen.'); END;
CREATE TRIGGER IF NOT EXISTS barkasse_kein_delete BEFORE DELETE ON barkasse
BEGIN SELECT RAISE(ABORT, 'Barkasse ist unveränderbar. Bitte Storno buchen.'); END;

-- Tagesabschluss: gezähltes Bargeld gegen den Soll-Bestand laut System
CREATE TABLE IF NOT EXISTS kassenabschluss (
    id           INTEGER PRIMARY KEY,
    zeit         TEXT NOT NULL,
    soll_cent    INTEGER NOT NULL,
    ist_cent     INTEGER NOT NULL,
    differenz_cent INTEGER NOT NULL,
    zaehlung     TEXT,                    -- JSON: Stückelung
    notiz        TEXT,
    erstellt_von INTEGER REFERENCES mitglieder(id),
    journal_bis_id  INTEGER NOT NULL DEFAULT 0,   -- letzte berücksichtigte Journal-Buchung
    barkasse_bis_id INTEGER NOT NULL DEFAULT 0    -- letzter berücksichtigter Barkassen-Eintrag
);
CREATE TRIGGER IF NOT EXISTS abschluss_kein_update BEFORE UPDATE ON kassenabschluss
BEGIN SELECT RAISE(ABORT, 'Kassenabschlüsse sind unveränderbar.'); END;
CREATE TRIGGER IF NOT EXISTS abschluss_kein_delete BEFORE DELETE ON kassenabschluss
BEGIN SELECT RAISE(ABORT, 'Kassenabschlüsse sind unveränderbar.'); END;

-- PayPal: vom Mitglied an der Kasse gemeldete Zahlungen, die der Vorstand im PayPal-Konto prüft
CREATE TABLE IF NOT EXISTS paypal_meldungen (
    id             INTEGER PRIMARY KEY,
    zeit           TEXT NOT NULL,
    mitglied_id    INTEGER NOT NULL REFERENCES mitglieder(id),
    betrag_cent    INTEGER NOT NULL CHECK (betrag_cent > 0),
    status         TEXT NOT NULL DEFAULT 'offen' CHECK (status IN ('offen','bestaetigt','abgelehnt')),
    bearbeitet_von INTEGER REFERENCES mitglieder(id),
    bearbeitet_am  TEXT,
    journal_id     INTEGER REFERENCES journal(id),
    notiz          TEXT
);

CREATE TABLE IF NOT EXISTS einstellungen (
    schluessel TEXT PRIMARY KEY,
    wert       TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS journal_kein_update BEFORE UPDATE ON journal
BEGIN SELECT RAISE(ABORT, 'Journal ist unveränderbar (GoBD). Bitte Storno buchen.'); END;
CREATE TRIGGER IF NOT EXISTS journal_kein_delete BEFORE DELETE ON journal
BEGIN SELECT RAISE(ABORT, 'Journal ist unveränderbar (GoBD). Bitte Storno buchen.'); END;
CREATE TRIGGER IF NOT EXISTS lager_kein_update BEFORE UPDATE ON lagerbewegungen
BEGIN SELECT RAISE(ABORT, 'Lagerbewegungen sind unveränderbar.'); END;
CREATE TRIGGER IF NOT EXISTS lager_kein_delete BEFORE DELETE ON lagerbewegungen
BEGIN SELECT RAISE(ABORT, 'Lagerbewegungen sind unveränderbar.'); END;
CREATE TRIGGER IF NOT EXISTS protokoll_kein_update BEFORE UPDATE ON protokoll
BEGIN SELECT RAISE(ABORT, 'Protokoll ist unveränderbar.'); END;
CREATE TRIGGER IF NOT EXISTS protokoll_kein_delete BEFORE DELETE ON protokoll
BEGIN SELECT RAISE(ABORT, 'Protokoll ist unveränderbar.'); END;
"""

STANDARD_EINSTELLUNGEN = {
    "vereinsname": "Mein Verein e.V.",
    "vereinsfarbe": "#386FB1",         # Hauptfarbe des Vereins (Kopfleiste, Knöpfe)
    "storno_minuten_selbst": "5",      # so lange darf ein Mitglied die eigene letzte Buchung stornieren
    "vier_augen_zahlung": "1",         # Vorstand darf eigene Zahlung nicht selbst bestätigen
    "kasse_timeout_sekunden": "20",    # automatische Abmeldung an der Kasse
    "max_pin_fehlversuche": "5",       # falsche PINs an der Kasse (innerhalb von 10 Min.) bis zur Sperre
    "sperre_minuten": "2",             # so lange ist die PIN-Anmeldung danach gesperrt (Chip geht weiter)
    "deckel_limit_euro": "50",         # Höchstbetrag offener Deckel je Mitglied (0 = kein Limit)
    "beleg_modus": "frage",            # Beleg an der Kasse: aus | frage | immer
    "backup_ziel": "",                 # zusätzlicher Sicherungsordner (USB-Stick, Netzlaufwerk)
    "smtp_server": "",
    "smtp_port": "587",
    "smtp_benutzer": "",
    "smtp_passwort": "",
    "smtp_absender": "",
    "smtp_tls": "1",
    "mail_automatisch": "0",           # 1 = Kontoauszug des Vormonats am 1. automatisch versenden
    "paypal_me": "",                   # PayPal.me-Name des Vereins; leer = PayPal an der Kasse ausgeblendet
    "paypal_sofort": "0",              # 1 = gemeldete PayPal-Zahlung sofort gutschreiben (Vorstand prüft danach)
}

# Einstellungen, die nie an die Oberfläche zurückgegeben werden
GEHEIME_EINSTELLUNGEN = {"smtp_passwort"}

# Leicht zu erratende PINs, die weder gewählt noch vergeben werden
TRIVIALE_PINS = {"0000", "1111", "2222", "3333", "4444", "5555", "6666", "7777", "8888", "9999",
                 "1234", "4321", "2345", "3456", "4567", "5678", "6789", "9876", "1212", "1122"}

GENESIS = "0" * 64


def jetzt():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def conn():
    global _conn
    if _conn is None:
        os.makedirs(os.path.dirname(DB_PFAD), exist_ok=True)
        _conn = sqlite3.connect(DB_PFAD, check_same_thread=False, isolation_level=None)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA foreign_keys=ON")
        _conn.executescript(SCHEMA)
        # Migrationen für Datenbanken älterer Versionen: Tabellen, deren Definition sich geändert hat,
        # werden neu aufgebaut (Daten und Hashkette bleiben unverändert erhalten).
        _migrieren(_conn)
        # Alte, gesalzene PIN-Hashes sind mit der PIN-only-Anmeldung nicht nutzbar -> neu festlegen lassen
        _conn.execute("UPDATE mitglieder SET pin_hash=NULL, pin_salt=NULL WHERE pin_salt IS NOT NULL")
        _conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_mitglieder_pin ON mitglieder(pin_hash)")
        for k, v in STANDARD_EINSTELLUNGEN.items():
            _conn.execute("INSERT OR IGNORE INTO einstellungen(schluessel, wert) VALUES (?,?)", (k, v))
        # Es gibt immer mindestens ein Vereinskonto für Bewirtung und Gutschriften
        if not _conn.execute("SELECT 1 FROM mitglieder WHERE rolle='konto'").fetchone():
            _conn.execute("""INSERT INTO mitglieder(mitgliedsnr, vorname, nachname, rolle, erstellt_am)
                             VALUES ('V001', 'Verein', 'Bewirtung', 'konto', ?)""", (jetzt(),))
    return _conn


def _tabellen_def(name):
    return re.search(rf"CREATE TABLE IF NOT EXISTS {name} \(.*?\n\);", SCHEMA, re.S).group(0)


def _migrieren(c):
    neu_bauen = []
    for name in ("mitglieder", "artikel", "journal", "kassenabschluss"):
        ist = c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()[0]
        soll = _tabellen_def(name).replace(f"IF NOT EXISTS {name}", name)
        norm = lambda t: re.sub(r"--[^\n]*|\s+", "", t)
        if norm(ist) != norm(soll):
            neu_bauen.append(name)
    if not neu_bauen:
        return
    c.execute("PRAGMA foreign_keys=OFF")
    c.execute("PRAGMA legacy_alter_table=ON")
    c.execute("BEGIN IMMEDIATE")
    try:
        for name in neu_bauen:
            c.execute(_tabellen_def(name).replace(f"IF NOT EXISTS {name}", f"{name}__neu"))
            alt = [r[1] for r in c.execute(f"PRAGMA table_info({name})")]
            gemeinsam = [r[1] for r in c.execute(f"PRAGMA table_info({name}__neu)") if r[1] in alt]
            spalten = ",".join(gemeinsam)
            c.execute(f"INSERT INTO {name}__neu ({spalten}) SELECT {spalten} FROM {name}")
            c.execute(f"DROP TABLE {name}")
            c.execute(f"ALTER TABLE {name}__neu RENAME TO {name}")
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    finally:
        c.execute("PRAGMA legacy_alter_table=OFF")
        c.execute("PRAGMA foreign_keys=ON")
    c.executescript(SCHEMA)   # Indizes und Trigger wiederherstellen
    fehler = c.execute("PRAGMA foreign_key_check").fetchall()
    if fehler:
        raise RuntimeError(f"Migration: Fremdschlüssel verletzt: {fehler[:3]}")


def q(sql, params=()):
    with LOCK:
        return [dict(r) for r in conn().execute(sql, params).fetchall()]


def q1(sql, params=()):
    with LOCK:
        r = conn().execute(sql, params).fetchone()
        return dict(r) if r else None


def ex(sql, params=()):
    with LOCK:
        return conn().execute(sql, params).lastrowid


class Transaktion:
    """with Transaktion(): ... -> BEGIN IMMEDIATE / COMMIT / ROLLBACK, threadsicher."""

    def __enter__(self):
        LOCK.acquire()
        conn().execute("BEGIN IMMEDIATE")
        return conn()

    def __exit__(self, exc_type, exc, tb):
        try:
            conn().execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            LOCK.release()
        return False


def einstellung(name):
    r = q1("SELECT wert FROM einstellungen WHERE schluessel=?", (name,))
    return r["wert"] if r else STANDARD_EINSTELLUNGEN.get(name)


# ---------------------------------------------------------------- Hashkette

JOURNAL_FELDER = ["zeit", "typ", "bon_nr", "mitglied_id", "artikel_id", "artikelname", "menge",
                  "einzelpreis_cent", "gastpreis", "mwst_satz", "betrag_cent", "zahlart",
                  "bestaetigt_von", "erfasst_von", "bezug_id", "notiz"]
PROTOKOLL_FELDER = ["zeit", "benutzer_id", "aktion", "details"]


def _hash(prev, felder, daten):
    inhalt = json.dumps([daten.get(f) for f in felder], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256((prev + "|" + inhalt).encode("utf-8")).hexdigest()


def journal_buchen(c, **daten):
    """Fügt eine Journalzeile innerhalb einer offenen Transaktion an."""
    daten.setdefault("zeit", jetzt())
    daten.setdefault("gastpreis", 0)
    for f in JOURNAL_FELDER:
        daten.setdefault(f, None)
    letzte = c.execute("SELECT hash FROM journal ORDER BY id DESC LIMIT 1").fetchone()
    prev = letzte["hash"] if letzte else GENESIS
    h = _hash(prev, JOURNAL_FELDER, daten)
    spalten = JOURNAL_FELDER + ["prev_hash", "hash"]
    werte = [daten[f] for f in JOURNAL_FELDER] + [prev, h]
    cur = c.execute(f"INSERT INTO journal({','.join(spalten)}) VALUES ({','.join('?' * len(spalten))})", werte)
    return cur.lastrowid


def protokollieren(c, benutzer_id, aktion, details):
    daten = {"zeit": jetzt(), "benutzer_id": benutzer_id, "aktion": aktion,
             "details": json.dumps(details, ensure_ascii=False, sort_keys=True)}
    letzte = c.execute("SELECT hash FROM protokoll ORDER BY id DESC LIMIT 1").fetchone()
    prev = letzte["hash"] if letzte else GENESIS
    h = _hash(prev, PROTOKOLL_FELDER, daten)
    c.execute("INSERT INTO protokoll(zeit, benutzer_id, aktion, details, prev_hash, hash) VALUES (?,?,?,?,?,?)",
              (daten["zeit"], benutzer_id, aktion, daten["details"], prev, h))


def lager_bewegen(c, artikel_id, menge, typ, benutzer_id=None, journal_id=None, notiz=None, ek_cent=None):
    c.execute("UPDATE artikel SET bestand = bestand + ? WHERE id=?", (menge, artikel_id))
    bestand = c.execute("SELECT bestand FROM artikel WHERE id=?", (artikel_id,)).fetchone()["bestand"]
    c.execute("""INSERT INTO lagerbewegungen(zeit, artikel_id, menge, typ, bestand_nachher, einkaufspreis_cent,
                 benutzer_id, journal_id, notiz) VALUES (?,?,?,?,?,?,?,?,?)""",
              (jetzt(), artikel_id, menge, typ, bestand, ek_cent, benutzer_id, journal_id, notiz))
    return bestand


def kette_pruefen():
    """Prüft beide Hashketten. Gibt eine Liste von Fehlern zurück (leer = in Ordnung)."""
    fehler = []
    for tabelle, felder in (("journal", JOURNAL_FELDER), ("protokoll", PROTOKOLL_FELDER)):
        prev = GENESIS
        for row in q(f"SELECT * FROM {tabelle} ORDER BY id"):
            if row["prev_hash"] != prev:
                fehler.append(f"{tabelle} #{row['id']}: Verkettung unterbrochen")
            if _hash(row["prev_hash"], felder, row) != row["hash"]:
                fehler.append(f"{tabelle} #{row['id']}: Inhalt verändert")
            prev = row["hash"]
    return fehler


# ---------------------------------------------------------------- PIN

# Da die Anmeldung nur mit PIN (ohne Mitgliedsnummer) möglich ist, muss jede PIN eindeutig sein und
# schnell nachgeschlagen werden können. Gespeichert wird deshalb ein HMAC mit einem geheimen Schlüssel,
# der in einer eigenen Datei neben der Datenbank liegt. Ohne diese Datei lassen sich die PINs aus der
# Datenbank nicht zurückrechnen. Die Schlüsseldatei gehört deshalb mit ins Backup.

_pin_schluessel = None


def _schluessel():
    global _pin_schluessel
    if _pin_schluessel is None:
        pfad = os.path.join(os.path.dirname(DB_PFAD), "pin.key")
        if not os.path.exists(pfad):
            os.makedirs(os.path.dirname(pfad), exist_ok=True)
            with open(pfad, "w") as f:
                f.write(secrets.token_hex(32))
            os.chmod(pfad, 0o600)
        with open(pfad) as f:
            _pin_schluessel = bytes.fromhex(f.read().strip())
    return _pin_schluessel


def pin_hashen(pin):
    return hmac.new(_schluessel(), ("pin:" + pin).encode(), hashlib.sha256).hexdigest()


def pin_pruefen(pin, h):
    return bool(h) and hmac.compare_digest(pin_hashen(pin), h)


def pin_vergeben(c, pin, ausser_id=None):
    r = c.execute("SELECT id FROM mitglieder WHERE pin_hash=?", (pin_hashen(pin),)).fetchone()
    return bool(r) and r["id"] != ausser_id


def freie_pin(c):
    """Erzeugt eine zufällige, noch nicht vergebene, nicht triviale 4-stellige PIN."""
    for _ in range(2000):
        pin = f"{secrets.randbelow(10000):04d}"
        if pin not in TRIVIALE_PINS and not pin_vergeben(c, pin):
            return pin
    raise RuntimeError("Keine freie PIN mehr verfügbar.")


def gaeste_anlegen(c, anzahl, benutzer_id=None):
    """Legt einen Vorrat an Gastzugängen mit fester PIN an (noch nicht ausgegeben)."""
    nummern = [r["mitgliedsnr"] for r in c.execute("SELECT mitgliedsnr FROM mitglieder WHERE mitgliedsnr LIKE 'G%'")]
    start = max([int(n[1:]) for n in nummern if n[1:].isdigit()] + [0]) + 1
    neu = []
    for i in range(start, start + anzahl):
        pin = freie_pin(c)
        cur = c.execute("""INSERT INTO mitglieder(mitgliedsnr, vorname, nachname, pin_hash, gast_pin, rolle, erstellt_am)
                           VALUES (?, 'Gast', ?, ?, ?, 'gast', ?)""", (f"G{i:03d}", f"{i:02d}", pin_hashen(pin), pin, jetzt()))
        neu.append(cur.lastrowid)
    protokollieren(c, benutzer_id, "gaeste_angelegt", {"anzahl": anzahl, "von": f"G{start:03d}", "bis": f"G{start + anzahl - 1:03d}"})
    return neu


def saldo(mitglied_id):
    r = q1("SELECT COALESCE(SUM(betrag_cent),0) AS s FROM journal WHERE mitglied_id=?", (mitglied_id,))
    return r["s"]


# ---------------------------------------------------------------- Backup

def logo_pfad():
    """Pfad des hochgeladenen Vereinslogos (liegt bei den Daten, nicht im Code-Repository) oder None."""
    for endung in ("png", "jpg", "webp"):
        pfad = os.path.join(os.path.dirname(DB_PFAD), f"logo.{endung}")
        if os.path.exists(pfad):
            return pfad
    return None


def backup_extern():
    """Kopiert die heutige Sicherung, den PIN-Schlüssel und das Logo in den eingestellten externen Ordner.
    Gibt (ok, meldung) zurück. Ein nicht vorhandener Ordner (z. B. USB-Stick nicht eingesteckt) ist ein Fehler."""
    ziel = (einstellung("backup_ziel") or "").strip()
    if not ziel:
        return None, "Kein externes Sicherungsziel eingestellt."
    if not os.path.isdir(ziel):
        return False, f"Sicherungsziel nicht erreichbar: {ziel}"
    lokal = backup(os.path.join(os.path.dirname(DB_PFAD), "backups"))
    try:
        unterordner = os.path.join(ziel, "vereinskasse-sicherung")
        os.makedirs(unterordner, exist_ok=True)
        shutil.copy2(lokal, os.path.join(unterordner, os.path.basename(lokal)))
        shutil.copy2(os.path.join(os.path.dirname(DB_PFAD), "pin.key"), os.path.join(unterordner, "pin.key"))
        if logo_pfad():
            shutil.copy2(logo_pfad(), os.path.join(unterordner, os.path.basename(logo_pfad())))
    except OSError as e:
        return False, f"Sicherung fehlgeschlagen: {e}"
    ex("INSERT OR REPLACE INTO einstellungen(schluessel, wert) VALUES ('backup_extern_zuletzt', ?)", (jetzt(),))
    return True, f"Gesichert nach {unterordner}"


def backup(ziel_ordner):
    os.makedirs(ziel_ordner, exist_ok=True)
    schluessel_kopie = os.path.join(ziel_ordner, "pin.key")
    if not os.path.exists(schluessel_kopie):
        _schluessel()
        with open(os.path.join(os.path.dirname(DB_PFAD), "pin.key")) as q_, open(schluessel_kopie, "w") as z_:
            z_.write(q_.read())
        os.chmod(schluessel_kopie, 0o600)
    ziel = os.path.join(ziel_ordner, f"vereinskasse-{datetime.now():%Y-%m-%d}.db")
    if os.path.exists(ziel):
        return ziel
    with LOCK:
        dst = sqlite3.connect(ziel)
        conn().backup(dst)
        dst.close()
    return ziel


# ---------------------------------------------------------------- Demo-Daten

def demo_daten():
    if q1("SELECT COUNT(*) AS n FROM artikel")["n"] > 0:
        return False
    with Transaktion() as c:
        artikel = [
            ("Pils 0,5l", "4001234567890", "Getränke", 250, 300, 19, 48, 12, 0),
            ("Weizen 0,5l", "4001234567891", "Getränke", 280, 330, 19, 24, 12, 0),
            ("Cola 0,33l", "4001234567892", "Getränke", 150, 200, 19, 30, 10, 0),
            ("Wasser 0,5l", "4001234567893", "Getränke", 100, 150, 19, 6, 10, 0),
            ("Apfelschorle 0,5l", "4001234567894", "Getränke", 150, 200, 19, 20, 10, 0),
            ("Chips", "4001234567895", "Snacks", 150, 200, 19, 15, 5, 0),
            ("Schokoriegel", "4001234567896", "Snacks", 100, 150, 19, 3, 5, 0),
            ("Bratwurst", None, "Speisen", 300, 350, 19, 40, 10, 1),
            ("Pommes", None, "Speisen", 250, 300, 19, 30, 10, 1),
            ("Kaffee", None, "Getränke", 100, 150, 19, 200, 20, 1),
            ("Kräuterlikör 2cl", "4001234567897", "Getränke", 200, 250, 19, 20, 5, 0),
        ]
        for a in artikel:
            cur = c.execute("""INSERT INTO artikel(name, barcode, kategorie, preis_mitglied_cent, preis_gast_cent,
                               mwst_satz, bestand, mindestbestand, schnelltaste) VALUES (?,?,?,?,?,?,0,?,?)""",
                            (a[0], a[1], a[2], a[3], a[4], a[5], a[7], a[8]))
            lager_bewegen(c, cur.lastrowid, a[6], "wareneingang", notiz="Anfangsbestand (Demo)")
        c.execute("UPDATE artikel SET altersgrenze=16 WHERE name IN ('Pils 0,5l','Weizen 0,5l')")
        c.execute("UPDATE artikel SET altersgrenze=18 WHERE name='Kräuterlikör 2cl'")
        mitglieder = [
            ("1001", "Anna", "Becker", "0001234567", "1357", "admin"),
            ("1002", "Bernd", "Schulz", "0002345678", "2468", "vorstand"),
            ("1003", "Clara", "Wagner", "0003456789", "3579", "mitglied"),
            ("1004", "Dieter", "Hoffmann", "0004567890", None, "mitglied"),
            ("1005", "Emil", "Jung", "0005678901", "4826", "mitglied"),
        ]
        for nr, vn, nn, chip, pin, rolle in mitglieder:
            c.execute("""INSERT INTO mitglieder(mitgliedsnr, vorname, nachname, chip_uid, pin_hash, rolle, erstellt_am)
                         VALUES (?,?,?,?,?,?,?)""", (nr, vn, nn, chip, pin_hashen(pin) if pin else None, rolle, jetzt()))
        c.execute("UPDATE mitglieder SET geburtsdatum='1990-05-12', email='clara@example.org' WHERE mitgliedsnr='1003'")
        c.execute("UPDATE mitglieder SET geburtsdatum='2010-03-01' WHERE mitgliedsnr='1005'")   # minderjährig
        gaeste_anlegen(c, 10)
        protokollieren(c, None, "demo_daten", {"hinweis": "Demo-Daten angelegt"})
    return True
