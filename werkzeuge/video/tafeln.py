"""Rendert die Infotafeln (tafeln.html) als Full-HD-Bilder nach bilder/."""
import os, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(__file__))
from cdp import Chrome

HIER = os.path.dirname(os.path.abspath(__file__))
ZIEL = os.path.join(HIER, "bilder")
LOGO = "file://" + os.path.join(HIER, "logo.png")
c = Chrome(os.path.join(HIER, "chrome-profil-tafeln"), port=9334)


def tafel(name, **params):
    url = "file://" + os.path.join(HIER, "tafeln.html") + "?" + urllib.parse.urlencode({"logo": LOGO, **params})
    c.oeffnen(url, 0.3)
    c.js("await document.fonts.ready; await new Promise(r => setTimeout(r, 150)); return 1;")
    c.foto(os.path.join(ZIEL, name + ".png"))
    print("  ", name)


c.oeffnen("file://" + os.path.join(HIER, "tafeln.html") + "?tafel=titel", 2.5)   # Schriften laden
tafel("t_titel", tafel="titel")
for i in range(0, 7):
    tafel(f"t_vorteile_{i}", tafel="vorteile", schritt=i)
for i in range(0, 7):
    tafel(f"t_recht_{i}", tafel="recht", schritt=i)
tafel("t_kap1", tafel="kapitel", nr="1", titel="Am Tresen", unter="Anmelden, scannen, buchen")
tafel("t_kap2", tafel="kapitel", nr="2", titel="Bezahlen", unter="Bar oder per PayPal")
tafel("t_kap3", tafel="kapitel", nr="3", titel="Für Vorstand und Kassenwart", unter="Überblick, Barkasse, Kassenblatt")
tafel("t_kap4", tafel="kapitel", nr="4", titel="Finanzamt und Steuern", unter="Was die Kasse für die Nachvollziehbarkeit tut")
tafel("t_ende", tafel="ende")
c.schliessen()
