"""Kleiner QR-Code-Erzeuger (Byte-Modus, Fehlerkorrektur M, Version 1–10) ohne Fremdbibliotheken.

Nach dem Verfahren der QR-Norm ISO/IEC 18004 (angelehnt an Project Nayuki „QR Code generator“).
Ausgabe als Modul-Matrix oder als SVG. Reicht für Links bis gut 200 Zeichen.
"""

# Fehlerkorrektur-Stufe M, Versionen 1..10
_ECC_JE_BLOCK = [None, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26]
_BLOECKE = [None, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5]
_FORMAT_M = 0  # Format-Bits der Stufe M


def _roh_module(ver):
    erg = (16 * ver + 128) * ver + 64
    if ver >= 2:
        n = ver // 7 + 2
        erg -= (25 * n - 10) * n - 55
        if ver >= 7:
            erg -= 36
    return erg


def _daten_kapazitaet(ver):
    return _roh_module(ver) // 8 - _ECC_JE_BLOCK[ver] * _BLOECKE[ver]


def _gf_mul(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_teiler(grad):
    erg = [0] * (grad - 1) + [1]
    wurzel = 1
    for _ in range(grad):
        for j in range(grad):
            erg[j] = _gf_mul(erg[j], wurzel)
            if j + 1 < grad:
                erg[j] ^= erg[j + 1]
        wurzel = _gf_mul(wurzel, 0x02)
    return erg


def _rs_rest(daten, teiler):
    erg = [0] * len(teiler)
    for b in daten:
        faktor = b ^ erg.pop(0)
        erg.append(0)
        for i, koeff in enumerate(teiler):
            erg[i] ^= _gf_mul(koeff, faktor)
    return erg


def _ausrichtung(ver, groesse):
    if ver == 1:
        return []
    n = ver // 7 + 2
    schritt = (ver * 8 + n * 3 + 5) // (n * 4 - 4) * 2
    erg = [groesse - 7 - i * schritt for i in range(n - 1)] + [6]
    return list(reversed(erg))


def erzeugen(text):
    """Gibt die QR-Matrix (Liste von Listen mit bool, True = dunkel) zurück."""
    daten = text.encode("utf-8")
    ver = next((v for v in range(1, 11) if 4 + (8 if v <= 9 else 16) + 8 * len(daten) <= _daten_kapazitaet(v) * 8), None)
    if ver is None:
        raise ValueError("Text zu lang für den QR-Code (max. ca. 200 Zeichen).")
    kap = _daten_kapazitaet(ver) * 8

    # Bitstrom: Modus 0100, Zeichenzahl, Daten, Abschluss, Füllbytes
    bits = []
    def anh(wert, n):
        bits.extend((wert >> i) & 1 for i in reversed(range(n)))
    anh(0b0100, 4)
    anh(len(daten), 8 if ver <= 9 else 16)
    for b in daten:
        anh(b, 8)
    anh(0, min(4, kap - len(bits)))
    anh(0, -len(bits) % 8)
    fuell = 0xEC
    while len(bits) < kap:
        anh(fuell, 8)
        fuell ^= 0xEC ^ 0x11
    codew = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]

    # Blöcke mit Fehlerkorrektur, dann verschränken
    n_bl, ecc_len = _BLOECKE[ver], _ECC_JE_BLOCK[ver]
    roh = _roh_module(ver) // 8
    n_kurz = n_bl - roh % n_bl
    kurz_len = roh // n_bl
    teiler = _rs_teiler(ecc_len)
    bloecke, k = [], 0
    for i in range(n_bl):
        d = codew[k:k + kurz_len - ecc_len + (0 if i < n_kurz else 1)]
        k += len(d)
        e = _rs_rest(d, teiler)
        if i < n_kurz:
            d = d + [0]
        bloecke.append(d + e)
    alle = []
    for i in range(len(bloecke[0])):
        for j, bl in enumerate(bloecke):
            if i != kurz_len - ecc_len or j >= n_kurz:
                alle.append(bl[i])

    g = ver * 4 + 17
    mod = [[False] * g for _ in range(g)]
    fkt = [[False] * g for _ in range(g)]

    def setze(x, y, dunkel):
        mod[y][x] = dunkel
        fkt[y][x] = True

    for i in range(g):
        setze(6, i, i % 2 == 0)
        setze(i, 6, i % 2 == 0)
    for (cx, cy) in ((3, 3), (g - 4, 3), (3, g - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if 0 <= x < g and 0 <= y < g:
                    setze(x, y, max(abs(dx), abs(dy)) not in (2, 4))
    pos = _ausrichtung(ver, g)
    for i, a in enumerate(pos):
        for j, b in enumerate(pos):
            if (i == 0 and j == 0) or (i == 0 and j == len(pos) - 1) or (i == len(pos) - 1 and j == 0):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    setze(a + dx, b + dy, max(abs(dx), abs(dy)) != 1)

    def format_setzen(maske):
        d = _FORMAT_M << 3 | maske
        rest = d
        for _ in range(10):
            rest = (rest << 1) ^ ((rest >> 9) * 0x537)
        fb = (d << 10 | rest) ^ 0x5412
        bit = lambda i: (fb >> i) & 1 == 1
        for i in range(6):
            setze(8, i, bit(i))
        setze(8, 7, bit(6)); setze(8, 8, bit(7)); setze(7, 8, bit(8))
        for i in range(9, 15):
            setze(14 - i, 8, bit(i))
        for i in range(8):
            setze(g - 1 - i, 8, bit(i))
        for i in range(8, 15):
            setze(8, g - 15 + i, bit(i))
        setze(8, g - 8, True)

    format_setzen(0)   # reserviert die Bereiche
    if ver >= 7:
        rest = ver
        for _ in range(12):
            rest = (rest << 1) ^ ((rest >> 11) * 0x1F25)
        vb = ver << 12 | rest
        for i in range(18):
            b = (vb >> i) & 1 == 1
            a, c = g - 11 + i % 3, i // 3
            setze(a, c, b)
            setze(c, a, b)

    # Daten im Zickzack eintragen
    i = 0
    rechts = g - 1
    while rechts >= 1:
        if rechts == 6:
            rechts = 5
        for vert in range(g):
            for j in range(2):
                x = rechts - j
                hoch = ((rechts + 1) & 2) == 0
                y = (g - 1 - vert) if hoch else vert
                if not fkt[y][x] and i < len(alle) * 8:
                    mod[y][x] = (alle[i >> 3] >> (7 - (i & 7))) & 1 == 1
                    i += 1
        rechts -= 2

    masken = [
        lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
        lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
        lambda x, y: x * y % 2 + x * y % 3 == 0, lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
        lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
    ]

    def anwenden(m):
        for y in range(g):
            for x in range(g):
                if not fkt[y][x] and masken[m](x, y):
                    mod[y][x] = not mod[y][x]

    def strafe():
        s = 0
        for zeilen in (mod, [list(z) for z in zip(*mod)]):
            for z in zeilen:
                lauf, farbe = 0, None
                for v in z + [None]:
                    if v == farbe:
                        lauf += 1
                    else:
                        if lauf >= 5:
                            s += lauf - 2
                        lauf, farbe = 1, v
        for y in range(g - 1):
            for x in range(g - 1):
                if mod[y][x] == mod[y][x + 1] == mod[y + 1][x] == mod[y + 1][x + 1]:
                    s += 3
        dunkel = sum(sum(z) for z in mod)
        s += (abs(dunkel * 20 - g * g * 10) + g * g - 1) // (g * g) * 10 - 10 if dunkel * 20 != g * g * 10 else 0
        return s

    beste, beste_s = 0, None
    for m in range(8):
        anwenden(m); format_setzen(m)
        s = strafe()
        if beste_s is None or s < beste_s:
            beste, beste_s = m, s
        anwenden(m)   # XOR erneut = rückgängig
    anwenden(beste); format_setzen(beste)
    return mod


def svg(text, rand=4):
    m = erzeugen(text)
    g = len(m)
    pfad = "".join(f"M{x + rand},{y + rand}h1v1h-1z" for y in range(g) for x in range(g) if m[y][x])
    gesamt = g + 2 * rand
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {gesamt} {gesamt}" shape-rendering="crispEdges" '
            f'role="img" aria-label="QR-Code"><rect width="100%" height="100%" fill="#fff"/><path d="{pfad}" fill="#000"/></svg>')
