"""Drehbuch des Erklärvideos: Szenen, Sprechertext (Stimme Anna), Bildfolge, Tipp-Animationen.
Erzeugt ton/*.wav je Satz, ton.wav (Sprache + Musik gemischt) und zeitplan.json für den Video-Renderer."""
import array, json, math, os, re, subprocess, wave

HIER = os.path.dirname(os.path.abspath(__file__))
BILDER = os.path.join(HIER, "bilder")
TON = os.path.join(HIER, "ton")
os.makedirs(TON, exist_ok=True)
RATE = 44100
tipps = json.load(open(os.path.join(BILDER, "tipps.json")))

# Aussprache-Hilfen nur für die Sprachausgabe (Untertitel bleiben unverändert)
AUSSPRACHE = [("PBC", "P B C"), ("TSE", "T S E"), ("PIN", "Pin"), ("Gast-PIN", "Gast-Pin"), ("QR-Code", "Q R Code"),
              ("‚", ""), ("‘", ""), ("“", ""), ("„", "")]

# Jede Szene: Sätze + Bilder. "ab" = Index des Satzes, mit dem das Bild erscheint.
# "tipp_vorher": Tipp-Kreis am Ende des vorigen Bildes (Position vom vorigen Bildschirm).
# "hinweis": pulsierender Kreis auf diesem Bild.
SZENEN = [
    {"saetze": ["Willkommen bei der neuen Vereinskasse des PBC Gelnhausen!",
                "In wenigen Minuten zeigen wir dir, wie sie funktioniert und warum sie uns allen das Vereinsleben leichter macht."],
     "bilder": [{"bild": "t_titel", "ab": 0}]},
    {"saetze": ["Was bringt uns die neue Kasse?",
                "Erstens: keine Strichliste mehr. Chip oder PIN, Getränk scannen, fertig.",
                "Zweitens: Jeder hat seinen eigenen Deckel und sieht jederzeit, was er verzehrt hat.",
                "Drittens: Bezahlt wird bequem bar oder per PayPal.",
                "Viertens: Das Lager führt sich von selbst, so bestellen wir rechtzeitig nach.",
                "Fünftens: Der Vorstand spart sich viel Arbeit, Kassenblatt und Berichte gibt es auf Knopfdruck.",
                "Und sechstens: Alles ist lückenlos und nachvollziehbar dokumentiert. Das ist wichtig fürs Finanzamt."],
     "bilder": [{"bild": f"t_vorteile_{i}", "ab": i} for i in range(7)]},
    {"saetze": ["Teil eins: am Tresen."], "bilder": [{"bild": "t_kap1", "ab": 0}]},
    {"saetze": ["Zum Anmelden hältst du einfach deinen Chip an den Leser.",
                "Chip vergessen? Kein Problem: Tippe auf ‚Ohne Chip‘ und gib deine vierstellige PIN ein."],
     "bilder": [{"bild": "k01_start", "ab": 0, "hinweis": tipps["k01_start"]},
                {"bild": "k02_pin", "ab": 1, "hinweis": tipps["k02_pin"]}]},
    {"saetze": ["Jetzt scannst du den Barcode deines Getränks.",
                "Jeder Artikel landet im Warenkorb, mit Preis und Summe.",
                "Bratwurst, Pommes oder Kaffee findest du rechts als Schnelltaste."],
     "bilder": [{"bild": "k03_leer", "ab": 0}, {"bild": "k04_pils", "ab": 0.5}, {"bild": "k05_cola", "ab": 1},
                {"bild": "k06_wurst", "ab": 2.4, "tipp_vorher": tipps["k06_wurst"]}]},
    {"saetze": ["Ein Tipp auf ‚Auf meinen Deckel buchen‘, und fertig.",
                "Noch schneller geht's, wenn du deinen Chip ein zweites Mal vorhältst. Dann wird gebucht und du bist gleich abgemeldet."],
     "bilder": [{"bild": "k07_gebucht", "ab": 0.3, "tipp_vorher": tipps["k07_gebucht"]}]},
    {"saetze": ["Unter ‚Mein Konto‘ siehst du jederzeit, was du wann verzehrt hast.",
                "Seit der letzten Abrechnung, pro Monat oder fürs ganze Jahr."],
     "bilder": [{"bild": "k03_leer", "ab": 0}, {"bild": "k08_konto", "ab": 0.35, "tipp_vorher": tipps["k08_konto"]}]},
    {"saetze": ["Praktisch für Feste: Mit ‚Runde ausgeben‘ bestellst du gleich für die ganze Gruppe.",
                "Der Vorstand bucht Freigetränke direkt als Bewirtung auf ein Vereinskonto.",
                "Und dank Jugendschutz gibt es Bier und Schnaps nur im passenden Alter."],
     "bilder": [{"bild": "k15_bewirtung", "ab": 0, "hinweis": tipps["k15_bewirtung"]}]},
    {"saetze": ["Teil zwei: bezahlen."], "bilder": [{"bild": "t_kap2", "ab": 0}]},
    {"saetze": ["Tippe auf ‚Deckel bezahlen‘ und bestätige den Betrag.",
                "Bei Barzahlung nimmt ein Vorstandsmitglied das Geld entgegen und bestätigt mit seinem Chip.",
                "Fertig, dein Deckel ist ausgeglichen."],
     "bilder": [{"bild": "k03_leer", "ab": 0}, {"bild": "k09_betrag", "ab": 0.3, "tipp_vorher": tipps["k09_betrag"]},
                {"bild": "k10_zahlart", "ab": 0.75, "tipp_vorher": tipps["k10_zahlart"]},
                {"bild": "k12_vorstand", "ab": 1, "tipp_vorher": tipps["k12_vorstand"]},
                {"bild": "k13_bezahlt", "ab": 2}]},
    {"saetze": ["Oder du zahlst per PayPal.",
                "Den QR-Code mit dem Handy scannen, der Betrag ist schon eingetragen.",
                "Zahlung abschließen, ‚Ich habe bezahlt‘ antippen, und der Vorstand bestätigt den Eingang."],
     "bilder": [{"bild": "k10_zahlart", "ab": 0}, {"bild": "k11_paypal", "ab": 0.6, "tipp_vorher": tipps["k11_paypal"]}]},
    {"saetze": ["Gäste bekommen von dir eine eigene Gast-PIN.",
                "Sie buchen zum Gastpreis auf ihren eigenen Deckel und bezahlen am Ende selbst, auch wenn gerade kein Vorstand da ist."],
     "bilder": [{"bild": "k03_leer", "ab": 0}, {"bild": "k14_gast", "ab": 0.4, "tipp_vorher": tipps["k14_gast"]}]},
    {"saetze": ["Teil drei: für Vorstand und Kassenwart."], "bilder": [{"bild": "t_kap3", "ab": 0}]},
    {"saetze": ["Die Verwaltung zeigt auf einen Blick: offene Deckel, Umsatz, Bargeld in der Kasse und was nachbestellt werden muss.",
                "Gemeldete PayPal-Zahlungen bestätigt der Vorstand hier mit einem Klick."],
     "bilder": [{"bild": "a01_uebersicht", "ab": 0}]},
    {"saetze": ["Am Ende des Abends wird das Bargeld gezählt, und die Kasse vergleicht sofort mit dem Soll-Bestand.",
                "Das Kassenblatt für den Kassenwart ist mit einem Klick gedruckt."],
     "bilder": [{"bild": "a02_abschluss", "ab": 0}, {"bild": "a05_kassenblatt", "ab": 1}]},
    {"saetze": ["Teil vier: Finanzamt und Steuern."], "bilder": [{"bild": "t_kap4", "ab": 0}]},
    {"saetze": ["Das ist besonders wichtig.",
                "Erstens: Was gebucht ist, kann nicht mehr verändert oder gelöscht werden.",
                "Zweitens: Korrekturen gehen nur als Storno, mit Begründung und lückenlos nachvollziehbar.",
                "Drittens: Eine digitale Prüfkette verbindet jede Buchung mit der vorherigen. Jede nachträgliche Änderung fällt sofort auf.",
                "Viertens: Alle Daten werden täglich gesichert, zehn Jahre aufbewahrt und lassen sich für Steuerberater und Betriebsprüfung exportieren.",
                "Fünftens: Umsatz nach Steuersatz, Bewirtung und Startgelder sind sauber getrennt.",
                "Ob wir zusätzlich eine zertifizierte Sicherheitseinrichtung brauchen, die sogenannte TSE, klären wir gemeinsam mit unserem Steuerberater."],
     "bilder": [{"bild": f"t_recht_{i}", "ab": i} for i in range(7)]},
    {"saetze": ["In der Verwaltung siehst du jede Buchung mit Zeitpunkt und wer sie erfasst hat, auch jedes Storno mit seinem Grund.",
                "Und ein Klick prüft, ob alles unverändert ist."],
     "bilder": [{"bild": "a03_journal", "ab": 0}, {"bild": "a04_berichte", "ab": 1, "hinweis": tipps["a04_berichte"]}]},
    {"saetze": ["Die neue Vereinskasse: einfach für alle, sauber für den Verein.",
                "Fragen? Sprich uns vom Vorstand gerne an.",
                "Und jetzt: Gut Stoß!"],
     "bilder": [{"bild": "t_ende", "ab": 0}]},
]

VOR, LUECKE, NACH = 0.5, 0.35, 0.9   # Sekunden: vor dem ersten Satz, zwischen Sätzen, nach der Szene


def sprechen(text, datei):
    s = text
    for alt, neu in AUSSPRACHE:
        s = s.replace(alt, neu)
    subprocess.run(["say", "-v", "Anna", "-r", "168", "-o", datei, "--file-format=WAVE", f"--data-format=LEI16@{RATE}", s], check=True)
    with wave.open(datei) as w:
        return w.getnframes() / w.getframerate()


zeit = 0.0
zeitplan = {"szenen": [], "bilder": [], "untertitel": [], "sprache": []}
for si, sz in enumerate(SZENEN):
    start = zeit
    satz_start = []
    t = zeit + VOR
    for ti, satz in enumerate(sz["saetze"]):
        datei = os.path.join(TON, f"s{si:02d}_{ti}.wav")
        dauer = sprechen(satz, datei)
        satz_start.append(t)
        zeitplan["untertitel"].append({"text": satz, "von": t, "bis": t + dauer})
        zeitplan["sprache"].append({"datei": datei, "start": t, "dauer": dauer})
        t += dauer + LUECKE
    ende = t - LUECKE + NACH
    satz_start.append(ende)

    def zu_zeit(ab):   # Satzindex (auch Bruchteil) → Sekunde
        i = int(ab)
        return satz_start[i] + (satz_start[i + 1] - satz_start[i]) * (ab - i) if i < len(satz_start) - 1 else ende
    for bi, b in enumerate(sz["bilder"]):
        von = start if bi == 0 else zu_zeit(b["ab"])
        bis = ende if bi == len(sz["bilder"]) - 1 else zu_zeit(sz["bilder"][bi + 1]["ab"])
        zeitplan["bilder"].append({"bild": os.path.join(BILDER, b["bild"] + ".png"), "von": von, "bis": bis,
                                   "tipp_vorher": b.get("tipp_vorher"), "hinweis": b.get("hinweis"),
                                   "tafel": b["bild"].startswith("t_")})
    zeitplan["szenen"].append({"von": start, "bis": ende})
    zeit = ende
    print(f"Szene {si + 1:2d}: {start:6.1f}–{ende:6.1f} s  ({len(sz['saetze'])} Sätze)")
zeitplan["dauer"] = zeit
print(f"Gesamtlänge: {zeit:.1f} s = {int(zeit // 60)}:{int(zeit % 60):02d} min")

# ------------------------------------------------------------------ Ton: Sprache + leise Musik mit Ducking
n = int(math.ceil(zeit * RATE)) + RATE
sprache = array.array("f", bytes(4 * n))
for s in zeitplan["sprache"]:
    with wave.open(s["datei"]) as w:
        werte = array.array("h", w.readframes(w.getnframes()))
    o = int(s["start"] * RATE)
    for i, v in enumerate(werte):
        sprache[o + i] += v / 32768.0

# Musik: ruhige Akkordfläche (C – Am – F – G), 4 s je Akkord, als Schleife
akkorde = [[261.63, 329.63, 392.00], [220.00, 261.63, 329.63], [174.61, 220.00, 261.63], [196.00, 246.94, 293.66]]
schleife_len = 16 * RATE
schleife = array.array("f", bytes(4 * schleife_len))
for ai, akk in enumerate(akkorde):
    o = ai * 4 * RATE
    for i in range(4 * RATE):
        t = i / RATE
        huelle = min(1.0, t / 0.8) * min(1.0, (4 - t) / 0.8)
        v = 0.0
        for f in akk:
            v += math.sin(2 * math.pi * f * t) + 0.3 * math.sin(2 * math.pi * f * 2 * t + 0.5) + 0.5 * math.sin(2 * math.pi * f / 2 * t)
        schleife[o + i] = v * huelle / 9.0

# Ducking: Musik leiser, solange gesprochen wird (weich überblendet)
ziel_laut = array.array("f", [0.16]) * n
for s in zeitplan["sprache"]:
    a, b = int((s["start"] - 0.3) * RATE), int((s["start"] + s["dauer"] + 0.3) * RATE)
    for i in range(max(0, a), min(n, b)):
        ziel_laut[i] = 0.06
laut, glatt = 0.16, 1 / (0.25 * RATE)
ausgabe = array.array("h", bytes(2 * n))
for i in range(n):
    laut += (ziel_laut[i] - laut) * glatt * 3
    blende = min(1.0, i / (2 * RATE), (n - i) / (3 * RATE))
    v = sprache[i] * 0.95 + schleife[i % schleife_len] * laut * blende
    ausgabe[i] = int(max(-1.0, min(1.0, v)) * 32767)
with wave.open(os.path.join(HIER, "ton.wav"), "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
    w.writeframes(ausgabe.tobytes())
json.dump(zeitplan, open(os.path.join(HIER, "zeitplan.json"), "w"), indent=1, ensure_ascii=False)
print("ton.wav und zeitplan.json geschrieben")
