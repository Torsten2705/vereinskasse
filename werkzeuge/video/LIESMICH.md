# Erklärvideo neu erzeugen (macOS)

Das Erklärvideo („So funktioniert's“, ca. 4:20 min, Full HD, Stimme Helena (natürliche Siri-Stimme), Untertitel) entsteht vollautomatisch
aus der laufenden Demo-Kasse. Nötig: macOS mit Google Chrome und den Xcode-Befehlszeilenwerkzeugen (für `swift`).

1. Demo-Kasse frisch starten und vorbereiten (aus dem Projektordner):
   ```bash
   VEREINSKASSE_DB=/tmp/videodemo/test.db python3 server.py --demo --port 8099
   ```
   In der Verwaltung (Admin 1001 / PIN 1357): Vereinsname setzen, Logo hochladen, PayPal.me-Name `BEISPIEL`
   (zeigt nur einen Hinweis-QR-Code, kein echtes Konto). Das Logo zusätzlich als `werkzeuge/video/logo.png` ablegen.
2. Im Ordner `werkzeuge/video`:
   ```bash
   python3 aufnahmen.py      # Full-HD-Bildschirmfotos der Kasse und Verwaltung → bilder/
   python3 tafeln.py         # Titel-, Kapitel-, Vorteile- und Finanzamt-Tafeln → bilder/
   swiftc -O helena.swift -o helena   # Sprachausgabe mit der Siri-Stimme Helena
   python3 drehbuch.py       # Sprechertext je Satz (Helena), Musik, ton.wav + zeitplan.json
   swiftc -O video.swift -o videorenderer && ./videorenderer zeitplan.json ton.wav erklaervideo.mp4
   swiftc -O werkzeug.swift -o werkzeug
   ./werkzeug klein erklaervideo.mp4 erklaervideo_hd.mp4 1920 1080 2500000     # ca. 85 MB
   ./werkzeug klein erklaervideo.mp4 erklaervideo_klein.mp4 1280 720 600000    # ca. 24 MB
   ```
   Kontrollbilder aus einem fertigen Video: `./werkzeug bilder erklaervideo.mp4 ordner 10,60,120`.
   Einzelbilder vor dem Rendern prüfen: `./videorenderer zeitplan.json ton.wav ordner 6,40,75`.

Sprechertexte und Bildfolge stehen in `drehbuch.py` (Liste `SZENEN`). Wird die Kasse geändert, `aufnahmen.py`
anpassen, falls sich Knöpfe oder Abläufe ändern.
