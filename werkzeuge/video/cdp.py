"""Minimaler Chrome-DevTools-Client (nur Standardbibliothek): Seiten steuern und Bildschirmfotos machen."""
import base64, json, os, socket, struct, subprocess, time, urllib.request

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


class WebSocket:
    def __init__(self, url):
        host_port, pfad = url[len("ws://"):].split("/", 1)
        host, port = host_port.split(":")
        self.s = socket.create_connection((host, int(port)))
        schluessel = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /{pfad} HTTP/1.1\r\nHost: {host_port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {schluessel}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        antwort = b""
        while b"\r\n\r\n" not in antwort:
            antwort += self.s.recv(4096)
        assert b" 101 " in antwort.split(b"\r\n")[0], antwort
        self.rest = antwort.split(b"\r\n\r\n", 1)[1]

    def _lesen(self, n):
        while len(self.rest) < n:
            teil = self.s.recv(1 << 20)
            if not teil:
                raise ConnectionError("Verbindung geschlossen")
            self.rest += teil
        d, self.rest = self.rest[:n], self.rest[n:]
        return d

    def senden(self, text):
        daten = text.encode()
        kopf = bytes([0x81])
        n = len(daten)
        if n < 126:
            kopf += bytes([0x80 | n])
        elif n < 65536:
            kopf += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            kopf += bytes([0x80 | 127]) + struct.pack(">Q", n)
        maske = os.urandom(4)
        self.s.sendall(kopf + maske + bytes(b ^ maske[i % 4] for i, b in enumerate(daten)))

    def empfangen(self):
        nachricht = b""
        while True:
            b1, b2 = self._lesen(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._lesen(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._lesen(8))[0]
            nachricht += self._lesen(n)
            if b1 & 0x80:
                return nachricht.decode()


class Chrome:
    def __init__(self, profil, port=9333, breite=1280, hoehe=720, faktor=1.5):
        self.proz = subprocess.Popen([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
                                      f"--remote-debugging-port={port}", f"--user-data-dir={profil}",
                                      f"--window-size={breite},{hoehe}", "about:blank"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                ziele = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
                seite = next(z for z in ziele if z["type"] == "page")
                break
            except Exception:
                time.sleep(0.2)
        self.ws = WebSocket(seite["webSocketDebuggerUrl"])
        self.nr = 0
        self.befehl("Page.enable")
        self.befehl("Emulation.setDeviceMetricsOverride", width=breite, height=hoehe, deviceScaleFactor=faktor, mobile=False)

    def befehl(self, methode, **params):
        self.nr += 1
        self.ws.senden(json.dumps({"id": self.nr, "method": methode, "params": params}))
        while True:
            m = json.loads(self.ws.empfangen())
            if m.get("id") == self.nr:
                if "error" in m:
                    raise RuntimeError(f"{methode}: {m['error']}")
                return m.get("result", {})

    def js(self, ausdruck):
        r = self.befehl("Runtime.evaluate", expression=f"(async () => {{ {ausdruck} }})()", awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", r["exceptionDetails"]))
        return r.get("result", {}).get("value")

    def oeffnen(self, url, warten=1.2):
        self.befehl("Page.navigate", url=url)
        time.sleep(warten)

    def foto(self, datei):
        daten = self.befehl("Page.captureScreenshot", format="png")["data"]
        with open(datei, "wb") as f:
            f.write(base64.b64decode(daten))

    def schliessen(self):
        self.proz.terminate()
