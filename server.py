#!/usr/bin/env python3
"""Vereinskasse – Webserver (nur Python-Standardbibliothek).

Start:  python3 server.py            (Port 8080)
        python3 server.py --demo     (legt Demo-Artikel und -Mitglieder an)
        python3 server.py --port 80

Kasse:      http://<rechner>:8080/
Verwaltung: http://<rechner>:8080/admin
"""

import argparse
import base64
import csv
import io
import json
import mimetypes
import os
import re
import secrets
import smtplib
import threading
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import db
import qr

BASIS = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(BASIS, "static")
BACKUP_ORDNER = os.path.join(os.path.dirname(db.DB_PFAD), "backups")

SITZUNGEN = {}           # token -> {"mitglied_id", "art": "kasse"|"admin", "ablauf"}
SITZUNG_LOCK = threading.Lock()
ROUTEN = []


class Fehler(Exception):
    def __init__(self, status, meldung):
        super().__init__(meldung)
        self.status = status
        self.meldung = meldung


def route(methode, muster):
    def deko(fn):
        ROUTEN.append((methode, re.compile("^" + muster + "$"), fn))
        return fn
    return deko


# ---------------------------------------------------------------- Hilfen

def euro(cent):
    return f"{cent / 100:.2f}".replace(".", ",")


def mitglied_oeffentlich(m):
    return {"id": m["id"], "mitgliedsnr": m["mitgliedsnr"], "vorname": m["vorname"], "nachname": m["nachname"],
            "rolle": m["rolle"], "pin_gesetzt": bool(m["pin_hash"]) and not m["pin_temporaer"],
            "alter": alter_von(m.get("geburtsdatum")), "limit_cent": deckel_limit(m)}


def alter_von(geburtsdatum):
    """Alter in Jahren aus JJJJ-MM-TT, oder None wenn unbekannt."""
    if not geburtsdatum:
        return None
    try:
        g = datetime.strptime(geburtsdatum, "%Y-%m-%d").date()
    except ValueError:
        return None
    h = datetime.now().date()
    return h.year - g.year - ((h.month, h.day) < (g.month, g.day))


def deckel_limit(m):
    """Höchstbetrag des offenen Deckels in Cent, oder None für kein Limit (Vereinskonten haben nie eins)."""
    if m.get("rolle") == "konto":
        return None
    if m.get("deckel_limit_cent") is not None:
        return m["deckel_limit_cent"] or None
    try:
        standard = round(float(str(db.einstellung("deckel_limit_euro")).replace(",", ".")) * 100)
    except ValueError:
        standard = 0
    return standard or None


def jugendschutz_pruefen(m, artikel):
    grenze = artikel["altersgrenze"] or 0
    alter = alter_von(m.get("geburtsdatum"))
    if grenze and alter is not None and alter < grenze:
        raise Fehler(403, f"Jugendschutz: „{artikel['name']}“ gibt es erst ab {grenze} Jahren.")


# Was als Umsatz zählt: Verkäufe und deren Stornos (immer mit Artikel), nicht an Vereinskonten (= Bewirtung)
UMSATZ = ("j.typ IN ('verkauf','storno') AND j.artikel_id IS NOT NULL "
          "AND j.mitglied_id NOT IN (SELECT id FROM mitglieder WHERE rolle='konto')")
BEWIRTUNG = ("j.typ IN ('verkauf','storno') AND j.artikel_id IS NOT NULL "
             "AND j.mitglied_id IN (SELECT id FROM mitglieder WHERE rolle='konto')")


def sitzung_anlegen(mitglied_id, art):
    token = secrets.token_urlsafe(24)
    dauer = 15 * 60 if art == "kasse" else 8 * 3600
    with SITZUNG_LOCK:
        SITZUNGEN[token] = {"mitglied_id": mitglied_id, "art": art, "ablauf": time.time() + dauer, "dauer": dauer}
    return token


def sitzung(req, art, rollen=None):
    token = req.headers.get("X-Token") or req.query.get("token", [None])[0]
    with SITZUNG_LOCK:
        s = SITZUNGEN.get(token)
        if not s or s["art"] != art or s["ablauf"] < time.time():
            SITZUNGEN.pop(token, None)
            raise Fehler(401, "Nicht angemeldet oder Sitzung abgelaufen.")
        s["ablauf"] = time.time() + s["dauer"]
    m = db.q1("SELECT * FROM mitglieder WHERE id=? AND aktiv=1", (s["mitglied_id"],))
    if not m:
        raise Fehler(401, "Mitglied nicht (mehr) aktiv.")
    if rollen and m["rolle"] not in rollen:
        raise Fehler(403, "Dafür fehlt die Berechtigung.")
    m["_token"] = token
    return m


# Sperre für die PIN-Anmeldung an der Kasse. Weil nur die PIN eingegeben wird (ohne Mitgliedsnummer),
# zählen Fehlversuche für das ganze Gerät: Nach zu vielen falschen PINs ist die PIN-Anmeldung kurz gesperrt.
# Die Anmeldung per Chip funktioniert währenddessen weiter.
PIN_FEHLER = []
PIN_SPERRE = {"bis": 0.0}
PIN_LOCK = threading.Lock()


def pin_fehlversuch():
    with PIN_LOCK:
        jetzt_ts = time.time()
        PIN_FEHLER[:] = [t for t in PIN_FEHLER if t > jetzt_ts - 600] + [jetzt_ts]
        if len(PIN_FEHLER) >= int(db.einstellung("max_pin_fehlversuche")):
            PIN_SPERRE["bis"] = jetzt_ts + 60 * float(db.einstellung("sperre_minuten"))
            PIN_FEHLER.clear()


def pin_sperre_pruefen():
    rest = PIN_SPERRE["bis"] - time.time()
    if rest > 0:
        raise Fehler(423, f"Zu viele falsche PINs. PIN-Anmeldung ist noch {int(rest) + 1} Sekunden gesperrt (Chip geht weiter).")


def anmelden(daten, rollen=None):
    """Prüft Chip, nur PIN (Kasse) oder Mitgliedsnr+PIN (Verwaltung). Gibt das Mitglied zurück oder wirft Fehler."""
    chip = (daten.get("chip") or "").strip()
    nr = str(daten.get("mitgliedsnr") or "").strip()
    pin = str(daten.get("pin") or "")
    if chip:
        m = db.q1("SELECT * FROM mitglieder WHERE chip_uid=?", (chip,))
        if not m:
            raise Fehler(404, "Chip ist keinem Mitglied zugeordnet.")
    elif nr:
        m = db.q1("SELECT * FROM mitglieder WHERE mitgliedsnr=?", (nr,))
        if m and m["gesperrt_bis"] and m["gesperrt_bis"] > db.jetzt():
            raise Fehler(423, "Zu viele Fehlversuche – Anmeldung vorübergehend gesperrt.")
        if not m or not db.pin_pruefen(pin, m["pin_hash"]):
            if m:
                fv = m["fehlversuche"] + 1
                sperre = None
                if fv >= int(db.einstellung("max_pin_fehlversuche")):
                    sperre = (datetime.now().astimezone() + timedelta(minutes=10)).isoformat(timespec="seconds")
                    fv = 0
                db.ex("UPDATE mitglieder SET fehlversuche=?, gesperrt_bis=? WHERE id=?", (fv, sperre, m["id"]))
            raise Fehler(401, "Mitgliedsnummer oder PIN falsch.")
        db.ex("UPDATE mitglieder SET fehlversuche=0, gesperrt_bis=NULL WHERE id=?", (m["id"],))
    else:
        pin_sperre_pruefen()
        m = db.q1("SELECT * FROM mitglieder WHERE pin_hash=?", (db.pin_hashen(pin),)) if re.fullmatch(r"\d{4}", pin) else None
        if not m or (m["rolle"] == "gast" and not m["ausgegeben_von"]):
            pin_fehlversuch()
            raise Fehler(401, "PIN unbekannt.")
    if not m["aktiv"] or m["rolle"] == "konto" or m["ausgetreten_am"]:
        raise Fehler(403, "Zugang ist deaktiviert.")
    if rollen and m["rolle"] not in rollen:
        raise Fehler(403, "Nur für Vorstand/Admin.")
    return m


def pin_gueltig(pin):
    if not re.fullmatch(r"\d{4}", pin or ""):
        raise Fehler(400, "Die PIN muss genau 4 Ziffern haben.")
    if pin in db.TRIVIALE_PINS:
        raise Fehler(400, "Diese PIN ist zu leicht zu erraten. Bitte eine andere wählen.")


def cent(wert):
    try:
        if isinstance(wert, str):
            wert = wert.replace(",", ".")
        c = round(float(wert) * 100)
    except (TypeError, ValueError):
        raise Fehler(400, "Ungültiger Betrag.")
    return c


def ganzzahl(wert, name):
    try:
        return int(wert)
    except (TypeError, ValueError):
        raise Fehler(400, f"Ungültige Zahl: {name}")


# ---------------------------------------------------------------- Kasse

def design():
    pfad = db.logo_pfad()
    return {"vereinsname": db.einstellung("vereinsname"), "farbe": db.einstellung("vereinsfarbe"),
            "logo": f"/logo?v={int(os.path.getmtime(pfad))}" if pfad else None}


@route("GET", "/api/kasse/info")
def kasse_info(req):
    return {
        **design(),
        "timeout": int(db.einstellung("kasse_timeout_sekunden")),
        "beleg_modus": db.einstellung("beleg_modus"),
        "paypal_aktiv": bool((db.einstellung("paypal_me") or "").strip()),
        "vereinskonten": db.q("SELECT id, vorname, nachname FROM mitglieder WHERE rolle='konto' AND aktiv=1 ORDER BY mitgliedsnr"),
        "schnelltasten": db.q("""SELECT id, name, kategorie, preis_mitglied_cent, preis_gast_cent, bestand
                                 FROM artikel WHERE aktiv=1 AND schnelltaste=1 ORDER BY kategorie, name"""),
    }


@route("POST", "/api/kasse/login")
def kasse_login(req):
    m = anmelden(req.json)
    token = sitzung_anlegen(m["id"], "kasse")
    return {"token": token, "mitglied": mitglied_oeffentlich(m), "saldo_cent": db.saldo(m["id"]),
            "pin_setzen": m["rolle"] != "gast" and ((not m["pin_hash"]) or bool(m["pin_temporaer"]))}


@route("POST", "/api/kasse/logout")
def kasse_logout(req):
    with SITZUNG_LOCK:
        SITZUNGEN.pop(req.headers.get("X-Token"), None)
    return {"ok": True}


@route("POST", "/api/kasse/pin")
def kasse_pin(req):
    m = sitzung(req, "kasse")
    if m["rolle"] == "gast":
        raise Fehler(403, "Gastzugänge haben eine feste PIN.")
    pin = str(req.json.get("pin") or "")
    pin_gueltig(pin)
    if m["pin_hash"] and not m["pin_temporaer"]:
        if not db.pin_pruefen(str(req.json.get("alter_pin") or ""), m["pin_hash"]):
            raise Fehler(401, "Alte PIN ist falsch.")
    with db.Transaktion() as c:
        if db.pin_vergeben(c, pin, m["id"]):
            pin_fehlversuch()   # zählt mit, damit niemand durch Ausprobieren fremde PINs herausfinden kann
            raise Fehler(409, "Diese PIN ist nicht verfügbar. Bitte eine andere wählen.")
        c.execute("UPDATE mitglieder SET pin_hash=?, pin_salt=NULL, pin_temporaer=0 WHERE id=?", (db.pin_hashen(pin), m["id"]))
        db.protokollieren(c, m["id"], "pin_selbst_gesetzt", {"mitglied_id": m["id"]})
    return {"ok": True}


@route("POST", "/api/kasse/scan")
def kasse_scan(req):
    m = sitzung(req, "kasse")
    code = (req.json.get("code") or "").strip()
    a = db.q1("SELECT * FROM artikel WHERE barcode=? AND aktiv=1", (code,))
    if a:
        jugendschutz_pruefen(m, a)
        return {"typ": "artikel", "artikel": a}
    if m["chip_uid"] and code == m["chip_uid"]:
        return {"typ": "eigener_chip"}
    if db.q1("SELECT id FROM mitglieder WHERE chip_uid=?", (code,)):
        return {"typ": "fremder_chip"}
    raise Fehler(404, f"Unbekannter Barcode: {code}")


def beleg_daten(bon_nr, titel="Beleg"):
    """Daten für einen gedruckten Beleg zu einer Bon-Nummer (Verkäufe) inkl. MwSt-Aufteilung."""
    zeilen = db.q("""SELECT j.*, m.vorname, m.nachname, m.mitgliedsnr FROM journal j JOIN mitglieder m ON m.id=j.mitglied_id
                     WHERE j.bon_nr=? ORDER BY j.id""", (bon_nr,))
    mwst = {}
    for z in zeilen:
        if z["mwst_satz"] is not None:
            mwst[z["mwst_satz"]] = mwst.get(z["mwst_satz"], 0) + z["betrag_cent"]
    return {"titel": titel, "vereinsname": db.einstellung("vereinsname"), "bon_nr": bon_nr,
            "zeit": zeilen[0]["zeit"] if zeilen else db.jetzt(),
            "kunde": f"{zeilen[0]['vorname']} {zeilen[0]['nachname']} ({zeilen[0]['mitgliedsnr']})" if zeilen else "",
            "positionen": [{"name": z["artikelname"], "menge": z["menge"], "einzel_cent": z["einzelpreis_cent"],
                            "betrag_cent": z["betrag_cent"], "mwst": z["mwst_satz"], "gast": z["gastpreis"]} for z in zeilen],
            "summe_cent": sum(z["betrag_cent"] for z in zeilen),
            "mwst": [{"satz": k, "brutto_cent": v, "steuer_cent": v - round(v / (1 + k / 100))} for k, v in sorted(mwst.items())],
            "notiz": zeilen[0]["notiz"] if zeilen else None}


@route("POST", "/api/kasse/buchen")
def kasse_buchen(req):
    m = sitzung(req, "kasse")
    positionen = req.json.get("positionen") or []
    if not positionen:
        raise Fehler(400, "Keine Artikel im Warenkorb.")
    runde = ganzzahl(req.json.get("runde") or 1, "Runde")
    if not 1 <= runde <= 50:
        raise Fehler(400, "Eine Runde ist für 1 bis 50 Personen möglich.")
    # Bewirtung: Vorstand/Admin bucht auf ein Vereinskonto statt auf den eigenen Deckel
    konto = None
    if req.json.get("konto_id"):
        if m["rolle"] not in ("vorstand", "admin"):
            raise Fehler(403, "Nur Vorstand und Admin dürfen auf ein Vereinskonto buchen.")
        konto = db.q1("SELECT * FROM mitglieder WHERE id=? AND rolle='konto' AND aktiv=1", (req.json["konto_id"],))
        if not konto:
            raise Fehler(404, "Vereinskonto nicht gefunden.")
    ziel = konto or m
    notiz = []
    if konto:
        notiz.append(f"Bewirtung, gebucht von {m['vorname']} {m['nachname']}")
    if runde > 1:
        notiz.append(f"Runde für {runde} Personen")
    bon = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    summe = 0
    with db.Transaktion() as c:
        for p in positionen:
            menge = ganzzahl(p.get("menge"), "Menge")
            if menge < 1 or menge > 500:
                raise Fehler(400, "Ungültige Menge.")
            a = c.execute("SELECT * FROM artikel WHERE id=? AND aktiv=1", (p.get("artikel_id"),)).fetchone()
            if not a:
                raise Fehler(404, "Artikel nicht gefunden.")
            jugendschutz_pruefen(m, dict(a))
            gast = 0 if konto else (1 if (p.get("gast") or m["rolle"] == "gast") else 0)
            preis = a["preis_gast_cent"] if gast else a["preis_mitglied_cent"]
            jid = db.journal_buchen(c, typ="verkauf", bon_nr=bon, mitglied_id=ziel["id"], artikel_id=a["id"],
                                    artikelname=a["name"], menge=menge, einzelpreis_cent=preis, gastpreis=gast,
                                    mwst_satz=a["mwst_satz"], betrag_cent=preis * menge, erfasst_von=m["id"],
                                    notiz="; ".join(notiz) or None)
            db.lager_bewegen(c, a["id"], -menge, "verkauf", m["id"], jid)
            summe += preis * menge
        limit = deckel_limit(dict(ziel))
        if limit is not None:
            neu = c.execute("SELECT COALESCE(SUM(betrag_cent),0) AS s FROM journal WHERE mitglied_id=?", (ziel["id"],)).fetchone()["s"]
            if neu > limit:
                raise Fehler(409, f"Deckel-Limit von {euro(limit)} € wäre überschritten (offen danach {euro(neu)} €). "
                                  "Bitte zuerst bezahlen.")
    return {"ok": True, "bon_nr": bon, "summe_cent": summe, "saldo_cent": db.saldo(m["id"]),
            "konto": f"{konto['vorname']} {konto['nachname']}" if konto else None,
            "beleg": beleg_daten(bon, "Bewirtungsbeleg" if konto else "Beleg")}


def offene_positionen_von_bon(bon_nr):
    return db.q("""SELECT j.* FROM journal j WHERE j.bon_nr=? AND j.typ='verkauf'
                   AND NOT EXISTS (SELECT 1 FROM journal s WHERE s.bezug_id=j.id AND s.typ='storno')""", (bon_nr,))


def offener_zeitraum_start(mitglied_id):
    """Beginn des laufenden Abrechnungszeitraums: erste Buchung nach dem letzten Zeitpunkt, an dem der Deckel
    ausgeglichen war (Saldo <= 0). Kann beliebig viele Monate umfassen."""
    stand, start = 0, None
    for b in db.q("SELECT zeit, betrag_cent FROM journal WHERE mitglied_id=? ORDER BY id", (mitglied_id,)):
        if start is None:
            start = b["zeit"]
        stand += b["betrag_cent"]
        if stand <= 0:
            start = None
    return start[:10] if start else None


def konto_zeitraum(mitglied_id, zeitraum, von=None, bis=None):
    heute = datetime.now().date()
    if zeitraum == "monat":
        von, bis = heute.replace(day=1).isoformat(), heute.isoformat()
    elif zeitraum == "vormonat":
        ende = heute.replace(day=1) - timedelta(days=1)
        von, bis = ende.replace(day=1).isoformat(), ende.isoformat()
    elif zeitraum == "3monate":
        m = heute.month - 2
        j = heute.year + (m - 1) // 12
        von, bis = heute.replace(year=j, month=(m - 1) % 12 + 1, day=1).isoformat(), heute.isoformat()
    elif zeitraum == "jahr":
        von, bis = heute.replace(month=1, day=1).isoformat(), heute.isoformat()
    elif zeitraum == "frei" and von and bis:
        pass
    else:  # "offen": seit der letzten Abrechnung
        zeitraum = "offen"
        von, bis = offener_zeitraum_start(mitglied_id) or heute.isoformat(), heute.isoformat()
    buchungen = db.q("""SELECT id, zeit, typ, artikel_id, artikelname, menge, einzelpreis_cent, betrag_cent, zahlart, gastpreis, bon_nr
                        FROM journal WHERE mitglied_id=? AND substr(zeit,1,10) BETWEEN ? AND ? ORDER BY id DESC""",
                     (mitglied_id, von, bis))
    artikel = db.q("""SELECT artikelname, gastpreis, SUM(menge) AS menge, SUM(betrag_cent) AS betrag_cent
                      FROM journal WHERE mitglied_id=? AND typ IN ('verkauf','storno') AND artikel_id IS NOT NULL
                        AND substr(zeit,1,10) BETWEEN ? AND ?
                      GROUP BY artikelname, gastpreis HAVING SUM(menge) <> 0 ORDER BY SUM(betrag_cent) DESC""",
                   (mitglied_id, von, bis))
    return {"zeitraum": zeitraum, "von": von, "bis": bis, "buchungen": buchungen, "artikel": artikel,
            "verzehr_cent": sum(a["betrag_cent"] for a in artikel),
            "bezahlt_cent": -sum(b["betrag_cent"] for b in buchungen if b["typ"] in ("zahlung", "zahlung_storno"))}


@route("GET", "/api/kasse/konto")
def kasse_konto(req):
    m = sitzung(req, "kasse")
    z = konto_zeitraum(m["id"], (req.query.get("zeitraum") or ["offen"])[0])
    letzte = db.q1("SELECT bon_nr, zeit FROM journal WHERE mitglied_id=? AND typ='verkauf' ORDER BY id DESC LIMIT 1", (m["id"],))
    storno_moeglich = False
    if letzte:
        grenze = datetime.now().astimezone() - timedelta(minutes=int(db.einstellung("storno_minuten_selbst")))
        storno_moeglich = datetime.fromisoformat(letzte["zeit"]) > grenze and bool(offene_positionen_von_bon(letzte["bon_nr"]))
    buchungen = z.pop("buchungen")
    return {"saldo_cent": db.saldo(m["id"]), "buchungen": buchungen, "storno_moeglich": storno_moeglich,
            "ist_gast": m["rolle"] == "gast", "limit_cent": deckel_limit(m),
            "paypal_offen_cent": db.q1("SELECT COALESCE(SUM(betrag_cent),0) AS s FROM paypal_meldungen WHERE mitglied_id=? AND status='offen'", (m["id"],))["s"], **z}


# ---------------------------------------------------------------- Gäste
# Gäste sind Vereinsgäste: Der Admin legt einen Vorrat an Gastzugängen an, jedes Mitglied kann an der Kasse
# einen freien Zugang ausgeben (wer es war, wird nur zur Nachvollziehbarkeit gespeichert, nicht als Haftung).
# Nicht ausgegebene Gastzugänge können sich nicht anmelden. Ist der Deckel bezahlt, wird der Zugang beendet und
# bekommt eine neue PIN, damit der vorherige Gast ihn nicht weiter nutzen kann.

GAST_SQL = """SELECT g.id, g.mitgliedsnr, g.vorname, g.nachname, g.gast_pin, g.ausgegeben_am, g.ausgegeben_von,
                     v.vorname AS von_vorname, v.nachname AS von_nachname,
                     COALESCE((SELECT SUM(betrag_cent) FROM journal j WHERE j.mitglied_id=g.id),0) AS saldo_cent
              FROM mitglieder g LEFT JOIN mitglieder v ON v.id=g.ausgegeben_von
              WHERE g.rolle='gast' AND g.aktiv=1"""


def gast_freigeben(c, gast_id, benutzer_id):
    g = c.execute("SELECT * FROM mitglieder WHERE id=? AND rolle='gast'", (gast_id,)).fetchone()
    if not g or not g["ausgegeben_von"]:
        raise Fehler(404, "Gastzugang nicht gefunden oder nicht ausgegeben.")
    saldo = c.execute("SELECT COALESCE(SUM(betrag_cent),0) AS s FROM journal WHERE mitglied_id=?", (gast_id,)).fetchone()["s"]
    if saldo != 0:
        raise Fehler(409, f"Der Gast hat noch einen offenen Deckel von {euro(saldo)} €. Erst bezahlen, dann freigeben.")
    pin = db.freie_pin(c)
    c.execute("UPDATE mitglieder SET ausgegeben_von=NULL, ausgegeben_am=NULL, gast_pin=?, pin_hash=? WHERE id=?",
              (pin, db.pin_hashen(pin), gast_id))
    db.protokollieren(c, benutzer_id, "gast_freigegeben", {"gast": g["mitgliedsnr"], "war_ausgegeben_von": g["ausgegeben_von"]})


@route("POST", "/api/kasse/gast-ausgeben")
def kasse_gast_ausgeben(req):
    m = sitzung(req, "kasse")
    if m["rolle"] == "gast":
        raise Fehler(403, "Gäste können keine Gastzugänge ausgeben.")
    with db.Transaktion() as c:
        g = c.execute("""SELECT * FROM mitglieder WHERE rolle='gast' AND aktiv=1 AND ausgegeben_von IS NULL
                         ORDER BY mitgliedsnr LIMIT 1""").fetchone()
        if not g:
            raise Fehler(409, "Kein freier Gastzugang mehr. Bitte beim Vorstand melden.")
        c.execute("UPDATE mitglieder SET ausgegeben_von=?, ausgegeben_am=? WHERE id=?", (m["id"], db.jetzt(), g["id"]))
        db.protokollieren(c, m["id"], "gast_ausgegeben", {"gast": g["mitgliedsnr"], "ausgegeben_von": m["id"]})
    return {"ok": True, "gast": {"id": g["id"], "name": f"{g['vorname']} {g['nachname']}", "pin": g["gast_pin"]}}


def storno_buchen(c, zeile, benutzer_id, grund):
    if zeile["typ"] == "verkauf":
        if c.execute("SELECT 1 FROM journal WHERE bezug_id=? AND typ='storno'", (zeile["id"],)).fetchone():
            raise Fehler(409, "Diese Position wurde bereits storniert.")
        jid = db.journal_buchen(c, typ="storno", bon_nr=zeile["bon_nr"], mitglied_id=zeile["mitglied_id"],
                                artikel_id=zeile["artikel_id"], artikelname=zeile["artikelname"],
                                menge=-zeile["menge"], einzelpreis_cent=zeile["einzelpreis_cent"],
                                gastpreis=zeile["gastpreis"], mwst_satz=zeile["mwst_satz"],
                                betrag_cent=-zeile["betrag_cent"], erfasst_von=benutzer_id,
                                bezug_id=zeile["id"], notiz=grund)
        if zeile["artikel_id"]:
            db.lager_bewegen(c, zeile["artikel_id"], zeile["menge"], "storno", benutzer_id, jid, grund)
        return jid
    if zeile["typ"] == "zahlung":
        if c.execute("SELECT 1 FROM journal WHERE bezug_id=? AND typ='zahlung_storno'", (zeile["id"],)).fetchone():
            raise Fehler(409, "Diese Zahlung wurde bereits storniert.")
        return db.journal_buchen(c, typ="zahlung_storno", mitglied_id=zeile["mitglied_id"],
                                 betrag_cent=-zeile["betrag_cent"], zahlart=zeile["zahlart"],
                                 erfasst_von=benutzer_id, bestaetigt_von=benutzer_id, bezug_id=zeile["id"], notiz=grund)
    if zeile["typ"] == "startgeld":
        if c.execute("SELECT 1 FROM journal WHERE bezug_id=? AND typ='storno'", (zeile["id"],)).fetchone():
            raise Fehler(409, "Dieses Startgeld wurde bereits storniert.")
        return db.journal_buchen(c, typ="storno", bon_nr=zeile["bon_nr"], mitglied_id=zeile["mitglied_id"],
                                 artikelname=zeile["artikelname"], betrag_cent=-zeile["betrag_cent"],
                                 erfasst_von=benutzer_id, bezug_id=zeile["id"], notiz=grund)
    if zeile["typ"] == "gutschrift":
        # Eine Gutschrift besteht aus zwei Zeilen (Mitglied und Vereinskonto): beide stornieren
        jid = None
        for z in c.execute("SELECT * FROM journal WHERE bon_nr=? AND typ='gutschrift'", (zeile["bon_nr"],)).fetchall():
            if c.execute("SELECT 1 FROM journal WHERE bezug_id=? AND typ='storno'", (z["id"],)).fetchone():
                raise Fehler(409, "Diese Gutschrift wurde bereits storniert.")
            jid = db.journal_buchen(c, typ="storno", bon_nr=z["bon_nr"], mitglied_id=z["mitglied_id"],
                                    artikelname=z["artikelname"], betrag_cent=-z["betrag_cent"],
                                    erfasst_von=benutzer_id, bezug_id=z["id"], notiz=grund)
        return jid
    raise Fehler(400, "Stornobuchungen können nicht storniert werden.")


@route("POST", "/api/kasse/storno-letzte")
def kasse_storno_letzte(req):
    m = sitzung(req, "kasse")
    letzte = db.q1("SELECT bon_nr, zeit FROM journal WHERE mitglied_id=? AND typ='verkauf' ORDER BY id DESC LIMIT 1", (m["id"],))
    grenze = datetime.now().astimezone() - timedelta(minutes=int(db.einstellung("storno_minuten_selbst")))
    if not letzte or datetime.fromisoformat(letzte["zeit"]) < grenze:
        raise Fehler(400, "Keine stornierbare Buchung (Frist abgelaufen). Bitte an den Vorstand wenden.")
    with db.Transaktion() as c:
        zeilen = c.execute("""SELECT * FROM journal j WHERE bon_nr=? AND typ='verkauf'
                              AND NOT EXISTS (SELECT 1 FROM journal s WHERE s.bezug_id=j.id AND s.typ='storno')""",
                           (letzte["bon_nr"],)).fetchall()
        if not zeilen:
            raise Fehler(400, "Buchung wurde bereits storniert.")
        for z in zeilen:
            storno_buchen(c, dict(z), m["id"], "Selbststorno an der Kasse")
    return {"ok": True, "saldo_cent": db.saldo(m["id"])}


def zahlung_buchen(mitglied, betrag_cent, zahlart, vorstand, notiz=None):
    if betrag_cent <= 0:
        raise Fehler(400, "Betrag muss größer als 0 sein.")
    if zahlart not in ("bar", "ueberweisung", "paypal"):
        raise Fehler(400, "Unbekannte Zahlart.")
    if db.einstellung("vier_augen_zahlung") == "1" and vorstand["id"] == mitglied["id"]:
        raise Fehler(403, "Vier-Augen-Prinzip: Die eigene Zahlung muss ein anderes Vorstandsmitglied bestätigen.")
    with db.Transaktion() as c:
        jid = db.journal_buchen(c, typ="zahlung", mitglied_id=mitglied["id"], betrag_cent=-betrag_cent,
                                zahlart=zahlart, bestaetigt_von=vorstand["id"], erfasst_von=vorstand["id"], notiz=notiz)
    return jid


@route("POST", "/api/kasse/bezahlen")
def kasse_bezahlen(req):
    m = sitzung(req, "kasse")
    gast = m["rolle"] == "gast"
    # Bei Vereinsgästen darf jedes Mitglied die Barzahlung bestätigen (falls kein Vorstand da ist).
    # Solche Zahlungen bekommen einen offenen Prüfvermerk für den Vorstand.
    rollen = ("mitglied", "vorstand", "admin") if gast else ("vorstand", "admin")
    try:
        bestaetiger = anmelden(req.json.get("vorstand") or {}, rollen=rollen)
    except Fehler as e:
        if e.status == 403 and gast:
            raise Fehler(403, "Bitte ein Vereinsmitglied bestätigen lassen (nicht der Gast selbst).")
        raise
    betrag = cent(req.json.get("betrag"))
    braucht_pruefung = gast and bestaetiger["rolle"] == "mitglied"
    notiz = "Gastzahlung, bestätigt durch Mitglied – Prüfung durch Vorstand offen" if braucht_pruefung else "An der Kasse bestätigt"
    jid = zahlung_buchen(m, betrag, req.json.get("zahlart") or "bar", bestaetiger, notiz)
    saldo = db.saldo(m["id"])
    beendet = False
    if gast and saldo == 0:
        with db.Transaktion() as c:
            gast_freigeben(c, m["id"], bestaetiger["id"])
        beendet = True
    quittung = {"titel": "Quittung", "vereinsname": db.einstellung("vereinsname"), "bon_nr": f"Z{jid}", "zeit": db.jetzt(),
                "kunde": f"{m['vorname']} {m['nachname']} ({m['mitgliedsnr']})",
                "positionen": [{"name": "Barzahlung auf den Deckel", "menge": None, "einzel_cent": None, "betrag_cent": betrag, "mwst": None}],
                "summe_cent": betrag, "mwst": [], "notiz": f"Bestätigt von {bestaetiger['vorname']} {bestaetiger['nachname']}. "
                         + (f"Guthaben danach: {euro(-saldo)} €" if saldo < 0 else f"Offen danach: {euro(saldo)} €")}
    return {"ok": True, "journal_id": jid, "saldo_cent": saldo, "gast_beendet": beendet, "pruefung_offen": braucht_pruefung,
            "bestaetigt_von": f"{bestaetiger['vorname']} {bestaetiger['nachname']}", "quittung": quittung}


# ---------------------------------------------------------------- PayPal
# Das Mitglied scannt an der Kasse einen QR-Code (PayPal.me-Link mit Betrag) und zahlt mit dem eigenen Handy.
# Danach tippt es „Ich habe bezahlt“. Standard: Die Zahlung wird erst gutgeschrieben, wenn ein Vorstand den
# Eingang im PayPal-Konto bestätigt hat. Mit paypal_sofort=1 wird sofort gutgeschrieben und der Vorstand prüft danach.

def paypal_ziel(betrag_cent):
    """(qr_inhalt, link, ist_beispiel) für den Betrag. Ein Name, der mit BEISPIEL beginnt, zeigt nur einen
    Hinweistext (für Vorführungen), damit niemals auf ein fremdes Konto verwiesen wird."""
    name = (db.einstellung("paypal_me") or "").strip()
    if not name:
        raise Fehler(409, "PayPal ist noch nicht eingerichtet.")
    if name.upper().startswith("BEISPIEL"):
        return "BEISPIEL – hier steht später der PayPal-Link des Vereins.", None, True
    link = f"https://paypal.me/{name}/{betrag_cent / 100:.2f}EUR"
    return link, link, False


@route("GET", "/api/kasse/paypal")
def kasse_paypal(req):
    m = sitzung(req, "kasse")
    betrag = cent((req.query.get("betrag") or ["0"])[0])
    if betrag <= 0:
        raise Fehler(400, "Bitte einen Betrag angeben.")
    inhalt, link, beispiel = paypal_ziel(betrag)
    return {"svg": qr.svg(inhalt), "link": link, "beispiel": beispiel, "betrag_cent": betrag,
            "sofort": db.einstellung("paypal_sofort") == "1"}


@route("POST", "/api/kasse/paypal-gemeldet")
def kasse_paypal_gemeldet(req):
    m = sitzung(req, "kasse")
    betrag = cent(req.json.get("betrag"))
    paypal_ziel(betrag)   # prüft, ob PayPal eingerichtet ist
    if betrag <= 0 or betrag > 100000:
        raise Fehler(400, "Ungültiger Betrag.")
    sofort = db.einstellung("paypal_sofort") == "1"
    with db.Transaktion() as c:
        if sofort:
            jid = db.journal_buchen(c, typ="zahlung", mitglied_id=m["id"], betrag_cent=-betrag, zahlart="paypal",
                                    erfasst_von=m["id"], notiz="PayPal, vom Mitglied gemeldet – Prüfung durch Vorstand offen")
            c.execute("""INSERT INTO paypal_meldungen(zeit, mitglied_id, betrag_cent, status, journal_id, notiz)
                         VALUES (?,?,?, 'bestaetigt', ?, 'sofort gutgeschrieben')""", (db.jetzt(), m["id"], betrag, jid))
        else:
            c.execute("INSERT INTO paypal_meldungen(zeit, mitglied_id, betrag_cent) VALUES (?,?,?)", (db.jetzt(), m["id"], betrag))
        db.protokollieren(c, m["id"], "paypal_gemeldet", {"betrag_cent": betrag, "sofort": sofort})
    saldo = db.saldo(m["id"])
    beendet = False
    if sofort and m["rolle"] == "gast" and saldo == 0:
        with db.Transaktion() as c:
            gast_freigeben(c, m["id"], m["id"])
        beendet = True
    return {"ok": True, "sofort": sofort, "saldo_cent": saldo, "gast_beendet": beendet}


@route("POST", r"/api/admin/paypal/(\d+)/bestaetigen")
def admin_paypal_bestaetigen(req, pid):
    vorstand = sitzung(req, "admin", ("vorstand", "admin"))
    with db.Transaktion() as c:
        p = c.execute("SELECT * FROM paypal_meldungen WHERE id=? AND status='offen'", (pid,)).fetchone()
        if not p:
            raise Fehler(404, "Keine offene PayPal-Meldung.")
        if db.einstellung("vier_augen_zahlung") == "1" and p["mitglied_id"] == vorstand["id"]:
            raise Fehler(403, "Vier-Augen-Prinzip: Die eigene Zahlung muss ein anderes Vorstandsmitglied bestätigen.")
        jid = db.journal_buchen(c, typ="zahlung", mitglied_id=p["mitglied_id"], betrag_cent=-p["betrag_cent"], zahlart="paypal",
                                bestaetigt_von=vorstand["id"], erfasst_von=vorstand["id"], notiz="PayPal-Eingang im Vereinskonto geprüft")
        c.execute("UPDATE paypal_meldungen SET status='bestaetigt', bearbeitet_von=?, bearbeitet_am=?, journal_id=? WHERE id=?",
                  (vorstand["id"], db.jetzt(), jid, pid))
        db.protokollieren(c, vorstand["id"], "paypal_bestaetigt", {"meldung": int(pid), "journal_id": jid})
        m = c.execute("SELECT * FROM mitglieder WHERE id=?", (p["mitglied_id"],)).fetchone()
        saldo = c.execute("SELECT COALESCE(SUM(betrag_cent),0) AS s FROM journal WHERE mitglied_id=?", (m["id"],)).fetchone()["s"]
        if m["rolle"] == "gast" and m["ausgegeben_von"] and saldo == 0:
            gast_freigeben(c, m["id"], vorstand["id"])
    return {"ok": True}


@route("POST", r"/api/admin/paypal/(\d+)/ablehnen")
def admin_paypal_ablehnen(req, pid):
    vorstand = sitzung(req, "admin", ("vorstand", "admin"))
    grund = (req.json.get("grund") or "").strip()
    if not grund:
        raise Fehler(400, "Bitte einen Grund angeben.")
    with db.Transaktion() as c:
        if not c.execute("SELECT 1 FROM paypal_meldungen WHERE id=? AND status='offen'", (pid,)).fetchone():
            raise Fehler(404, "Keine offene PayPal-Meldung.")
        c.execute("UPDATE paypal_meldungen SET status='abgelehnt', bearbeitet_von=?, bearbeitet_am=?, notiz=? WHERE id=?",
                  (vorstand["id"], db.jetzt(), grund, pid))
        db.protokollieren(c, vorstand["id"], "paypal_abgelehnt", {"meldung": int(pid), "grund": grund})
    return {"ok": True}


# ---------------------------------------------------------------- Verwaltung

VERWALTUNG = ("vorstand", "admin")
NUR_ADMIN = ("admin",)


@route("GET", "/api/admin/status")
def admin_status(req):
    return {"einrichtung_noetig": db.q1("SELECT COUNT(*) AS n FROM mitglieder WHERE rolle='admin'")["n"] == 0,
            **design()}


@route("POST", "/api/admin/einrichtung")
def admin_einrichtung(req):
    if not admin_status(req)["einrichtung_noetig"]:
        raise Fehler(403, "Einrichtung bereits abgeschlossen.")
    d = req.json
    pin = str(d.get("pin") or "")
    pin_gueltig(pin)
    if not (d.get("mitgliedsnr") and d.get("vorname") and d.get("nachname")):
        raise Fehler(400, "Bitte alle Felder ausfüllen.")
    with db.Transaktion() as c:
        if d.get("vereinsname"):
            c.execute("UPDATE einstellungen SET wert=? WHERE schluessel='vereinsname'", (d["vereinsname"],))
        cur = c.execute("""INSERT INTO mitglieder(mitgliedsnr, vorname, nachname, pin_hash, rolle, erstellt_am)
                           VALUES (?,?,?,?, 'admin', ?)""",
                        (str(d["mitgliedsnr"]).strip(), d["vorname"].strip(), d["nachname"].strip(), db.pin_hashen(pin), db.jetzt()))
        db.protokollieren(c, cur.lastrowid, "einrichtung", {"admin": d["mitgliedsnr"]})
    return {"ok": True}


@route("POST", "/api/admin/login")
def admin_login(req):
    m = anmelden(req.json, rollen=VERWALTUNG)
    return {"token": sitzung_anlegen(m["id"], "admin"), "mitglied": mitglied_oeffentlich(m)}


@route("POST", "/api/admin/logout")
def admin_logout(req):
    with SITZUNG_LOCK:
        SITZUNGEN.pop(req.headers.get("X-Token"), None)
    return {"ok": True}


@route("GET", "/api/admin/ich")
def admin_ich(req):
    return mitglied_oeffentlich(sitzung(req, "admin", VERWALTUNG))


OFFENE_PRUEFUNGEN = """SELECT j.id, j.zeit, -j.betrag_cent AS betrag_cent, j.zahlart, g.mitgliedsnr, g.vorname, g.nachname,
                     b.vorname AS b_vorname, b.nachname AS b_nachname
              FROM journal j JOIN mitglieder g ON g.id=j.mitglied_id LEFT JOIN mitglieder b ON b.id=j.bestaetigt_von
              WHERE j.typ='zahlung' AND ((g.rolle='gast' AND b.rolle='mitglied') OR (j.zahlart='paypal' AND j.bestaetigt_von IS NULL))
                AND NOT EXISTS (SELECT 1 FROM zahlung_pruefung p WHERE p.journal_id=j.id)
                AND NOT EXISTS (SELECT 1 FROM journal s WHERE s.bezug_id=j.id AND s.typ='zahlung_storno')
              ORDER BY j.id"""


@route("POST", r"/api/admin/zahlung/(\d+)/geprueft")
def admin_zahlung_geprueft(req, jid):
    vorstand = sitzung(req, "admin", VERWALTUNG)
    if not any(z["id"] == int(jid) for z in db.q(OFFENE_PRUEFUNGEN)):
        raise Fehler(404, "Keine offene Prüfung für diese Zahlung.")
    with db.Transaktion() as c:
        c.execute("INSERT INTO zahlung_pruefung(journal_id, geprueft_von, geprueft_am, notiz) VALUES (?,?,?,?)",
                  (int(jid), vorstand["id"], db.jetzt(), req.json.get("notiz")))
        db.protokollieren(c, vorstand["id"], "gastzahlung_geprueft", {"journal_id": int(jid)})
    return {"ok": True}


@route("GET", "/api/admin/dashboard")
def admin_dashboard(req):
    sitzung(req, "admin", VERWALTUNG)
    heute = datetime.now().strftime("%Y-%m-%d")
    monat = datetime.now().strftime("%Y-%m")
    return {
        "offene_forderungen_cent": db.q1("""SELECT COALESCE(SUM(s),0) AS s FROM (SELECT SUM(j.betrag_cent) AS s FROM journal j
                                            JOIN mitglieder m ON m.id=j.mitglied_id WHERE m.rolle<>'konto'
                                            GROUP BY j.mitglied_id HAVING s > 0)""")["s"],
        "umsatz_heute_cent": db.q1(f"SELECT COALESCE(SUM(j.betrag_cent),0) AS s FROM journal j WHERE {UMSATZ} AND substr(j.zeit,1,10)=?", (heute,))["s"],
        "umsatz_monat_cent": db.q1(f"SELECT COALESCE(SUM(j.betrag_cent),0) AS s FROM journal j WHERE {UMSATZ} AND substr(j.zeit,1,7)=?", (monat,))["s"],
        "bewirtung_monat_cent": db.q1(f"SELECT COALESCE(SUM(j.betrag_cent),0) AS s FROM journal j WHERE {BEWIRTUNG} AND substr(j.zeit,1,7)=?", (monat,))["s"],
        "barkasse_soll_cent": kassenbestand(),
        "letzter_abschluss": db.q1("SELECT zeit, ist_cent, differenz_cent FROM kassenabschluss ORDER BY id DESC LIMIT 1"),
        "ueber_limit": [m for m in mitglieder_mit_saldo() if m["limit_cent"] is not None and m["saldo_cent"] > m["limit_cent"]],
        "backup_extern": {"ziel": db.einstellung("backup_ziel"), "zuletzt": db.einstellung("backup_extern_zuletzt")},
        "zahlungen_monat_cent": -db.q1("SELECT COALESCE(SUM(betrag_cent),0) AS s FROM journal WHERE typ IN ('zahlung','zahlung_storno') AND substr(zeit,1,7)=?", (monat,))["s"],
        "mindestbestand": db.q("SELECT id, name, bestand, mindestbestand FROM artikel WHERE aktiv=1 AND bestand <= mindestbestand ORDER BY bestand"),
        "pruefung_offen": db.q(OFFENE_PRUEFUNGEN),
        "paypal_offen": db.q("""SELECT p.*, m.mitgliedsnr, m.vorname, m.nachname, m.rolle FROM paypal_meldungen p
                                JOIN mitglieder m ON m.id=p.mitglied_id WHERE p.status='offen' ORDER BY p.id"""),
        "letzte_buchungen": db.q("""SELECT j.zeit, j.typ, j.artikelname, j.menge, j.betrag_cent, m.vorname, m.nachname
                                    FROM journal j JOIN mitglieder m ON m.id=j.mitglied_id ORDER BY j.id DESC LIMIT 10"""),
    }


# --- Mitglieder

def mitglieder_mit_saldo():
    liste = db.q("""SELECT m.id, m.mitgliedsnr, m.vorname, m.nachname, m.chip_uid, m.rolle, m.aktiv,
                          (m.pin_hash IS NOT NULL) AS pin_gesetzt, m.pin_temporaer, m.gesperrt_bis,
                          m.gast_pin, m.ausgegeben_am, v.vorname AS von_vorname, v.nachname AS von_nachname,
                          m.geburtsdatum, m.email, m.deckel_limit_cent, m.ausgetreten_am,
                          COALESCE((SELECT SUM(betrag_cent) FROM journal j WHERE j.mitglied_id=m.id),0) AS saldo_cent
                   FROM mitglieder m LEFT JOIN mitglieder v ON v.id=m.ausgegeben_von
                   ORDER BY m.rolle='gast', m.rolle='konto', m.nachname, m.vorname""")
    for m in liste:
        m["alter"] = alter_von(m["geburtsdatum"])
        m["limit_cent"] = deckel_limit(m)
    return liste


@route("GET", "/api/admin/mitglieder")
def admin_mitglieder(req):
    sitzung(req, "admin", VERWALTUNG)
    return mitglieder_mit_saldo()


@route("POST", "/api/admin/gaeste")
def admin_gaeste_anlegen(req):
    admin = sitzung(req, "admin", NUR_ADMIN)
    anzahl = ganzzahl(req.json.get("anzahl"), "Anzahl")
    if not 1 <= anzahl <= 100:
        raise Fehler(400, "Bitte zwischen 1 und 100 Gastzugänge anlegen.")
    with db.Transaktion() as c:
        db.gaeste_anlegen(c, anzahl, admin["id"])
    return {"ok": True}


@route("POST", r"/api/admin/gaeste/(\d+)/freigeben")
def admin_gast_freigeben(req, gid):
    benutzer = sitzung(req, "admin", VERWALTUNG)
    with db.Transaktion() as c:
        gast_freigeben(c, int(gid), benutzer["id"])
    return {"ok": True}


def mitglied_daten(d):
    daten = {
        "mitgliedsnr": str(d.get("mitgliedsnr") or "").strip(),
        "vorname": (d.get("vorname") or "").strip(),
        "nachname": (d.get("nachname") or "").strip(),
        "chip_uid": (d.get("chip_uid") or "").strip() or None,
        "rolle": d.get("rolle") or "mitglied",
        "aktiv": 1 if d.get("aktiv", True) else 0,
        "geburtsdatum": (d.get("geburtsdatum") or "").strip() or None,
        "email": (d.get("email") or "").strip() or None,
        "deckel_limit_cent": cent(d["deckel_limit"]) if str(d.get("deckel_limit") or "").strip() else None,
    }
    if not (daten["mitgliedsnr"] and daten["vorname"] and daten["nachname"]):
        raise Fehler(400, "Mitgliedsnummer, Vor- und Nachname sind Pflicht.")
    if daten["rolle"] not in ("mitglied", "gast", "vorstand", "admin", "konto"):
        raise Fehler(400, "Ungültige Rolle.")
    if daten["geburtsdatum"] and alter_von(daten["geburtsdatum"]) is None:
        raise Fehler(400, "Geburtsdatum bitte als Datum angeben.")
    if daten["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", daten["email"]):
        raise Fehler(400, "Die E-Mail-Adresse sieht ungültig aus.")
    if daten["deckel_limit_cent"] is not None and daten["deckel_limit_cent"] < 0:
        raise Fehler(400, "Das Deckel-Limit darf nicht negativ sein.")
    if daten["rolle"] == "konto":
        daten["chip_uid"] = None
    if daten["chip_uid"] and db.q1("SELECT 1 FROM artikel WHERE barcode=?", (daten["chip_uid"],)):
        raise Fehler(400, "Diese Chip-Nummer ist bereits als Artikel-Barcode vergeben.")
    return daten


@route("POST", "/api/admin/mitglieder")
def admin_mitglied_neu(req):
    admin = sitzung(req, "admin", NUR_ADMIN)
    d = mitglied_daten(req.json)
    try:
        with db.Transaktion() as c:
            cols = list(d)
            cur = c.execute(f"INSERT INTO mitglieder({','.join(cols)}, erstellt_am) VALUES ({','.join('?' * len(cols))}, ?)",
                            [d[k] for k in cols] + [db.jetzt()])
            db.protokollieren(c, admin["id"], "mitglied_angelegt", dict(d, id=cur.lastrowid))
    except db.sqlite3.IntegrityError:
        raise Fehler(409, "Mitgliedsnummer oder Chip ist bereits vergeben.")
    return {"ok": True, "id": cur.lastrowid}


@route("POST", r"/api/admin/mitglieder/(\d+)")
def admin_mitglied_aendern(req, mid):
    admin = sitzung(req, "admin", NUR_ADMIN)
    alt = db.q1("SELECT mitgliedsnr, vorname, nachname, chip_uid, rolle, aktiv, geburtsdatum, email, deckel_limit_cent FROM mitglieder WHERE id=?", (mid,))
    if not alt:
        raise Fehler(404, "Mitglied nicht gefunden.")
    d = mitglied_daten(req.json)
    if int(mid) == admin["id"] and (d["rolle"] != "admin" or not d["aktiv"]):
        raise Fehler(400, "Sie können sich nicht selbst die Admin-Rolle entziehen oder deaktivieren.")
    try:
        with db.Transaktion() as c:
            c.execute(f"UPDATE mitglieder SET {', '.join(k + '=?' for k in d)} WHERE id=?", [d[k] for k in d] + [mid])
            aenderung = {k: [alt[k], d[k]] for k in d if alt[k] != d[k]}
            if aenderung:
                db.protokollieren(c, admin["id"], "mitglied_geaendert", {"id": int(mid), "aenderung": aenderung})
    except db.sqlite3.IntegrityError:
        raise Fehler(409, "Mitgliedsnummer oder Chip ist bereits vergeben.")
    return {"ok": True}


@route("POST", r"/api/admin/mitglieder/(\d+)/pin-reset")
def admin_pin_reset(req, mid):
    admin = sitzung(req, "admin", NUR_ADMIN)
    m = db.q1("SELECT id, rolle FROM mitglieder WHERE id=?", (mid,))
    if not m:
        raise Fehler(404, "Mitglied nicht gefunden.")
    gast = m["rolle"] == "gast"
    with db.Transaktion() as c:
        temp = db.freie_pin(c)
        c.execute("""UPDATE mitglieder SET pin_hash=?, pin_salt=NULL, pin_temporaer=?, gast_pin=?, fehlversuche=0, gesperrt_bis=NULL
                     WHERE id=?""", (db.pin_hashen(temp), 0 if gast else 1, temp if gast else None, mid))
        db.protokollieren(c, admin["id"], "pin_zurueckgesetzt", {"mitglied_id": int(mid)})
    return {"ok": True, "einmal_pin": temp, "gast": gast}


@route("GET", r"/api/admin/mitglieder/(\d+)/konto")
def admin_konto(req, mid):
    sitzung(req, "admin", VERWALTUNG)
    m = db.q1("SELECT id, mitgliedsnr, vorname, nachname, rolle FROM mitglieder WHERE id=?", (mid,))
    if not m:
        raise Fehler(404, "Mitglied nicht gefunden.")
    p = req.query
    von, bis = (p.get("von") or [""])[0], (p.get("bis") or ["9999"])[0]
    m["saldo_cent"] = db.saldo(mid)
    m["vortrag_cent"] = db.q1("SELECT COALESCE(SUM(betrag_cent),0) AS s FROM journal WHERE mitglied_id=? AND substr(zeit,1,10) < ?", (mid, von))["s"] if von else 0
    m["buchungen"] = db.q("""SELECT j.*, b.vorname AS b_vorname, b.nachname AS b_nachname FROM journal j
                             LEFT JOIN mitglieder b ON b.id=j.bestaetigt_von
                             WHERE j.mitglied_id=? AND substr(j.zeit,1,10) >= ? AND substr(j.zeit,1,10) <= ? ORDER BY j.id""",
                          (mid, von, bis))
    return m


# --- Artikel & Lager

def artikel_daten(d):
    daten = {
        "name": (d.get("name") or "").strip(),
        "barcode": (d.get("barcode") or "").strip() or None,
        "kategorie": (d.get("kategorie") or "Getränke").strip(),
        "preis_mitglied_cent": cent(d.get("preis_mitglied")),
        "preis_gast_cent": cent(d.get("preis_gast")),
        "mwst_satz": float(str(d.get("mwst_satz") or 19).replace(",", ".")),
        "mindestbestand": ganzzahl(d.get("mindestbestand") or 0, "Mindestbestand"),
        "schnelltaste": 1 if d.get("schnelltaste") else 0,
        "aktiv": 1 if d.get("aktiv", True) else 0,
        "altersgrenze": ganzzahl(d.get("altersgrenze") or 0, "Altersgrenze"),
    }
    if daten["altersgrenze"] not in (0, 16, 18):
        raise Fehler(400, "Altersgrenze bitte 0, 16 oder 18.")
    if not daten["name"]:
        raise Fehler(400, "Name ist Pflicht.")
    if daten["preis_mitglied_cent"] < 0 or daten["preis_gast_cent"] < 0:
        raise Fehler(400, "Preise dürfen nicht negativ sein.")
    if daten["barcode"] and db.q1("SELECT 1 FROM mitglieder WHERE chip_uid=?", (daten["barcode"],)):
        raise Fehler(400, "Dieser Code ist bereits einem Mitgliedschip zugeordnet.")
    return daten


@route("GET", "/api/admin/artikel")
def admin_artikel(req):
    sitzung(req, "admin", VERWALTUNG)
    return db.q("SELECT * FROM artikel ORDER BY aktiv DESC, kategorie, name")


@route("POST", "/api/admin/artikel")
def admin_artikel_neu(req):
    benutzer = sitzung(req, "admin", VERWALTUNG)
    d = artikel_daten(req.json)
    anfang = ganzzahl(req.json.get("anfangsbestand") or 0, "Anfangsbestand")
    try:
        with db.Transaktion() as c:
            cols = list(d)
            cur = c.execute(f"INSERT INTO artikel({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [d[k] for k in cols])
            db.protokollieren(c, benutzer["id"], "artikel_angelegt", dict(d, id=cur.lastrowid))
            if anfang:
                db.lager_bewegen(c, cur.lastrowid, anfang, "wareneingang", benutzer["id"], notiz="Anfangsbestand")
    except db.sqlite3.IntegrityError:
        raise Fehler(409, "Barcode ist bereits vergeben.")
    return {"ok": True, "id": cur.lastrowid}


@route("POST", r"/api/admin/artikel/(\d+)")
def admin_artikel_aendern(req, aid):
    benutzer = sitzung(req, "admin", VERWALTUNG)
    alt = db.q1("SELECT * FROM artikel WHERE id=?", (aid,))
    if not alt:
        raise Fehler(404, "Artikel nicht gefunden.")
    d = artikel_daten(req.json)
    try:
        with db.Transaktion() as c:
            c.execute(f"UPDATE artikel SET {', '.join(k + '=?' for k in d)} WHERE id=?", [d[k] for k in d] + [aid])
            aenderung = {k: [alt[k], d[k]] for k in d if alt[k] != d[k]}
            if aenderung:
                db.protokollieren(c, benutzer["id"], "artikel_geaendert", {"id": int(aid), "name": d["name"], "aenderung": aenderung})
    except db.sqlite3.IntegrityError:
        raise Fehler(409, "Barcode ist bereits vergeben.")
    return {"ok": True}


@route("POST", "/api/admin/lager/eingang")
def admin_wareneingang(req):
    benutzer = sitzung(req, "admin", VERWALTUNG)
    d = req.json
    menge = ganzzahl(d.get("menge"), "Menge")
    if menge <= 0:
        raise Fehler(400, "Menge muss positiv sein.")
    if not db.q1("SELECT id FROM artikel WHERE id=?", (d.get("artikel_id"),)):
        raise Fehler(404, "Artikel nicht gefunden.")
    ek = cent(d["einkaufspreis"]) if d.get("einkaufspreis") not in (None, "") else None
    with db.Transaktion() as c:
        bestand = db.lager_bewegen(c, d["artikel_id"], menge, "wareneingang", benutzer["id"], notiz=d.get("notiz"), ek_cent=ek)
    return {"ok": True, "bestand": bestand}


@route("POST", "/api/admin/lager/inventur")
def admin_inventur(req):
    benutzer = sitzung(req, "admin", VERWALTUNG)
    d = req.json
    ist = ganzzahl(d.get("ist_bestand"), "Ist-Bestand")
    a = db.q1("SELECT id, bestand FROM artikel WHERE id=?", (d.get("artikel_id"),))
    if not a:
        raise Fehler(404, "Artikel nicht gefunden.")
    diff = ist - a["bestand"]
    if diff == 0:
        return {"ok": True, "differenz": 0, "bestand": ist}
    typ = "schwund" if d.get("schwund") and diff < 0 else "inventur"
    with db.Transaktion() as c:
        db.lager_bewegen(c, a["id"], diff, typ, benutzer["id"], notiz=d.get("notiz") or f"Inventur: Soll {a['bestand']}, Ist {ist}")
    return {"ok": True, "differenz": diff, "bestand": ist}


@route("GET", "/api/admin/lager/bewegungen")
def admin_bewegungen(req):
    sitzung(req, "admin", VERWALTUNG)
    aid = (req.query.get("artikel_id") or [None])[0]
    sql = """SELECT l.*, a.name AS artikelname, m.vorname, m.nachname FROM lagerbewegungen l
             JOIN artikel a ON a.id=l.artikel_id LEFT JOIN mitglieder m ON m.id=l.benutzer_id"""
    if aid:
        return db.q(sql + " WHERE l.artikel_id=? ORDER BY l.id DESC LIMIT 500", (aid,))
    return db.q(sql + " ORDER BY l.id DESC LIMIT 500")


# --- Zahlungen, Journal, Storno

@route("POST", "/api/admin/zahlung")
def admin_zahlung(req):
    vorstand = sitzung(req, "admin", VERWALTUNG)
    m = db.q1("SELECT * FROM mitglieder WHERE id=?", (req.json.get("mitglied_id"),))
    if not m:
        raise Fehler(404, "Mitglied nicht gefunden.")
    jid = zahlung_buchen(m, cent(req.json.get("betrag")), req.json.get("zahlart") or "bar", vorstand, req.json.get("notiz"))
    return {"ok": True, "journal_id": jid, "saldo_cent": db.saldo(m["id"])}


def journal_filter(req):
    p = req.query
    bed, werte = [], []
    if p.get("von"):
        bed.append("substr(j.zeit,1,10) >= ?"); werte.append(p["von"][0])
    if p.get("bis"):
        bed.append("substr(j.zeit,1,10) <= ?"); werte.append(p["bis"][0])
    if p.get("mitglied_id"):
        bed.append("j.mitglied_id = ?"); werte.append(p["mitglied_id"][0])
    if p.get("typ"):
        bed.append("j.typ = ?"); werte.append(p["typ"][0])
    return (" WHERE " + " AND ".join(bed)) if bed else "", werte


JOURNAL_SQL = """SELECT j.*, m.mitgliedsnr, m.vorname, m.nachname,
                        b.vorname AS b_vorname, b.nachname AS b_nachname,
                        e.vorname AS e_vorname, e.nachname AS e_nachname,
                        (SELECT s.id FROM journal s WHERE s.bezug_id=j.id) AS storniert_durch
                 FROM journal j JOIN mitglieder m ON m.id=j.mitglied_id
                 LEFT JOIN mitglieder b ON b.id=j.bestaetigt_von
                 LEFT JOIN mitglieder e ON e.id=j.erfasst_von"""


@route("GET", "/api/admin/journal")
def admin_journal(req):
    sitzung(req, "admin", VERWALTUNG)
    wo, werte = journal_filter(req)
    return db.q(JOURNAL_SQL + wo + " ORDER BY j.id DESC LIMIT 1000", werte)


@route("POST", "/api/admin/storno")
def admin_storno(req):
    benutzer = sitzung(req, "admin", VERWALTUNG)
    grund = (req.json.get("grund") or "").strip()
    if not grund:
        raise Fehler(400, "Bitte einen Grund für das Storno angeben.")
    with db.Transaktion() as c:
        zeile = c.execute("SELECT * FROM journal WHERE id=?", (req.json.get("journal_id"),)).fetchone()
        if not zeile:
            raise Fehler(404, "Buchung nicht gefunden.")
        jid = storno_buchen(c, dict(zeile), benutzer["id"], grund)
    return {"ok": True, "journal_id": jid}


# --- Berichte, Export, Protokoll

def bericht_daten(von, bis):
    zr = "substr(j.zeit,1,10) >= ? AND substr(j.zeit,1,10) <= ?"
    return {
        "von": von, "bis": bis, "vereinsname": db.einstellung("vereinsname"),
        "erstellt": db.jetzt(),
        "artikel": db.q(f"""SELECT j.artikelname, j.mwst_satz, j.gastpreis, SUM(j.menge) AS menge, SUM(j.betrag_cent) AS betrag_cent
                            FROM journal j WHERE {UMSATZ} AND {zr}
                            GROUP BY j.artikel_id, j.artikelname, j.mwst_satz, j.gastpreis ORDER BY j.artikelname""", (von, bis)),
        "mwst": db.q(f"""SELECT j.mwst_satz, SUM(j.betrag_cent) AS brutto_cent FROM journal j
                         WHERE {UMSATZ} AND {zr} GROUP BY j.mwst_satz ORDER BY j.mwst_satz""", (von, bis)),
        "zahlungen": db.q(f"""SELECT j.zahlart, -SUM(j.betrag_cent) AS betrag_cent, COUNT(*) AS anzahl FROM journal j
                              WHERE j.typ IN ('zahlung','zahlung_storno') AND {zr} GROUP BY j.zahlart""", (von, bis)),
        "stornos": db.q1(f"SELECT COUNT(*) AS anzahl, COALESCE(SUM(j.betrag_cent),0) AS betrag_cent FROM journal j WHERE j.typ='storno' AND j.artikel_id IS NOT NULL AND {zr}", (von, bis)),
        "bewirtung": db.q(f"""SELECT m.vorname || ' ' || m.nachname AS konto, j.artikelname, SUM(j.menge) AS menge, SUM(j.betrag_cent) AS betrag_cent
                              FROM journal j JOIN mitglieder m ON m.id=j.mitglied_id WHERE {BEWIRTUNG} AND {zr}
                              GROUP BY m.id, j.artikelname ORDER BY konto, j.artikelname""", (von, bis)),
        "gutschriften": db.q1(f"""SELECT COALESCE(SUM(CASE WHEN j.typ='storno' THEN -1 ELSE 1 END),0) AS anzahl,
                                         COALESCE(-SUM(j.betrag_cent),0) AS betrag_cent FROM journal j
                                  JOIN mitglieder m ON m.id=j.mitglied_id WHERE m.rolle<>'konto'
                                  AND (j.typ='gutschrift' OR (j.typ='storno' AND j.bezug_id IN (SELECT id FROM journal WHERE typ='gutschrift'))) AND {zr}""", (von, bis)),
        "startgelder": db.q(f"""SELECT j.artikelname, SUM(CASE WHEN j.typ='storno' THEN -1 ELSE 1 END) AS anzahl,
                                       SUM(j.betrag_cent) AS betrag_cent FROM journal j
                                WHERE (j.typ='startgeld' OR (j.typ='storno' AND j.bezug_id IN (SELECT id FROM journal WHERE typ='startgeld'))) AND {zr}
                                GROUP BY j.artikelname ORDER BY j.artikelname""", (von, bis)),
        "salden": db.q("""SELECT m.mitgliedsnr, m.vorname, m.nachname, SUM(j.betrag_cent) AS saldo_cent
                          FROM journal j JOIN mitglieder m ON m.id=j.mitglied_id WHERE substr(j.zeit,1,10) <= ? AND m.rolle<>'konto'
                          GROUP BY m.id HAVING saldo_cent <> 0 ORDER BY m.nachname""", (bis,)),
        "lager": db.q("""SELECT name, bestand, mindestbestand FROM artikel WHERE aktiv=1 ORDER BY kategorie, name"""),
    }


def zeitraum(req):
    heute = datetime.now()
    von = (req.query.get("von") or [heute.strftime("%Y-%m-01")])[0]
    bis = (req.query.get("bis") or [heute.strftime("%Y-%m-%d")])[0]
    return von, bis


@route("GET", "/api/admin/bericht")
def admin_bericht(req):
    sitzung(req, "admin", VERWALTUNG)
    return bericht_daten(*zeitraum(req))


@route("GET", "/api/admin/kassenblatt")
def admin_kassenblatt(req):
    """Kassenblatt für den Kassenwart: alle Zahlungseingänge je Tag mit Beleg-Nr., dazu Verzehr je Tag."""
    sitzung(req, "admin", VERWALTUNG)
    von, bis = zeitraum(req)
    zahlungen = db.q("""SELECT j.id, j.zeit, j.typ, j.zahlart, -j.betrag_cent AS betrag_cent, j.notiz, j.bezug_id,
                               m.mitgliedsnr, m.vorname, m.nachname, b.vorname AS b_vorname, b.nachname AS b_nachname,
                               b.rolle AS b_rolle, m.rolle AS rolle,
                               (SELECT pv.vorname || ' ' || pv.nachname FROM zahlung_pruefung p JOIN mitglieder pv ON pv.id=p.geprueft_von
                                WHERE p.journal_id=j.id) AS geprueft_von
                        FROM journal j JOIN mitglieder m ON m.id=j.mitglied_id LEFT JOIN mitglieder b ON b.id=j.bestaetigt_von
                        WHERE j.typ IN ('zahlung','zahlung_storno') AND substr(j.zeit,1,10) BETWEEN ? AND ? ORDER BY j.id""", (von, bis))
    verzehr = db.q(f"""SELECT substr(j.zeit,1,10) AS tag, SUM(j.betrag_cent) AS betrag_cent FROM journal j
                      WHERE {UMSATZ} AND substr(j.zeit,1,10) BETWEEN ? AND ? GROUP BY tag""", (von, bis))
    bewegungen = db.q("""SELECT b.*, m.vorname, m.nachname FROM barkasse b LEFT JOIN mitglieder m ON m.id=b.erfasst_von
                         WHERE b.datum BETWEEN ? AND ? ORDER BY b.datum, b.id""", (von, bis))
    abschluesse = db.q("""SELECT k.*, m.vorname, m.nachname FROM kassenabschluss k LEFT JOIN mitglieder m ON m.id=k.erstellt_von
                          WHERE substr(k.zeit,1,10) BETWEEN ? AND ? ORDER BY k.id""", (von, bis))
    return {"von": von, "bis": bis, "vereinsname": db.einstellung("vereinsname"), "erstellt": db.jetzt(),
            "anfang_cent": kassenbestand(von + "T00:00:00"), "zahlungen": zahlungen, "verzehr": verzehr,
            "bewegungen": bewegungen, "abschluesse": abschluesse}


TYPNAMEN = {"verkauf": "Verkauf", "storno": "Storno", "zahlung": "Zahlung", "zahlung_storno": "Zahlungsstorno",
            "gutschrift": "Gutschrift", "startgeld": "Startgeld"}


@route("GET", r"/api/admin/export/(journal|salden|artikel|lager|protokoll|barkasse)\.csv")
def admin_export(req, art):
    benutzer = sitzung(req, "admin", VERWALTUNG)
    von, bis = zeitraum(req)
    puffer = io.StringIO()
    w = csv.writer(puffer, delimiter=";", lineterminator="\r\n")
    if art == "journal":
        w.writerow(["Buchungs-Nr", "Zeitpunkt", "Art", "Bon-Nr", "Mitgliedsnr", "Name", "Artikel", "Menge",
                    "Einzelpreis EUR", "Gastpreis", "MwSt %", "Betrag EUR", "Zahlart", "Bestätigt von", "Erfasst von",
                    "Bezug Buchungs-Nr", "Notiz", "Hash"])
        req.query = dict(req.query, von=[von], bis=[bis])
        wo, werte = journal_filter(req)
        for j in db.q(JOURNAL_SQL + wo + " ORDER BY j.id", werte):
            w.writerow([j["id"], j["zeit"], TYPNAMEN[j["typ"]], j["bon_nr"] or "", j["mitgliedsnr"], f"{j['vorname']} {j['nachname']}",
                        j["artikelname"] or "", j["menge"] if j["menge"] is not None else "",
                        euro(j["einzelpreis_cent"]) if j["einzelpreis_cent"] is not None else "", "ja" if j["gastpreis"] else "",
                        str(j["mwst_satz"]).replace(".", ",") if j["mwst_satz"] is not None else "", euro(j["betrag_cent"]),
                        j["zahlart"] or "", f"{j['b_vorname']} {j['b_nachname']}" if j["b_vorname"] else "",
                        f"{j['e_vorname']} {j['e_nachname']}" if j["e_vorname"] else "", j["bezug_id"] or "", j["notiz"] or "", j["hash"]])
    elif art == "salden":
        w.writerow(["Mitgliedsnr", "Vorname", "Nachname", f"Saldo EUR zum {bis}"])
        for s in bericht_daten(von, bis)["salden"]:
            w.writerow([s["mitgliedsnr"], s["vorname"], s["nachname"], euro(s["saldo_cent"])])
    elif art == "artikel":
        w.writerow(["Artikel", "MwSt %", "Gastpreis", "Menge", f"Umsatz brutto EUR {von} bis {bis}"])
        for a in bericht_daten(von, bis)["artikel"]:
            w.writerow([a["artikelname"], str(a["mwst_satz"]).replace(".", ","), "ja" if a["gastpreis"] else "nein",
                        a["menge"], euro(a["betrag_cent"])])
    elif art == "lager":
        w.writerow(["Zeitpunkt", "Artikel", "Art", "Menge", "Bestand danach", "EK-Preis EUR", "Benutzer", "Buchungs-Nr", "Notiz"])
        for l in db.q("""SELECT l.*, a.name, m.vorname, m.nachname FROM lagerbewegungen l JOIN artikel a ON a.id=l.artikel_id
                         LEFT JOIN mitglieder m ON m.id=l.benutzer_id
                         WHERE substr(l.zeit,1,10) >= ? AND substr(l.zeit,1,10) <= ? ORDER BY l.id""", (von, bis)):
            w.writerow([l["zeit"], l["name"], l["typ"], l["menge"], l["bestand_nachher"],
                        euro(l["einkaufspreis_cent"]) if l["einkaufspreis_cent"] is not None else "",
                        f"{l['vorname']} {l['nachname']}" if l["vorname"] else "", l["journal_id"] or "", l["notiz"] or ""])
    elif art == "barkasse":
        w.writerow(["Nr", "Datum", "Erfasst", "Art", "Zweck", "Empfänger", "Beleg-Nr", "Betrag EUR (Wirkung auf Kasse)", "Bezug Nr", "Erfasst von"])
        for b in db.q("""SELECT b.*, m.vorname, m.nachname FROM barkasse b LEFT JOIN mitglieder m ON m.id=b.erfasst_von
                         WHERE b.datum BETWEEN ? AND ? ORDER BY b.id""", (von, bis)):
            w.writerow([b["id"], b["datum"], b["zeit"], b["typ"], b["zweck"], b["empfaenger"] or "", b["beleg_nr"] or "",
                        euro(b["betrag_cent"]), b["bezug_id"] or "", f"{b['vorname']} {b['nachname']}" if b["vorname"] else ""])
    elif art == "protokoll":
        w.writerow(["Nr", "Zeitpunkt", "Benutzer", "Aktion", "Details", "Hash"])
        for p in db.q("""SELECT p.*, m.vorname, m.nachname FROM protokoll p LEFT JOIN mitglieder m ON m.id=p.benutzer_id
                         WHERE substr(p.zeit,1,10) >= ? AND substr(p.zeit,1,10) <= ? ORDER BY p.id""", (von, bis)):
            w.writerow([p["id"], p["zeit"], f"{p['vorname']} {p['nachname']}" if p["vorname"] else "", p["aktion"], p["details"], p["hash"]])
    with db.Transaktion() as c:
        db.protokollieren(c, benutzer["id"], "export", {"art": art, "von": von, "bis": bis})
    inhalt = "﻿" + puffer.getvalue()
    return Datei(inhalt.encode("utf-8"), "text/csv; charset=utf-8", f"{art}_{von}_{bis}.csv")


@route("GET", "/api/admin/protokoll")
def admin_protokoll(req):
    sitzung(req, "admin", VERWALTUNG)
    return db.q("""SELECT p.id, p.zeit, p.aktion, p.details, m.vorname, m.nachname FROM protokoll p
                   LEFT JOIN mitglieder m ON m.id=p.benutzer_id ORDER BY p.id DESC LIMIT 500""")


@route("GET", "/api/admin/pruefen")
def admin_pruefen(req):
    sitzung(req, "admin", VERWALTUNG)
    fehler = db.kette_pruefen()
    return {"ok": not fehler, "fehler": fehler,
            "journal_eintraege": db.q1("SELECT COUNT(*) AS n FROM journal")["n"],
            "protokoll_eintraege": db.q1("SELECT COUNT(*) AS n FROM protokoll")["n"]}


@route("GET", "/api/admin/einstellungen")
def admin_einstellungen(req):
    sitzung(req, "admin", VERWALTUNG)
    werte = {r["schluessel"]: r["wert"] for r in db.q("SELECT * FROM einstellungen")}
    for k in db.GEHEIME_EINSTELLUNGEN:
        werte[k + "_gesetzt"] = bool(werte.pop(k, ""))
    return werte


@route("POST", "/api/admin/einstellungen")
def admin_einstellungen_speichern(req):
    admin = sitzung(req, "admin", NUR_ADMIN)
    with db.Transaktion() as c:
        for k, v in req.json.items():
            if k not in db.STANDARD_EINSTELLUNGEN:
                continue
            if k == "vereinsfarbe" and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(v)):
                raise Fehler(400, "Vereinsfarbe bitte als Farbcode wie #386FB1 angeben.")
            if k in db.GEHEIME_EINSTELLUNGEN and not str(v):
                continue   # leeres Passwortfeld = unverändert lassen
            if k == "deckel_limit_euro" and not re.fullmatch(r"\d+([.,]\d{1,2})?", str(v)):
                raise Fehler(400, "Deckel-Limit bitte als Betrag angeben (0 = kein Limit).")
            if k == "paypal_me" and v and not re.fullmatch(r"[A-Za-z0-9]{1,40}", str(v)):
                raise Fehler(400, "PayPal.me-Name: nur Buchstaben und Ziffern, ohne „paypal.me/“.")
            if k == "beleg_modus" and v not in ("aus", "frage", "immer"):
                raise Fehler(400, "Ungültiger Beleg-Modus.")
            if k in ("smtp_port", "kasse_timeout_sekunden", "storno_minuten_selbst", "max_pin_fehlversuche", "sperre_minuten") \
                    and not re.fullmatch(r"\d+", str(v)):
                raise Fehler(400, "Bitte eine ganze Zahl angeben.")
            alt = c.execute("SELECT wert FROM einstellungen WHERE schluessel=?", (k,)).fetchone()
            if alt and alt["wert"] != str(v):
                c.execute("UPDATE einstellungen SET wert=? WHERE schluessel=?", (str(v), k))
                db.protokollieren(c, admin["id"], "einstellung_geaendert",
                                  {k: ["***", "***"] if k in db.GEHEIME_EINSTELLUNGEN else [alt["wert"], str(v)]})
    return {"ok": True}


LOGO_TYPEN = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
LOGO_SIGNATUR = {"png": b"\x89PNG", "jpg": b"\xff\xd8\xff", "webp": b"RIFF"}


@route("POST", "/api/admin/logo")
def admin_logo(req):
    """Logo als data-URL (PNG/JPG/WebP, max. 2 MB). SVG ist bewusst nicht erlaubt (könnte Skripte enthalten)."""
    admin = sitzung(req, "admin", NUR_ADMIN)
    treffer = re.fullmatch(r"data:(image/[a-z]+);base64,(.+)", req.json.get("daten") or "", re.S)
    if not treffer or treffer.group(1) not in LOGO_TYPEN:
        raise Fehler(400, "Bitte ein Bild als PNG, JPG oder WebP hochladen.")
    endung = LOGO_TYPEN[treffer.group(1)]
    try:
        inhalt = base64.b64decode(treffer.group(2), validate=True)
    except ValueError:
        raise Fehler(400, "Bilddatei ist beschädigt.")
    if len(inhalt) > 2_000_000:
        raise Fehler(400, "Das Logo ist zu groß (max. 2 MB).")
    if not inhalt.startswith(LOGO_SIGNATUR[endung]):
        raise Fehler(400, "Die Datei ist kein gültiges Bild.")
    alt = db.logo_pfad()
    if alt:
        os.remove(alt)
    with open(os.path.join(os.path.dirname(db.DB_PFAD), f"logo.{endung}"), "wb") as f:
        f.write(inhalt)
    with db.Transaktion() as c:
        db.protokollieren(c, admin["id"], "logo_geaendert", {"typ": endung, "bytes": len(inhalt)})
    return {"ok": True, **design()}


@route("POST", "/api/admin/logo-entfernen")
def admin_logo_entfernen(req):
    admin = sitzung(req, "admin", NUR_ADMIN)
    alt = db.logo_pfad()
    if alt:
        os.remove(alt)
        with db.Transaktion() as c:
            db.protokollieren(c, admin["id"], "logo_entfernt", {})
    return {"ok": True, **design()}


@route("GET", "/api/admin/backup")
def admin_backup(req):
    admin = sitzung(req, "admin", NUR_ADMIN)
    pfad = os.path.join(BACKUP_ORDNER, "download.db")
    if os.path.exists(pfad):
        os.remove(pfad)
    with db.LOCK:
        dst = db.sqlite3.connect(pfad)
        db.conn().backup(dst)
        dst.close()
    with open(pfad, "rb") as f:
        inhalt = f.read()
    with db.Transaktion() as c:
        db.protokollieren(c, admin["id"], "backup_heruntergeladen", {})
    return Datei(inhalt, "application/octet-stream", f"vereinskasse-{datetime.now():%Y-%m-%d_%H%M}.db")


# ---------------------------------------------------------------- Austritt und Datenauskunft (DSGVO)

@route("POST", r"/api/admin/mitglieder/(\d+)/austritt")
def admin_austritt(req, mid):
    """Austritt: Persönliche Daten (Chip, PIN, E-Mail, Geburtsdatum) werden gelöscht. Name und Mitgliedsnummer
    bleiben, weil die Buchungen 10 Jahre aufbewahrt werden müssen (Aufbewahrungspflicht nach AO/HGB)."""
    admin = sitzung(req, "admin", NUR_ADMIN)
    m = db.q1("SELECT * FROM mitglieder WHERE id=?", (mid,))
    if not m or m["rolle"] in ("konto", "gast"):
        raise Fehler(404, "Mitglied nicht gefunden.")
    if int(mid) == admin["id"]:
        raise Fehler(400, "Sie können nicht Ihren eigenen Austritt buchen.")
    if db.saldo(mid) != 0:
        raise Fehler(409, f"Der Deckel ist noch offen ({euro(db.saldo(mid))} €). Bitte zuerst ausgleichen.")
    with db.Transaktion() as c:
        c.execute("""UPDATE mitglieder SET aktiv=0, chip_uid=NULL, pin_hash=NULL, pin_salt=NULL, pin_temporaer=0, email=NULL,
                     geburtsdatum=NULL, deckel_limit_cent=NULL, ausgetreten_am=? WHERE id=?""", (db.jetzt(), mid))
        db.protokollieren(c, admin["id"], "austritt", {"mitglied_id": int(mid), "mitgliedsnr": m["mitgliedsnr"]})
    return {"ok": True}


@route("GET", r"/api/admin/mitglieder/(\d+)/auskunft\.json")
def admin_auskunft(req, mid):
    """Datenauskunft nach Art. 15 DSGVO: alle gespeicherten Daten eines Mitglieds als JSON."""
    admin = sitzung(req, "admin", NUR_ADMIN)
    m = db.q1("""SELECT mitgliedsnr, vorname, nachname, rolle, aktiv, erstellt_am, geburtsdatum, email, deckel_limit_cent,
                        ausgetreten_am, (chip_uid IS NOT NULL) AS chip_zugeordnet, (pin_hash IS NOT NULL) AS pin_gesetzt
                 FROM mitglieder WHERE id=?""", (mid,))
    if not m:
        raise Fehler(404, "Mitglied nicht gefunden.")
    daten = {"erstellt": db.jetzt(), "verein": db.einstellung("vereinsname"), "stammdaten": m,
             "hinweis": "PIN und Chip-Nummer werden nur verschlüsselt bzw. als Zuordnung gespeichert und hier nicht ausgegeben.",
             "buchungen": db.q("""SELECT zeit, typ, artikelname, menge, einzelpreis_cent, betrag_cent, zahlart, notiz
                                  FROM journal WHERE mitglied_id=? ORDER BY id""", (mid,)),
             "saldo_cent": db.saldo(mid)}
    with db.Transaktion() as c:
        db.protokollieren(c, admin["id"], "datenauskunft", {"mitglied_id": int(mid)})
    return Datei(json.dumps(daten, ensure_ascii=False, indent=2).encode("utf-8"), "application/json; charset=utf-8",
                 f"datenauskunft_{m['mitgliedsnr']}.json")


# ---------------------------------------------------------------- Gutschrift / Freigetränk, Startgeld

@route("POST", "/api/admin/gutschrift")
def admin_gutschrift(req):
    """Gutschrift für ein Mitglied (z. B. Helfer-Freigetränke). Gegenbuchung auf ein Vereinskonto."""
    vorstand = sitzung(req, "admin", VERWALTUNG)
    m = db.q1("SELECT * FROM mitglieder WHERE id=? AND rolle IN ('mitglied','vorstand','admin','gast')", (req.json.get("mitglied_id"),))
    konto = db.q1("SELECT * FROM mitglieder WHERE id=? AND rolle='konto'", (req.json.get("konto_id"),))
    grund = (req.json.get("grund") or "").strip()
    betrag = cent(req.json.get("betrag"))
    if not m or not konto:
        raise Fehler(404, "Mitglied oder Vereinskonto nicht gefunden.")
    if betrag <= 0 or not grund:
        raise Fehler(400, "Bitte Betrag und Grund angeben.")
    if db.einstellung("vier_augen_zahlung") == "1" and m["id"] == vorstand["id"]:
        raise Fehler(403, "Vier-Augen-Prinzip: Eine Gutschrift für sich selbst muss ein anderes Vorstandsmitglied buchen.")
    bon = "G" + datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    with db.Transaktion() as c:
        db.journal_buchen(c, typ="gutschrift", bon_nr=bon, mitglied_id=m["id"], artikelname=f"Gutschrift: {grund}",
                          betrag_cent=-betrag, erfasst_von=vorstand["id"], bestaetigt_von=vorstand["id"], notiz=grund)
        db.journal_buchen(c, typ="gutschrift", bon_nr=bon, mitglied_id=konto["id"],
                          artikelname=f"Gutschrift für {m['vorname']} {m['nachname']}: {grund}",
                          betrag_cent=betrag, erfasst_von=vorstand["id"], bestaetigt_von=vorstand["id"], notiz=grund)
    return {"ok": True, "saldo_cent": db.saldo(m["id"])}


@route("POST", "/api/admin/startgeld")
def admin_startgeld(req):
    """Startgeld für ein Turnier auf den Deckel mehrerer Mitglieder buchen."""
    vorstand = sitzung(req, "admin", VERWALTUNG)
    turnier = (req.json.get("turnier") or "").strip()
    betrag = cent(req.json.get("betrag"))
    ids = req.json.get("mitglied_ids") or []
    if not turnier or betrag <= 0 or not ids:
        raise Fehler(400, "Bitte Turnier, Betrag und mindestens ein Mitglied angeben.")
    bon = "T" + datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    with db.Transaktion() as c:
        for mid in ids:
            m = c.execute("SELECT * FROM mitglieder WHERE id=? AND rolle IN ('mitglied','vorstand','admin','gast') AND aktiv=1", (mid,)).fetchone()
            if not m:
                raise Fehler(404, "Mitglied nicht gefunden.")
            db.journal_buchen(c, typ="startgeld", bon_nr=bon, mitglied_id=m["id"], artikelname=f"Startgeld: {turnier}",
                              menge=1, einzelpreis_cent=betrag, betrag_cent=betrag, erfasst_von=vorstand["id"])
    return {"ok": True, "anzahl": len(ids)}


# ---------------------------------------------------------------- Barkasse und Tagesabschluss

def kassenbestand(bis_zeit=None):
    """Soll-Bestand der Barkasse (Cent) zum Zeitpunkt bis_zeit (exklusiv; None = jetzt):
    letzter gezählter Tagesabschluss + Barzahlungen + Einlagen − Ausgaben − Entnahmen seither.
    "Seither" wird über die fortlaufenden Nummern bestimmt, nicht über die Uhrzeit (eindeutig auch in derselben Sekunde)."""
    grenze = bis_zeit or "9999"
    letzter = db.q1("""SELECT ist_cent, journal_bis_id, barkasse_bis_id FROM kassenabschluss
                       WHERE zeit < ? ORDER BY id DESC LIMIT 1""", (grenze,))
    basis, jid, bid = (letzter["ist_cent"], letzter["journal_bis_id"], letzter["barkasse_bis_id"]) if letzter else (0, 0, 0)
    bar = db.q1("""SELECT COALESCE(-SUM(betrag_cent),0) AS s FROM journal WHERE typ IN ('zahlung','zahlung_storno')
                   AND zahlart='bar' AND id > ? AND zeit < ?""", (jid, grenze))["s"]
    kasse = db.q1("SELECT COALESCE(SUM(betrag_cent),0) AS s FROM barkasse WHERE id > ? AND zeit < ?", (bid, grenze))["s"]
    return basis + bar + kasse


@route("GET", "/api/admin/barkasse")
def admin_barkasse(req):
    sitzung(req, "admin", VERWALTUNG)
    von, bis = zeitraum(req)
    return {"soll_cent": kassenbestand(),
            "eintraege": db.q("""SELECT b.*, m.vorname, m.nachname,
                                        (SELECT s.id FROM barkasse s WHERE s.bezug_id=b.id) AS storniert_durch
                                 FROM barkasse b LEFT JOIN mitglieder m ON m.id=b.erfasst_von
                                 WHERE b.datum BETWEEN ? AND ? ORDER BY b.id DESC""", (von, bis)),
            "abschluesse": db.q("""SELECT k.*, m.vorname, m.nachname FROM kassenabschluss k
                                   LEFT JOIN mitglieder m ON m.id=k.erstellt_von ORDER BY k.id DESC LIMIT 60""")}


@route("POST", "/api/admin/barkasse")
def admin_barkasse_buchen(req):
    benutzer = sitzung(req, "admin", VERWALTUNG)
    d = req.json
    typ = d.get("typ")
    if typ not in ("ausgabe", "einlage", "entnahme"):
        raise Fehler(400, "Unbekannte Art.")
    betrag = cent(d.get("betrag"))
    zweck = (d.get("zweck") or "").strip()
    if betrag <= 0 or not zweck:
        raise Fehler(400, "Bitte Betrag und Zweck angeben.")
    datum = (d.get("datum") or datetime.now().strftime("%Y-%m-%d"))
    if alter_von(datum) is None:
        raise Fehler(400, "Ungültiges Datum.")
    wirkung = betrag if typ == "einlage" else -betrag
    if wirkung < 0 and kassenbestand() + wirkung < 0:
        raise Fehler(409, f"So viel Bargeld ist laut System nicht in der Kasse (Soll {euro(kassenbestand())} €).")
    with db.Transaktion() as c:
        cur = c.execute("""INSERT INTO barkasse(zeit, datum, typ, betrag_cent, zweck, empfaenger, beleg_nr, erfasst_von)
                           VALUES (?,?,?,?,?,?,?,?)""", (db.jetzt(), datum, typ, wirkung, zweck, (d.get("empfaenger") or "").strip() or None,
                                                        (d.get("beleg_nr") or "").strip() or None, benutzer["id"]))
        db.protokollieren(c, benutzer["id"], "barkasse_" + typ, {"id": cur.lastrowid, "betrag_cent": wirkung, "zweck": zweck})
    return {"ok": True, "soll_cent": kassenbestand()}


@route("POST", r"/api/admin/barkasse/(\d+)/storno")
def admin_barkasse_storno(req, bid):
    benutzer = sitzung(req, "admin", VERWALTUNG)
    grund = (req.json.get("grund") or "").strip()
    if not grund:
        raise Fehler(400, "Bitte einen Grund angeben.")
    with db.Transaktion() as c:
        b = c.execute("SELECT * FROM barkasse WHERE id=?", (bid,)).fetchone()
        if not b or b["typ"] == "storno":
            raise Fehler(404, "Eintrag nicht gefunden.")
        if c.execute("SELECT 1 FROM barkasse WHERE bezug_id=?", (bid,)).fetchone():
            raise Fehler(409, "Bereits storniert.")
        c.execute("""INSERT INTO barkasse(zeit, datum, typ, betrag_cent, zweck, erfasst_von, bezug_id)
                     VALUES (?,?,?,?,?,?,?)""", (db.jetzt(), datetime.now().strftime("%Y-%m-%d"), "storno", -b["betrag_cent"],
                                                 f"Storno zu Nr. {bid}: {grund}", benutzer["id"], int(bid)))
        db.protokollieren(c, benutzer["id"], "barkasse_storno", {"id": int(bid), "grund": grund})
    return {"ok": True}


STUECKELUNG = [50000, 20000, 10000, 5000, 2000, 1000, 500, 200, 100, 50, 20, 10, 5, 2, 1]


@route("POST", "/api/admin/kassenabschluss")
def admin_kassenabschluss(req):
    benutzer = sitzung(req, "admin", VERWALTUNG)
    zaehlung = req.json.get("zaehlung") or {}
    if zaehlung:
        ist = 0
        for wert, anzahl in zaehlung.items():
            if int(wert) not in STUECKELUNG:
                raise Fehler(400, "Unbekannte Stückelung.")
            ist += int(wert) * ganzzahl(anzahl or 0, "Anzahl")
    else:
        ist = cent(req.json.get("ist"))
    notiz = (req.json.get("notiz") or "").strip()
    with db.Transaktion() as c:
        soll = kassenbestand()   # innerhalb der Transaktion: keine Buchung kann dazwischenrutschen
        diff = ist - soll
        if diff and not notiz:
            raise Fehler(400, f"Es gibt eine Differenz von {euro(diff)} €. Bitte eine Erklärung eintragen.")
        jid = c.execute("SELECT COALESCE(MAX(id),0) AS m FROM journal").fetchone()["m"]
        bid = c.execute("SELECT COALESCE(MAX(id),0) AS m FROM barkasse").fetchone()["m"]
        cur = c.execute("""INSERT INTO kassenabschluss(zeit, soll_cent, ist_cent, differenz_cent, zaehlung, notiz, erstellt_von,
                                                       journal_bis_id, barkasse_bis_id)
                           VALUES (?,?,?,?,?,?,?,?,?)""", (db.jetzt(), soll, ist, diff, json.dumps(zaehlung) if zaehlung else None,
                                                          notiz or None, benutzer["id"], jid, bid))
        db.protokollieren(c, benutzer["id"], "kassenabschluss", {"id": cur.lastrowid, "soll": soll, "ist": ist, "differenz": diff})
    return {"ok": True, "soll_cent": soll, "ist_cent": ist, "differenz_cent": diff}


# ---------------------------------------------------------------- Interne Barcodes für Etiketten

def ean13(zwoelf):
    s = sum(int(z) * (3 if i % 2 else 1) for i, z in enumerate(zwoelf))
    return zwoelf + str((10 - s % 10) % 10)


@route("POST", "/api/admin/artikel/barcodes-vergeben")
def admin_barcodes_vergeben(req):
    """Vergibt für Artikel ohne Barcode einen internen EAN-13 (Präfix 20 = nur für den Eigengebrauch)."""
    benutzer = sitzung(req, "admin", VERWALTUNG)
    vergeben = []
    with db.Transaktion() as c:
        for a in c.execute("SELECT id, name FROM artikel WHERE (barcode IS NULL OR barcode='') AND aktiv=1").fetchall():
            code = ean13(f"20{a['id']:010d}")
            if c.execute("SELECT 1 FROM artikel WHERE barcode=?", (code,)).fetchone():
                continue
            c.execute("UPDATE artikel SET barcode=? WHERE id=?", (code, a["id"]))
            vergeben.append({"id": a["id"], "name": a["name"], "barcode": code})
        if vergeben:
            db.protokollieren(c, benutzer["id"], "barcodes_vergeben", {"artikel": vergeben})
    return {"ok": True, "vergeben": vergeben}


# ---------------------------------------------------------------- Statistik

@route("GET", "/api/admin/statistik")
def admin_statistik(req):
    sitzung(req, "admin", VERWALTUNG)
    von, bis = zeitraum(req)
    zr = "substr(j.zeit,1,10) BETWEEN ? AND ?"
    return {
        "von": von, "bis": bis,
        "top": db.q(f"""SELECT j.artikelname, SUM(j.menge) AS menge, SUM(j.betrag_cent) AS betrag_cent FROM journal j
                        WHERE {UMSATZ} AND {zr} GROUP BY j.artikelname HAVING SUM(j.menge) > 0
                        ORDER BY menge DESC LIMIT 15""", (von, bis)),
        "wochentag": db.q(f"""SELECT CAST(strftime('%w', substr(j.zeit,1,10)) AS INTEGER) AS tag, SUM(j.betrag_cent) AS betrag_cent
                              FROM journal j WHERE {UMSATZ} AND {zr} GROUP BY tag ORDER BY tag""", (von, bis)),
        "stunde": db.q(f"""SELECT CAST(substr(j.zeit,12,2) AS INTEGER) AS stunde, SUM(j.betrag_cent) AS betrag_cent
                           FROM journal j WHERE {UMSATZ} AND {zr} GROUP BY stunde ORDER BY stunde""", (von, bis)),
        "monat": db.q(f"""SELECT substr(j.zeit,1,7) AS monat, SUM(j.betrag_cent) AS betrag_cent FROM journal j
                          WHERE {UMSATZ} AND substr(j.zeit,1,7) >= ? GROUP BY monat ORDER BY monat""",
                      ((datetime.now().replace(day=1) - timedelta(days=330)).strftime("%Y-%m"),)),
        "einkauf": db.q(f"""SELECT a.name, SUM(-l.menge) AS verbrauch, a.bestand,
                                   ROUND(SUM(-l.menge) * 30.0 / MAX(1, julianday(?) - julianday(?) + 1), 1) AS pro_30_tage
                            FROM lagerbewegungen l JOIN artikel a ON a.id=l.artikel_id
                            WHERE l.typ IN ('verkauf','storno') AND substr(l.zeit,1,10) BETWEEN ? AND ?
                            GROUP BY a.id HAVING verbrauch > 0 ORDER BY verbrauch DESC""", (bis, von, von, bis)),
    }


# ---------------------------------------------------------------- Sicherung auf USB-Stick / Netzlaufwerk

@route("POST", "/api/admin/backup-extern")
def admin_backup_extern(req):
    admin = sitzung(req, "admin", NUR_ADMIN)
    ok, meldung = db.backup_extern()
    with db.Transaktion() as c:
        db.protokollieren(c, admin["id"], "backup_extern", {"ok": ok, "meldung": meldung})
    if not ok:
        raise Fehler(409, meldung)
    return {"ok": True, "meldung": meldung, "zuletzt": db.einstellung("backup_extern_zuletzt")}


# ---------------------------------------------------------------- Kontoauszug per E-Mail

def mail_senden(an, betreff, text):
    server = db.einstellung("smtp_server")
    if not server:
        raise Fehler(400, "Kein Mailserver eingestellt (Einstellungen → E-Mail).")
    port = int(db.einstellung("smtp_port") or 587)
    msg = EmailMessage()
    msg["From"] = db.einstellung("smtp_absender") or db.einstellung("smtp_benutzer")
    msg["To"] = an
    msg["Subject"] = betreff
    msg.set_content(text)
    try:
        if port == 465:
            verbindung = smtplib.SMTP_SSL(server, port, timeout=20)
        else:
            verbindung = smtplib.SMTP(server, port, timeout=20)
            if db.einstellung("smtp_tls") == "1":
                verbindung.starttls()
        with verbindung:
            if db.einstellung("smtp_benutzer"):
                verbindung.login(db.einstellung("smtp_benutzer"), db.einstellung("smtp_passwort"))
            verbindung.send_message(msg)
    except (OSError, smtplib.SMTPException) as e:
        raise Fehler(502, f"E-Mail an {an} konnte nicht gesendet werden: {e}")


def kontoauszug_text(m, von, bis):
    vortrag = db.q1("SELECT COALESCE(SUM(betrag_cent),0) AS s FROM journal WHERE mitglied_id=? AND substr(zeit,1,10) < ?", (m["id"], von))["s"]
    zeilen = db.q("""SELECT zeit, artikelname, menge, betrag_cent, typ, zahlart FROM journal WHERE mitglied_id=?
                     AND substr(zeit,1,10) BETWEEN ? AND ? ORDER BY id""", (m["id"], von, bis))
    stand = vortrag
    text = [f"Hallo {m['vorname']},", "", f"hier ist dein Kontoauszug der Vereinskasse für {datetime.strptime(von, '%Y-%m-%d'):%d.%m.%Y} "
            f"bis {datetime.strptime(bis, '%Y-%m-%d'):%d.%m.%Y}.", "", f"{'Vortrag':<44}{euro(vortrag):>10} €"]
    for z in zeilen:
        stand += z["betrag_cent"]
        name = z["artikelname"] or ("Zahlung (" + (z["zahlart"] or "") + ")" if "zahlung" in z["typ"] else TYPNAMEN[z["typ"]])
        menge = f"{abs(z['menge'])}× " if z["menge"] else ""
        text.append(f"{z['zeit'][8:10]}.{z['zeit'][5:7]}. {z['zeit'][11:16]}  {(menge + name)[:30]:<30}{euro(z['betrag_cent']):>10} €")
    text += ["-" * 56, (f"{'Guthaben':<44}{euro(-stand):>10} €" if stand < 0 else f"{'Offener Betrag':<44}{euro(stand):>10} €"), ""]
    if stand > 0:
        text.append("Bitte begleiche den offenen Betrag beim nächsten Besuch an der Kasse.")
    text += ["", "Viele Grüße", db.einstellung("vereinsname"), "", "(automatisch erstellt von der Vereinskasse)"]
    return "\n".join(text), stand, len(zeilen)


def kontoauszuege_versenden(von, bis, benutzer_id=None):
    ergebnis = {"gesendet": 0, "uebersprungen": 0, "fehler": []}
    for m in db.q("""SELECT * FROM mitglieder WHERE email IS NOT NULL AND email<>'' AND rolle IN ('mitglied','vorstand','admin')
                     AND ausgetreten_am IS NULL"""):
        text, stand, anzahl = kontoauszug_text(m, von, bis)
        if not anzahl and not stand:
            ergebnis["uebersprungen"] += 1
            continue
        try:
            mail_senden(m["email"], f"Kontoauszug {db.einstellung('vereinsname')}: {von[5:7]}/{von[:4]}", text)
            ergebnis["gesendet"] += 1
        except Fehler as e:
            ergebnis["fehler"].append(e.meldung)
    with db.Transaktion() as c:
        db.protokollieren(c, benutzer_id, "kontoauszuege_versendet", {"von": von, "bis": bis, **{k: v if k != "fehler" else len(v) for k, v in ergebnis.items()}})
    return ergebnis


@route("POST", "/api/admin/mail/test")
def admin_mail_test(req):
    sitzung(req, "admin", NUR_ADMIN)
    an = (req.json.get("an") or "").strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", an):
        raise Fehler(400, "Bitte eine gültige E-Mail-Adresse angeben.")
    mail_senden(an, f"Test der Vereinskasse {db.einstellung('vereinsname')}", "Der E-Mail-Versand der Vereinskasse funktioniert.")
    return {"ok": True}


@route("POST", "/api/admin/mail/kontoauszuege")
def admin_mail_kontoauszuege(req):
    admin = sitzung(req, "admin", NUR_ADMIN)
    von, bis = req.json.get("von"), req.json.get("bis")
    if not von or not bis or alter_von(von) is None or alter_von(bis) is None:
        raise Fehler(400, "Bitte einen Zeitraum angeben.")
    if not db.einstellung("smtp_server"):
        raise Fehler(400, "Kein Mailserver eingestellt (Einstellungen → E-Mail).")
    return {"ok": True, **kontoauszuege_versenden(von, bis, admin["id"])}


# ---------------------------------------------------------------- HTTP

class Datei:
    def __init__(self, inhalt, typ, name=None):
        self.inhalt, self.typ, self.name = inhalt, typ, name


class Handler(BaseHTTPRequestHandler):
    server_version = "Vereinskasse/1.0"

    def log_message(self, fmt, *args):
        pass

    def _antwort(self, status, inhalt, typ="application/json; charset=utf-8", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(inhalt)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(inhalt)

    def _api(self, methode):
        url = urlparse(self.path)
        self.query = parse_qs(url.query)
        self.json = {}
        if methode == "POST":
            laenge = int(self.headers.get("Content-Length") or 0)
            if laenge > 3_000_000:
                return self._antwort(413, b'{"fehler":"Anfrage zu gross"}')
            roh = self.rfile.read(laenge) if laenge else b""
            try:
                self.json = json.loads(roh or b"{}")
            except json.JSONDecodeError:
                return self._antwort(400, b'{"fehler":"Ungueltiges JSON"}')
        for m, muster, fn in ROUTEN:
            treffer = muster.match(url.path)
            if m == methode and treffer:
                try:
                    ergebnis = fn(self, *treffer.groups())
                except Fehler as e:
                    return self._antwort(e.status, json.dumps({"fehler": e.meldung}, ensure_ascii=False).encode())
                except Exception as e:  # noqa: BLE001
                    import traceback
                    traceback.print_exc()
                    return self._antwort(500, json.dumps({"fehler": f"Interner Fehler: {e}"}, ensure_ascii=False).encode())
                if isinstance(ergebnis, Datei):
                    extra = {"Content-Disposition": f'attachment; filename="{ergebnis.name}"'} if ergebnis.name else None
                    return self._antwort(200, ergebnis.inhalt, ergebnis.typ, extra)
                return self._antwort(200, json.dumps(ergebnis, ensure_ascii=False).encode())
        return self._antwort(404, b'{"fehler":"Nicht gefunden"}')

    def _statisch(self):
        pfad = urlparse(self.path).path
        if pfad == "/logo":
            logo = db.logo_pfad()
            if not logo:
                return self._antwort(404, b"", "text/plain")
            with open(logo, "rb") as f:
                return self._antwort(200, f.read(), mimetypes.guess_type(logo)[0] or "image/png",
                                     {"Content-Security-Policy": "default-src 'none'"})
        if pfad in ("/", "/kasse"):
            pfad = "/kasse.html"
        elif pfad in ("/admin", "/admin/"):
            pfad = "/admin.html"
        datei = os.path.normpath(os.path.join(STATIC, pfad.lstrip("/")))
        if not datei.startswith(STATIC) or not os.path.isfile(datei):
            return self._antwort(404, "Nicht gefunden".encode(), "text/plain; charset=utf-8")
        typ = mimetypes.guess_type(datei)[0] or "application/octet-stream"
        if typ.startswith("text/") or typ.endswith("javascript"):
            typ += "; charset=utf-8"
        with open(datei, "rb") as f:
            self._antwort(200, f.read(), typ)

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self._api("GET")
        return self._statisch()

    def do_POST(self):
        if self.path.startswith("/api/"):
            return self._api("POST")
        return self._antwort(405, b"")


def backup_schleife():
    """Stündlich: tägliche Sicherung, Kopie auf das externe Ziel und am Monatsersten der Kontoauszug-Versand."""
    while True:
        try:
            db.backup(BACKUP_ORDNER)
            if db.einstellung("backup_ziel"):
                ok, meldung = db.backup_extern()
                if not ok:
                    print("Externe Sicherung:", meldung)
        except Exception as e:  # noqa: BLE001
            print("Backup fehlgeschlagen:", e)
        try:
            heute = datetime.now()
            if (db.einstellung("mail_automatisch") == "1" and heute.day == 1 and db.einstellung("smtp_server")
                    and db.einstellung("mail_auto_zuletzt") != heute.strftime("%Y-%m")):
                ende = heute.replace(day=1) - timedelta(days=1)
                kontoauszuege_versenden(ende.replace(day=1).strftime("%Y-%m-%d"), ende.strftime("%Y-%m-%d"))
                db.ex("INSERT OR REPLACE INTO einstellungen(schluessel, wert) VALUES ('mail_auto_zuletzt', ?)", (heute.strftime("%Y-%m"),))
        except Exception as e:  # noqa: BLE001
            print("Automatischer Mailversand fehlgeschlagen:", e)
        time.sleep(3600)


def main():
    ap = argparse.ArgumentParser(description="Vereinskasse")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8080)))
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--demo", action="store_true", help="Demo-Artikel und -Mitglieder anlegen (nur bei leerer DB)")
    args = ap.parse_args()
    db.conn()
    if args.demo and db.demo_daten():
        print("Demo-Daten angelegt. Admin: Mitgliedsnr 1001 / PIN 1357, Vorstand: 1002 / PIN 2468")
    threading.Thread(target=backup_schleife, daemon=True).start()
    print(f"Vereinskasse läuft:  Kasse http://localhost:{args.port}/   Verwaltung http://localhost:{args.port}/admin")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
