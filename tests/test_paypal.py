import json, urllib.request
B = "http://localhost:8099"


def r(p, d=None, t=None):
    req = urllib.request.Request(B + p, data=None if d is None else json.dumps(d).encode(),
                                 headers={"Content-Type": "application/json", **({"X-Token": t} if t else {})},
                                 method="GET" if d is None else "POST")
    try:
        with urllib.request.urlopen(req) as x:
            return x.status, json.loads(x.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


at = r("/api/admin/login", {"mitgliedsnr": "1001", "pin": "1357"})[1]["token"]
vt = r("/api/admin/login", {"mitgliedsnr": "1002", "pin": "2468"})[1]["token"]
clara = r("/api/kasse/login", {"pin": "3579"})[1]["token"]
r("/api/kasse/buchen", {"positionen": [{"artikel_id": 1, "menge": 4}]}, clara)

print("ohne Einrichtung: aktiv =", r("/api/kasse/info")[1]["paypal_aktiv"], "| QR:", r("/api/kasse/paypal?betrag=10", None, clara))
print("ungültiger Name:", r("/api/admin/einstellungen", {"paypal_me": "paypal.me/xy"}, at))
r("/api/admin/einstellungen", {"paypal_me": "BEISPIEL"}, at)
q = r("/api/kasse/paypal?betrag=10,00", None, clara)[1]
print("Beispiel: aktiv =", r("/api/kasse/info")[1]["paypal_aktiv"], "| beispiel =", q["beispiel"], "| link =", q["link"], "| svg", q["svg"][:40])
r("/api/admin/einstellungen", {"paypal_me": "VereinsKonto123"}, at)
q = r("/api/kasse/paypal?betrag=10,00", None, clara)[1]
print("Echter Name: link =", q["link"], "| sofort =", q["sofort"])

print("== Standard: erst nach Bestätigung")
print("gemeldet:", r("/api/kasse/paypal-gemeldet", {"betrag": "10"}, clara)[1])
print("Konto Clara: Saldo", r("/api/kasse/konto", None, clara)[1]["saldo_cent"], "PayPal offen", r("/api/kasse/konto", None, clara)[1]["paypal_offen_cent"])
d = r("/api/admin/dashboard", None, vt)[1]
print("Dashboard offen:", [(p["id"], p["betrag_cent"], p["nachname"]) for p in d["paypal_offen"]])
pid = d["paypal_offen"][0]["id"]
print("bestätigen:", r(f"/api/admin/paypal/{pid}/bestaetigen", {}, vt), "-> Saldo", r("/api/kasse/konto", None, clara)[1]["saldo_cent"])
print("nochmal bestätigen:", r(f"/api/admin/paypal/{pid}/bestaetigen", {}, vt)[0])
r("/api/kasse/paypal-gemeldet", {"betrag": "5"}, clara)
pid2 = r("/api/admin/dashboard", None, vt)[1]["paypal_offen"][0]["id"]
print("ablehnen ohne Grund:", r(f"/api/admin/paypal/{pid2}/ablehnen", {}, vt)[0], "| mit Grund:", r(f"/api/admin/paypal/{pid2}/ablehnen", {"grund": "nicht eingegangen"}, vt)[1],
      "-> Saldo", r("/api/kasse/konto", None, clara)[1]["saldo_cent"])
bernd = r("/api/kasse/login", {"chip": "0002345678"})[1]["token"]
r("/api/kasse/buchen", {"positionen": [{"artikel_id": 3, "menge": 1}]}, bernd)
r("/api/kasse/paypal-gemeldet", {"betrag": "1,50"}, bernd)
pid3 = r("/api/admin/dashboard", None, vt)[1]["paypal_offen"][0]["id"]
print("Vier-Augen (Bernd bestätigt eigene):", r(f"/api/admin/paypal/{pid3}/bestaetigen", {}, vt)[0], "| Anna:", r(f"/api/admin/paypal/{pid3}/bestaetigen", {}, at)[0])

print("== Modus sofort")
r("/api/admin/einstellungen", {"paypal_sofort": "1"}, at)
g = r("/api/kasse/gast-ausgeben", {}, clara)[1]["gast"]
gt = r("/api/kasse/login", {"pin": g["pin"]})[1]["token"]
r("/api/kasse/buchen", {"positionen": [{"artikel_id": 3, "menge": 2}]}, gt)
print("Gast zahlt sofort per PayPal:", r("/api/kasse/paypal-gemeldet", {"betrag": "4"}, gt)[1])
pr = r("/api/admin/dashboard", None, vt)[1]["pruefung_offen"]
print("Prüfliste:", [(z["zahlart"], z["betrag_cent"], z["b_vorname"]) for z in pr])
print("abhaken:", r(f"/api/admin/zahlung/{pr[0]['id']}/geprueft", {}, vt)[0])
kb = r("/api/admin/kassenblatt", None, vt)[1]
print("Kassenblatt PayPal-Zahlungen (unbar):", [(z["zahlart"], z["betrag_cent"]) for z in kb["zahlungen"] if z["zahlart"] == "paypal"])
print("Prüfkette:", r("/api/admin/pruefen", None, at)[1]["ok"])
