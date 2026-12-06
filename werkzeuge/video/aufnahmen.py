"""Spielt die Bedienung der Vereinskasse durch und nimmt Full-HD-Bilder (1920×1080) auf.
Ergebnis: bilder/*.png und bilder/tipps.json (Tipp-Positionen in Bildpixeln)."""
import json, os, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(__file__))
from cdp import Chrome

B = "http://localhost:8099"
ZIEL = os.path.join(os.path.dirname(__file__), "bilder")
os.makedirs(ZIEL, exist_ok=True)
F = 1.5  # CSS-Pixel → Bildpixel
tipps = {}


def api(p, d=None, t=None):
    req = urllib.request.Request(B + p, data=None if d is None else json.dumps(d).encode(),
                                 headers={"Content-Type": "application/json", **({"X-Token": t} if t else {})},
                                 method="GET" if d is None else "POST")
    with urllib.request.urlopen(req) as x:
        return json.loads(x.read())


c = Chrome(os.path.join(os.path.dirname(__file__), "chrome-profil"))
HILFE = """
window.scanne = (code) => { for (const ch of code + "\\n") document.dispatchEvent(new KeyboardEvent("keydown", { key: ch === "\\n" ? "Enter" : ch, bubbles: true })); };
window.w = (ms) => new Promise(r => setTimeout(r, ms));
window.mitte = (sel) => { const r = document.querySelector(sel).getBoundingClientRect(); return [(r.x + r.width / 2), (r.y + r.height / 2)]; };
"""


def foto(name, tipp=None):
    c.foto(os.path.join(ZIEL, name + ".png"))
    tipps[name] = [round(tipp[0] * F), round(tipp[1] * F)] if tipp else None
    print("  ", name, tipps[name])


def mitte(sel):
    return c.js(f"return mitte({json.dumps(sel)});")


# ------------------------------------------------------------------ Kasse
c.oeffnen(B + "/", 1.5)
c.js(HILFE + "info.timeout = 3600; window.confirm = () => true; window.print = () => {}; return 1;")
foto("k01_start", mitte(".chip-zeile"))
c.js("document.querySelector('[data-aktion=\"pin-login\"]').click(); await w(150); npTaste('3'); npTaste('5'); npTaste('7'); await w(150); return 1;")
foto("k02_pin", mitte('[data-np="7"]'))
c.js("npAbbrechen(); await w(100); scanne('0003456789'); await w(700); return modus;")
foto("k03_leer")
c.js("scanne('4001234567890'); await w(400); return 1;")
foto("k04_pils")
c.js("scanne('4001234567892'); await w(400); return 1;")
foto("k05_cola")
wurst = mitte('[data-schnell="1"]')
c.js("document.querySelector('[data-schnell=\"1\"]').click(); await w(300); return 1;")
foto("k06_wurst", wurst)
buchen = mitte('[data-aktion="buchen"]')
c.js("document.querySelector('[data-aktion=\"buchen\"]').click(); await w(800); clearTimeout(fertigTimer); return modus;")
foto("k07_gebucht", buchen)
c.js("hauptZeigen(); await w(200); return 1;")
konto = mitte('[data-aktion="konto"]')
c.js("await kontoZeigen('offen'); await w(400); return modus;")
foto("k08_konto", konto)
c.js("hauptZeigen(); await w(200); return 1;")
bezahlen = mitte('[data-aktion="bezahlen"]')
c.js("document.querySelector('[data-aktion=\"bezahlen\"]').click(); await w(300); return modus;")
foto("k09_betrag", bezahlen)
ok = mitte('[data-np="ok"]')
c.js("document.querySelector('[data-np=\"ok\"]').click(); await w(300); return modus;")
foto("k10_zahlart", ok)
pp = mitte('[data-aktion="zahlart-paypal"]')
c.js("await paypalZeigen(); await w(400); return modus;")
foto("k11_paypal", pp)
c.js("zeige('zahlart'); await w(200); return 1;")
bar = mitte('[data-aktion="zahlart-bar"]')
c.js("zeige('vorstand'); await w(300); return modus;")
foto("k12_vorstand", bar)
c.js("scanne('0002345678'); await w(900); clearTimeout(fertigTimer); return modus;")
foto("k13_bezahlt", mitte(".chip-icon.blau") if False else None)
c.js("hauptZeigen(); await w(200); return 1;")
gast = mitte("#btn-gast")
c.js("await gastAusgeben(); await w(400); return modus;")
foto("k14_gast", gast)
c.js("await abmelden(); await w(300); scanne('0002345678'); await w(700); scanne('4001234567890'); await w(300); scanne('4001234567892'); await w(300);"
     "runde = 6; warenkorb.forEach((p) => (p.menge *= 6)); const t = document.querySelector('#bewirtung-toggle'); t.checked = true;"
     "t.dispatchEvent(new Event('change', { bubbles: true })); hauptZeigen(); await w(300); return modus;")
foto("k15_bewirtung", mitte("#bewirtung-schalter"))
c.js("warenkorb = []; await abmelden(); return 1;")

# ------------------------------------------------------------------ Daten für die Verwaltung
at = api("/api/admin/login", {"mitgliedsnr": "1001", "pin": "1357"})["token"]
vt = api("/api/admin/login", {"mitgliedsnr": "1002", "pin": "2468"})["token"]
dieter = api("/api/kasse/login", {"chip": "0004567890"})["token"]
api("/api/kasse/buchen", {"positionen": [{"artikel_id": 2, "menge": 2}, {"artikel_id": 9, "menge": 1}]}, dieter)
api("/api/kasse/paypal-gemeldet", {"betrag": "8,10"}, dieter)
emil = api("/api/kasse/login", {"chip": "0005678901"})["token"]
api("/api/kasse/buchen", {"positionen": [{"artikel_id": 3, "menge": 2}, {"artikel_id": 6, "menge": 1}]}, emil)
api("/api/admin/barkasse", {"typ": "einlage", "betrag": "100", "zweck": "Wechselgeld"}, vt)
api("/api/admin/barkasse", {"typ": "ausgabe", "betrag": "12,50", "zweck": "Eiswürfel", "empfaenger": "Getränkemarkt", "beleg_nr": "B-17"}, vt)
j = api("/api/admin/journal", None, vt)
falsch = next(x for x in j if x["typ"] == "verkauf" and x["artikelname"].startswith("Cola"))
api("/api/admin/storno", {"journal_id": falsch["id"], "grund": "Falsch gescannt, Gast hatte Wasser"}, vt)

# ------------------------------------------------------------------ Verwaltung
c.oeffnen(B + "/admin", 1.5)
c.js(f"const r = await api('/api/admin/login', {{ mitgliedsnr: '1002', pin: '2468' }}); token = r.token; ich = r.mitglied;"
     f"sessionStorage.setItem('admin_token', token); appZeigen(); await new Promise(r => setTimeout(r, 700)); window.print = () => {{}}; return 1;")
foto("a01_uebersicht")
c.js("await zeigeSeite('barkasse'); await new Promise(r => setTimeout(r, 400)); document.querySelector('#k-abschluss').click();"
     "await new Promise(r => setTimeout(r, 200)); const f = document.querySelector('#dialog-form');"
     "f.querySelector('[data-wert=\"5000\"]').value = 2; f.querySelector('[data-wert=\"2000\"]').value = 1; f.querySelector('[data-wert=\"1000\"]').value = 2;"
     "f.querySelector('[data-wert=\"200\"]').value = 3; f.querySelector('[data-wert=\"50\"]').value = 3;"
     "f.dispatchEvent(new Event('input', { bubbles: true })); return document.querySelector('#z-ist').textContent;")
foto("a02_abschluss")
c.js("document.querySelector('#dialog').close(); await zeigeSeite('journal'); await new Promise(r => setTimeout(r, 500)); window.scrollTo(0, 0); return 1;")
foto("a03_journal")
c.js("await zeigeSeite('berichte'); await new Promise(r => setTimeout(r, 500)); document.querySelector('#b-pruefen').click();"
     "await new Promise(r => setTimeout(r, 500)); window.scrollTo(0, 0); return 1;")
pruef = c.js("const r = document.querySelector('#b-pruefen').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2];")
foto("a04_berichte", pruef)
c.js("const k = await api(`/api/admin/kassenblatt?von=${monatsanfang()}&bis=${heute()}`); const d = document.querySelector('#druck');"
     "d.innerHTML = kassenblattHtml(k, k.anfang_cent); document.querySelector('#app').style.display = 'none';"
     "d.style.cssText = 'display:block;background:#fff;padding:24px 40px'; window.scrollTo(0, 0); return 1;")
foto("a05_kassenblatt")

json.dump(tipps, open(os.path.join(ZIEL, "tipps.json"), "w"), indent=1)
c.schliessen()
print("fertig:", len(tipps), "Bilder")
