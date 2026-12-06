// Vereinskasse – Erweiterungen der Verwaltung:
// Barkasse & Tagesabschluss, Statistik, Vereinskonten, Gutschriften, Startgelder,
// Barcode-Etiketten und Einstellungen für Deckel-Limit, Beleg, Sicherung und E-Mail.
// Wird nach admin.js geladen und nutzt dessen Hilfsfunktionen (api, dialog, drucken, …).
"use strict";

const STUECKELUNG = [[50000, "500 €"], [20000, "200 €"], [10000, "100 €"], [5000, "50 €"], [2000, "20 €"], [1000, "10 €"], [500, "5 €"],
  [200, "2 €"], [100, "1 €"], [50, "50 ct"], [20, "20 ct"], [10, "10 ct"], [5, "5 ct"], [2, "2 ct"], [1, "1 ct"]];
const BARKASSE_TYP = { ausgabe: "Ausgabe", einlage: "Einlage", entnahme: "Entnahme", storno: "Storno" };
const WOCHENTAGE = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];

Object.assign(AKTIONEN, {
  austritt: "Austritt (Daten gelöscht)", datenauskunft: "Datenauskunft erstellt", gaeste_angelegt: "Gastzugänge angelegt",
  gast_ausgegeben: "Gast-PIN ausgegeben", gast_freigegeben: "Gastzugang beendet", gastzahlung_geprueft: "Gastzahlung geprüft",
  barkasse_ausgabe: "Barkasse: Ausgabe", barkasse_einlage: "Barkasse: Einlage", barkasse_entnahme: "Barkasse: Entnahme",
  barkasse_storno: "Barkasse: Storno", kassenabschluss: "Tagesabschluss", barcodes_vergeben: "Interne Barcodes vergeben",
  backup_extern: "Externe Sicherung", kontoauszuege_versendet: "Kontoauszüge versendet", logo_geaendert: "Logo geändert",
  logo_entfernt: "Logo entfernt",
});

function vorstandOderAdmin() { return ich && (ich.rolle === "vorstand" || ich.rolle === "admin"); }
const balken = (wert, max) => `<div class="balken"><span style="width:${max ? Math.max(2, Math.round(wert / max * 100)) : 0}%"></span></div>`;

// ================================================================ Barkasse und Tagesabschluss
SEITEN.barkasse = async (el) => {
  const b = await api(`/api/admin/barkasse?von=${heute().slice(0, 5)}01-01&bis=${heute()}`);
  el.innerHTML = `
  <div class="kpis">
    <div class="karte kpi"><div class="bez">Bargeld in der Kasse laut System</div><div class="wert">${euro(b.soll_cent)}</div>
      <div class="gedimmt" style="font-size:.85rem">Letzter Abschluss + Barzahlungen + Einlagen − Ausgaben − Entnahmen</div></div>
    <div class="karte kpi"><div class="bez">Letzter Tagesabschluss</div><div class="wert">${b.abschluesse[0] ? euro(b.abschluesse[0].ist_cent) : "—"}</div>
      <div class="gedimmt" style="font-size:.85rem">${b.abschluesse[0] ? zeit(b.abschluesse[0].zeit) + (b.abschluesse[0].differenz_cent ? " · Differenz " + euro(b.abschluesse[0].differenz_cent) : " · ohne Differenz") : "Noch keiner"}</div></div>
  </div>
  <div class="werkzeuge">
    <button class="btn primaer" id="k-abschluss">🧮 Tagesabschluss (Geld zählen)</button>
    <button class="btn" data-bewegung="ausgabe">− Ausgabe erfassen</button>
    <button class="btn" data-bewegung="einlage">+ Einlage (z. B. Wechselgeld)</button>
    <button class="btn" data-bewegung="entnahme">− Entnahme (z. B. Bankeinzahlung)</button>
  </div>
  <div class="karte tabelle-wrap"><h2>Bewegungen der Barkasse (dieses Jahr)</h2>
    <table><thead><tr><th>Nr.</th><th>Datum</th><th>Art</th><th>Zweck</th><th>Empfänger</th><th>Beleg</th><th class="r">Betrag</th><th>Erfasst von</th><th></th></tr></thead><tbody>
    ${b.eintraege.map((e) => `<tr class="${e.storniert_durch ? "storniert" : ""}"><td>K${e.id}</td><td>${datum(e.datum)}</td>
      <td><span class="marke ${e.typ === "einlage" ? "ok" : e.typ === "storno" ? "rot" : ""}">${BARKASSE_TYP[e.typ]}</span></td>
      <td>${esc(e.zweck)}</td><td>${esc(e.empfaenger || "")}</td><td>${esc(e.beleg_nr || "")}</td>
      <td class="r ${e.betrag_cent < 0 ? "pos" : "neg"}">${euro(e.betrag_cent)}</td><td><small>${esc(e.vorname || "")} ${esc(e.nachname || "")}</small></td>
      <td>${!e.storniert_durch && e.typ !== "storno" ? `<button class="btn klein gefahr" data-storno="${e.id}">Storno</button>` : ""}</td></tr>`).join("")
      || '<tr><td colspan="9" class="gedimmt">Noch keine Ausgaben, Einlagen oder Entnahmen.</td></tr>'}
    </tbody></table></div>
  <div class="karte tabelle-wrap"><h2>Tagesabschlüsse</h2>
    <table><thead><tr><th>Nr.</th><th>Zeit</th><th class="r">Soll</th><th class="r">Gezählt</th><th class="r">Differenz</th><th>Erklärung</th><th>Von</th></tr></thead><tbody>
    ${b.abschluesse.map((a) => `<tr><td>A${a.id}</td><td>${zeit(a.zeit)}</td><td class="r">${euro(a.soll_cent)}</td><td class="r">${euro(a.ist_cent)}</td>
      <td class="r ${a.differenz_cent ? "pos" : ""}">${euro(a.differenz_cent)}</td><td>${esc(a.notiz || "")}</td><td><small>${esc(a.vorname || "")} ${esc(a.nachname || "")}</small></td></tr>`).join("")
      || '<tr><td colspan="7" class="gedimmt">Noch kein Tagesabschluss.</td></tr>'}
    </tbody></table>
    <p class="gedimmt">Tipp: Am Ende jedes Abends Geld zählen und den Abschluss buchen. Der erste Abschluss legt den Anfangsbestand fest.</p></div>`;

  el.querySelectorAll("[data-bewegung]").forEach((knopf) => (knopf.onclick = () => {
    const typ = knopf.dataset.bewegung;
    dialog(`${BARKASSE_TYP[typ]} erfassen`, [
      { typ: "info", html: `<p>Bargeld laut System: <b>${euro(b.soll_cent)}</b></p>` },
      { name: "betrag", label: "Betrag in €", typ: "betrag", pflicht: true },
      { name: "datum", label: "Datum", typ: "datum", wert: heute() },
      { name: "zweck", label: typ === "ausgabe" ? "Wofür? (z. B. Eiswürfel, Reinigungsmittel)" : typ === "einlage" ? "Woher? (z. B. Wechselgeld von der Bank)" : "Wohin? (z. B. Einzahlung auf das Vereinskonto)", voll: true, pflicht: true },
      ...(typ === "ausgabe" ? [{ name: "empfaenger", label: "Empfänger / Geschäft" }, { name: "beleg_nr", label: "Beleg- oder Rechnungsnummer" }] : []),
    ], async (d) => { await api("/api/admin/barkasse", { ...d, typ }); toast("Gebucht.", true); neuLaden(); }, "Buchen");
  }));
  el.querySelectorAll("[data-storno]").forEach((knopf) => (knopf.onclick = () => dialog(`Eintrag K${knopf.dataset.storno} stornieren`, [
    { name: "grund", label: "Grund (Pflicht)", voll: true, pflicht: true },
  ], async (d) => { await api(`/api/admin/barkasse/${knopf.dataset.storno}/storno`, d); toast("Storniert.", true); neuLaden(); }, "Stornieren")));
  $("#k-abschluss").onclick = () => tagesabschlussDialog(b.soll_cent);
};

function tagesabschlussDialog(soll) {
  dialog("Tagesabschluss – Bargeld zählen", [
    { typ: "info", html: `<p>Zähle das Bargeld in der Kasse und trage die Anzahl je Schein und Münze ein.</p>
      <div class="zaehl-raster">${STUECKELUNG.map(([w, t]) => `<label>${t}<input type="number" min="0" step="1" data-wert="${w}" inputmode="numeric" placeholder="0"></label>`).join("")}</div>
      <p class="zaehl-summe">Gezählt: <b id="z-ist">0,00 €</b> · Soll laut System: <b>${euro(soll)}</b> · Differenz: <b id="z-diff">${euro(-soll)}</b></p>` },
    { name: "notiz", label: "Erklärung (Pflicht bei Differenz)", voll: true },
  ], async (d) => {
    const zaehlung = {};
    $("#dialog-form").querySelectorAll("[data-wert]").forEach((f) => { if (+f.value) zaehlung[f.dataset.wert] = +f.value; });
    if (!Object.keys(zaehlung).length && !confirm("Die Kasse ist leer (0,00 €)? Abschluss trotzdem buchen?")) throw new Error("Bitte die Zählung eintragen.");
    const r = await api("/api/admin/kassenabschluss", { zaehlung: Object.keys(zaehlung).length ? zaehlung : { 1: 0 }, notiz: d.notiz });
    toast(r.differenz_cent ? `Abschluss gebucht. Differenz ${euro(r.differenz_cent)}.` : "Abschluss gebucht, Kasse stimmt.", true); neuLaden();
  }, "Abschluss buchen");
  const f = $("#dialog-form");
  f.addEventListener("input", () => {
    let ist = 0;
    f.querySelectorAll("[data-wert]").forEach((e) => (ist += (+e.dataset.wert) * (+e.value || 0)));
    $("#z-ist").textContent = euro(ist);
    $("#z-diff").textContent = euro(ist - soll);
    $("#z-diff").style.color = ist === soll ? "var(--akzent)" : "var(--gefahr)";
  });
}

// ================================================================ Statistik
SEITEN.statistik = async (el) => {
  el.innerHTML = `<div class="karte"><div class="werkzeuge">
    <label>Von<input type="date" id="s-von" value="${heute().slice(0, 5)}01-01"></label>
    <label>Bis<input type="date" id="s-bis" value="${heute()}"></label>
    <button class="btn primaer" id="s-zeigen">Anzeigen</button>
    <span class="gedimmt">Umsatz ohne Vereinsbewirtung</span></div></div><div id="s-inhalt"></div>`;
  const zeigen = async () => {
    const d = await api(`/api/admin/statistik?von=${$("#s-von").value}&bis=${$("#s-bis").value}`);
    const maxTop = Math.max(0, ...d.top.map((t) => t.menge));
    const tage = [1, 2, 3, 4, 5, 6, 0].map((t) => ({ t, w: (d.wochentag.find((x) => x.tag === t) || {}).betrag_cent || 0 }));
    const maxTag = Math.max(0, ...tage.map((x) => x.w));
    const maxStd = Math.max(0, ...d.stunde.map((x) => x.betrag_cent));
    const maxMon = Math.max(0, ...d.monat.map((x) => x.betrag_cent));
    $("#s-inhalt").innerHTML = `<div class="zwei">
      <div class="karte"><h2>Meistverkaufte Artikel</h2><table class="statistik"><tbody>
        ${d.top.map((t) => `<tr><td>${esc(t.artikelname)}</td><td style="width:45%">${balken(t.menge, maxTop)}</td><td class="r">${t.menge}×</td><td class="r">${euro(t.betrag_cent)}</td></tr>`).join("")
          || '<tr><td class="gedimmt">Keine Verkäufe im Zeitraum.</td></tr>'}</tbody></table></div>
      <div class="karte"><h2>Umsatz nach Wochentag</h2><table class="statistik"><tbody>
        ${tage.map((x) => `<tr><td style="width:3rem">${WOCHENTAGE[x.t]}</td><td style="width:60%">${balken(x.w, maxTag)}</td><td class="r">${euro(x.w)}</td></tr>`).join("")}</tbody></table>
        <h2 style="margin-top:1rem">Umsatz nach Uhrzeit</h2><table class="statistik"><tbody>
        ${d.stunde.map((x) => `<tr><td style="width:5rem">${String(x.stunde).padStart(2, "0")}–${String(x.stunde + 1).padStart(2, "0")} Uhr</td><td style="width:60%">${balken(x.betrag_cent, maxStd)}</td><td class="r">${euro(x.betrag_cent)}</td></tr>`).join("")
          || '<tr><td class="gedimmt">—</td></tr>'}</tbody></table></div>
    </div>
    <div class="zwei">
      <div class="karte"><h2>Umsatz der letzten 12 Monate</h2><table class="statistik"><tbody>
        ${d.monat.map((x) => `<tr><td style="width:6rem">${x.monat.slice(5)}/${x.monat.slice(0, 4)}</td><td style="width:60%">${balken(x.betrag_cent, maxMon)}</td><td class="r">${euro(x.betrag_cent)}</td></tr>`).join("")
          || '<tr><td class="gedimmt">—</td></tr>'}</tbody></table></div>
      <div class="karte"><h2>Einkaufshilfe</h2>
        <p class="gedimmt" style="margin-top:0">Verbrauch im Zeitraum (inkl. Bewirtung) und wie lange der Bestand bei diesem Tempo noch reicht.</p>
        <table><thead><tr><th>Artikel</th><th class="r">Verbrauch</th><th class="r">je 30 Tage</th><th class="r">Bestand</th><th class="r">reicht ca.</th></tr></thead><tbody>
        ${d.einkauf.map((x) => { const tage = x.pro_30_tage > 0 ? Math.floor(x.bestand / x.pro_30_tage * 30) : null;
          return `<tr class="${tage !== null && tage < 14 ? "knapp" : ""}"><td>${esc(x.name)}</td><td class="r">${x.verbrauch}</td><td class="r">${String(x.pro_30_tage).replace(".", ",")}</td>
            <td class="r">${x.bestand}</td><td class="r">${tage === null ? "—" : tage + " Tage"}</td></tr>`; }).join("") || '<tr><td colspan="5" class="gedimmt">Kein Verbrauch im Zeitraum.</td></tr>'}
        </tbody></table></div>
    </div>`;
  };
  $("#s-zeigen").onclick = zeigen;
  await zeigen();
};

// ================================================================ Mitglieder: Vereinskonten, Gutschrift, Startgeld
const mitgliederSeiteBasis = SEITEN.mitglieder;
SEITEN.mitglieder = async (el) => {
  await mitgliederSeiteBasis(el);
  const alle = await api("/api/admin/mitglieder");
  const konten = alle.filter((m) => m.rolle === "konto");
  const personen = alle.filter((m) => m.rolle !== "konto" && m.rolle !== "gast" && !m.ausgetreten_am && m.aktiv);
  const admin = ich.rolle === "admin";
  // Zusätzliche Knöpfe oben
  const leiste = el.querySelector(".werkzeuge");
  leiste.insertAdjacentHTML("beforeend", `<button class="btn" id="x-gutschrift">🎁 Gutschrift / Freigetränk</button>
    <button class="btn" id="x-startgeld">🎱 Startgeld buchen</button>`);
  // Vereinskonten
  el.insertAdjacentHTML("beforeend", `
  <div class="werkzeuge" style="margin-top:.5rem"><h2 style="margin:0">Vereinskonten</h2><span class="platz"></span>
    ${admin ? '<button class="btn" id="x-konto-neu">+ Vereinskonto anlegen</button>' : ""}</div>
  <p class="gedimmt" style="margin:0">Auf Vereinskonten bucht der Vorstand an der Kasse Bewirtung (z. B. Freibier beim Sommerfest). Sie zählen nicht zum Umsatz
    und tauchen nicht bei den offenen Deckeln auf. Der Betrag zeigt, was der Verein ausgegeben hat.</p>
  <div class="karte tabelle-wrap"><table><thead><tr><th>Nr.</th><th>Bezeichnung</th><th class="r">Bewirtung gesamt</th><th></th></tr></thead><tbody id="x-konten">
    ${konten.map((k) => `<tr class="${k.aktiv ? "" : "inaktiv"}"><td>${esc(k.mitgliedsnr)}</td><td>${esc(k.vorname)} ${esc(k.nachname)}</td><td class="r">${euro(k.saldo_cent)}</td>
      <td class="r"><button class="btn klein" data-konto="${k.id}">Kontoauszug</button>${admin ? ` <button class="btn klein" data-bearbeiten="${k.id}">Bearbeiten</button>` : ""}</td></tr>`).join("")}
  </tbody></table></div>`);
  $("#x-konten").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const k = konten.find((x) => x.id === +(b.dataset.konto || b.dataset.bearbeiten));
    if (b.dataset.konto) kontoauszugDialog(k);
    if (b.dataset.bearbeiten) vereinskontoDialog(k);
  };
  if (admin) $("#x-konto-neu").onclick = () => vereinskontoDialog();
  $("#x-gutschrift").onclick = () => gutschriftDialog(personen, konten.filter((k) => k.aktiv));
  $("#x-startgeld").onclick = () => startgeldDialog(personen);
};

function vereinskontoDialog(k) {
  const nr = k?.mitgliedsnr || "V" + String(Date.now() % 1000).padStart(3, "0");
  dialog(k ? "Vereinskonto bearbeiten" : "Neues Vereinskonto", [
    { name: "mitgliedsnr", label: "Kontonummer", wert: nr, pflicht: true },
    { name: "nachname", label: "Bezeichnung (z. B. Sommerfest 2027, Helfer)", wert: k?.nachname, pflicht: true },
    { name: "aktiv", label: "Aktiv (an der Kasse auswählbar)", typ: "check", wert: k ? k.aktiv : true, voll: true },
  ], async (d) => {
    await api(k ? `/api/admin/mitglieder/${k.id}` : "/api/admin/mitglieder", { ...d, vorname: "Verein", rolle: "konto" });
    toast("Gespeichert.", true); neuLaden();
  });
}

function gutschriftDialog(personen, konten) {
  dialog("Gutschrift / Freigetränk", [
    { typ: "info", html: "<p>Das Mitglied bekommt den Betrag auf seinem Deckel gutgeschrieben, z. B. als Dank für Helfer. Der Betrag wird dem gewählten Vereinskonto belastet.</p>" },
    { name: "mitglied_id", label: "Mitglied", typ: "select", optionen: personen.map((m) => [m.id, `${m.nachname}, ${m.vorname} (${m.mitgliedsnr})`]), voll: true },
    { name: "betrag", label: "Betrag in €", typ: "betrag", pflicht: true },
    { name: "konto_id", label: "Zu Lasten von", typ: "select", optionen: konten.map((k) => [k.id, `${k.vorname} ${k.nachname}`]) },
    { name: "grund", label: "Grund (z. B. Helfer Sommerfest)", voll: true, pflicht: true },
  ], async (d) => { const r = await api("/api/admin/gutschrift", d); toast(`Gutgeschrieben. Neuer Deckel: ${euro(r.saldo_cent)}`, true); neuLaden(); }, "Gutschreiben");
}

function startgeldDialog(personen) {
  dialog("Startgeld buchen", [
    { name: "turnier", label: "Turnier (z. B. 9-Ball Hausturnier)", voll: true, pflicht: true },
    { name: "betrag", label: "Startgeld je Teilnehmer in €", typ: "betrag", pflicht: true },
    { typ: "info", html: `<p style="margin:.25rem 0">Teilnehmer auswählen:</p><input id="sg-suche" placeholder="Suchen …" style="width:100%;margin-bottom:.5rem">
      <div class="teilnehmer">${personen.map((m) => `<label class="check" data-name="${esc((m.vorname + " " + m.nachname + " " + m.mitgliedsnr).toLowerCase())}">
        <input type="checkbox" value="${m.id}"> ${esc(m.nachname)}, ${esc(m.vorname)}</label>`).join("")}</div>
      <p class="gedimmt" id="sg-zahl">0 ausgewählt</p>` },
  ], async (d) => {
    const ids = [...$("#dialog-form").querySelectorAll(".teilnehmer input:checked")].map((c) => +c.value);
    if (!ids.length) throw new Error("Bitte mindestens einen Teilnehmer auswählen.");
    const r = await api("/api/admin/startgeld", { ...d, mitglied_ids: ids });
    toast(`Startgeld für ${r.anzahl} Teilnehmer gebucht.`, true); neuLaden();
  }, "Buchen");
  const f = $("#dialog-form");
  $("#sg-suche").oninput = (e) => f.querySelectorAll(".teilnehmer label").forEach((l) => (l.hidden = !l.dataset.name.includes(e.target.value.toLowerCase())));
  f.addEventListener("change", () => ($("#sg-zahl").textContent = `${f.querySelectorAll(".teilnehmer input:checked").length} ausgewählt`));
}

// ================================================================ Artikel: Barcode-Etiketten
const artikelSeiteBasis = SEITEN.artikel;
SEITEN.artikel = async (el) => {
  await artikelSeiteBasis(el);
  el.querySelector(".werkzeuge").insertAdjacentHTML("beforeend", '<button class="btn" id="x-etiketten">🏷 Etiketten drucken</button>');
  $("#x-etiketten").onclick = etikettenDialog;
};

async function etikettenDialog() {
  let artikel = await api("/api/admin/artikel");
  const ohne = artikel.filter((a) => a.aktiv && !a.barcode);
  if (ohne.length && confirm(`${ohne.length} Artikel haben noch keinen Barcode (${ohne.map((a) => a.name).join(", ")}).\n\n` +
      "Jetzt interne Barcodes vergeben? Danach lassen sie sich auch scannen.")) {
    const r = await api("/api/admin/artikel/barcodes-vergeben", {});
    toast(`${r.vergeben.length} Barcodes vergeben.`, true);
    artikel = await api("/api/admin/artikel");
  }
  const mitCode = artikel.filter((a) => a.aktiv && a.barcode);
  dialog("Barcode-Etiketten drucken", [
    { typ: "info", html: `<p>Druckt Etiketten (A4, 3 × 8) mit Name, Preis und Barcode. Standardmäßig für Artikel mit internem Barcode (beginnt mit 20).</p>
      <div class="teilnehmer">${mitCode.map((a) => `<label class="check"><input type="checkbox" value="${a.id}" ${a.barcode.startsWith("20") ? "checked" : ""}>
        ${esc(a.name)} <small class="gedimmt">${esc(a.barcode)}</small></label>`).join("") || '<p class="gedimmt">Keine Artikel mit Barcode.</p>'}</div>` },
    { name: "anzahl", label: "Etiketten je Artikel", typ: "zahl", wert: 1 },
  ], async (d) => {
    const ids = [...$("#dialog-form").querySelectorAll(".teilnehmer input:checked")].map((c) => +c.value);
    const liste = mitCode.filter((a) => ids.includes(a.id)).flatMap((a) => Array(Math.max(1, Math.min(24, +d.anzahl || 1))).fill(a));
    if (!liste.length) throw new Error("Bitte mindestens einen Artikel auswählen.");
    drucken(`<div class="etiketten">${liste.map((a) => `<div class="etikett"><b>${esc(a.name)}</b>
      <span>${euro(a.preis_mitglied_cent)} · Gast ${euro(a.preis_gast_cent)}</span>${barcodeSvg(a.barcode)}</div>`).join("")}</div>`);
  }, "Drucken");
}

// EAN-13 (bzw. EAN-8/sonstige Codes als Text) als SVG
function barcodeSvg(code) {
  if (!/^\d{13}$/.test(code)) return `<div class="code-text">${esc(code)}</div>`;
  const L = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"];
  const R = ["1110010", "1100110", "1101100", "1000010", "1011100", "1001110", "1010000", "1000100", "1001000", "1110100"];
  const G = R.map((r) => r.split("").reverse().join(""));
  const PARITAET = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"];
  const z = code.split("").map(Number);
  let bits = "101";
  for (let i = 1; i <= 6; i++) bits += (PARITAET[z[0]][i - 1] === "L" ? L : G)[z[i]];
  bits += "01010";
  for (let i = 7; i <= 12; i++) bits += R[z[i]];
  bits += "101";
  const rechtecke = [...bits].map((b, i) => (b === "1" ? `<rect x="${i + 7}" y="0" width="1" height="${[0, 1, 2, 45, 46, 47, 48, 49, 92, 93, 94].includes(i) ? 56 : 50}"/>` : "")).join("");
  return `<svg class="barcode" viewBox="0 0 109 64" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Barcode ${code}">
    <rect width="109" height="64" fill="#fff"/><g fill="#000">${rechtecke}</g>
    <g font-family="monospace" font-size="8" text-anchor="middle" fill="#000"><text x="3" y="62">${z[0]}</text>
    <text x="31" y="62" letter-spacing="2.2">${code.slice(1, 7)}</text><text x="77" y="62" letter-spacing="2.2">${code.slice(7)}</text></g></svg>`;
}

// ================================================================ Einstellungen: Kasse, Sicherung, E-Mail
const einstellungenSeiteBasis = SEITEN.einstellungen;
SEITEN.einstellungen = async (el) => {
  await einstellungenSeiteBasis(el);
  if (ich.rolle !== "admin") return;
  const e = await api("/api/admin/einstellungen");
  const vormonat = new Date(new Date().getFullYear(), new Date().getMonth() - 1, 1);
  const vonVM = vormonat.toLocaleDateString("sv-SE"), bisVM = new Date(new Date().getFullYear(), new Date().getMonth(), 0).toLocaleDateString("sv-SE");
  el.insertAdjacentHTML("beforeend", `<div class="zwei" style="align-items:start">
    <form class="karte" id="x-kasse" style="display:flex;flex-direction:column;gap:.75rem">
      <h2>Kasse</h2>
      <label>Deckel-Limit je Mitglied in € (0 = kein Limit)<input name="deckel_limit_euro" inputmode="decimal" value="${esc(e.deckel_limit_euro)}"></label>
      <p class="gedimmt" style="margin:0">Ist das Limit erreicht, bucht die Kasse erst nach einer Zahlung wieder. Für einzelne Mitglieder lässt sich ein eigenes Limit eintragen.</p>
      <label>Beleg an der Kasse<select name="beleg_modus">
        ${[["aus", "Kein Beleg"], ["frage", "Auf Wunsch (Knopf „Beleg drucken“)"], ["immer", "Immer automatisch drucken"]].map(([w, t]) => `<option value="${w}" ${e.beleg_modus === w ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      <p class="gedimmt" style="margin:0">Für einen Bondrucker (80 mm) Chromium mit <code>--kiosk-printing</code> starten, dann druckt die Kasse ohne Rückfrage.</p>
      <label>PayPal.me-Name des Vereins (leer = PayPal an der Kasse ausgeblendet)<input name="paypal_me" value="${esc(e.paypal_me)}" placeholder="z. B. PBCGelnhausen"></label>
      <label class="check"><input type="checkbox" name="paypal_sofort" ${e.paypal_sofort === "1" ? "checked" : ""}>
        PayPal-Zahlungen sofort gutschreiben (sonst erst, wenn ein Vorstand den Eingang bestätigt)</label>
      <p class="gedimmt" style="margin:0">Der Name ist der Teil nach <code>paypal.me/</code>. Für Vorführungen „BEISPIEL“ eintragen: Dann zeigt der QR-Code nur einen Hinweis und kein Konto.</p>
      <div><button class="btn primaer">Speichern</button></div>
    </form>
    <form class="karte" id="x-sicherung" style="display:flex;flex-direction:column;gap:.75rem">
      <h2>Zusätzliche Sicherung</h2>
      <label>Ordner auf USB-Stick oder Netzlaufwerk<input name="backup_ziel" value="${esc(e.backup_ziel)}" placeholder="z. B. /media/pi/USB-STICK"></label>
      <p class="gedimmt" style="margin:0">Einmal pro Stunde wird die Tagessicherung samt PIN-Schlüssel und Logo dorthin kopiert.
        Zuletzt: <b>${e.backup_extern_zuletzt ? zeit(e.backup_extern_zuletzt) : "noch nie"}</b></p>
      <div class="werkzeuge"><button class="btn primaer">Speichern</button><button type="button" class="btn" id="x-sichern">Jetzt sichern</button></div>
    </form>
  </div>
  <form class="karte" id="x-mail" style="display:flex;flex-direction:column;gap:.75rem;max-width:900px">
    <h2>Kontoauszug per E-Mail</h2>
    <p class="gedimmt" style="margin:0">Mitglieder mit E-Mail-Adresse bekommen ihren Kontoauszug zugeschickt. Die Zugangsdaten gibt es beim E-Mail-Anbieter des Vereins.</p>
    <div class="zwei" style="gap:.75rem">
      <label>Mailserver (SMTP)<input name="smtp_server" value="${esc(e.smtp_server)}" placeholder="z. B. smtp.web.de"></label>
      <label>Port<input name="smtp_port" value="${esc(e.smtp_port)}" inputmode="numeric"></label>
      <label>Benutzername<input name="smtp_benutzer" value="${esc(e.smtp_benutzer)}" autocomplete="off"></label>
      <label>Passwort<input name="smtp_passwort" type="password" autocomplete="new-password" placeholder="${e.smtp_passwort_gesetzt ? "gespeichert – leer lassen zum Behalten" : ""}"></label>
      <label>Absender-Adresse<input name="smtp_absender" value="${esc(e.smtp_absender)}"></label>
      <label class="check" style="align-self:end"><input type="checkbox" name="smtp_tls" ${e.smtp_tls === "1" ? "checked" : ""}> Verschlüsselt (STARTTLS)</label>
    </div>
    <label class="check"><input type="checkbox" name="mail_automatisch" ${e.mail_automatisch === "1" ? "checked" : ""}>
      Am 1. jedes Monats den Kontoauszug des Vormonats automatisch versenden</label>
    <div class="werkzeuge"><button class="btn primaer">Speichern</button>
      <button type="button" class="btn" id="x-testmail">Testmail senden</button>
      <button type="button" class="btn" id="x-versand">Kontoauszüge jetzt versenden …</button></div>
  </form>`);

  const speichern = async (form, extra = {}) => {
    const d = Object.fromEntries(new FormData(form));
    form.querySelectorAll("input[type=checkbox]").forEach((c) => (d[c.name] = c.checked ? "1" : "0"));
    try { await api("/api/admin/einstellungen", { ...d, ...extra }); toast("Gespeichert.", true); } catch (err) { toast(err.message); }
  };
  ["#x-kasse", "#x-sicherung", "#x-mail"].forEach((id) => ($(id).onsubmit = (ev) => { ev.preventDefault(); speichern(ev.target); }));
  $("#x-sichern").onclick = async () => {
    await speichern($("#x-sicherung"));
    try { const r = await api("/api/admin/backup-extern", {}); toast(r.meldung, true); } catch (err) { toast(err.message); }
  };
  $("#x-testmail").onclick = () => dialog("Testmail senden", [{ name: "an", label: "An (E-Mail-Adresse)", voll: true, pflicht: true }],
    async (d) => { await speichern($("#x-mail")); await api("/api/admin/mail/test", d); toast("Testmail gesendet.", true); }, "Senden");
  $("#x-versand").onclick = () => dialog("Kontoauszüge versenden", [
    { typ: "info", html: "<p>Alle Mitglieder mit E-Mail-Adresse, die im Zeitraum gebucht haben oder einen offenen Betrag haben, bekommen ihren Kontoauszug.</p>" },
    { name: "von", label: "Von", typ: "datum", wert: vonVM }, { name: "bis", label: "Bis", typ: "datum", wert: bisVM },
  ], async (d) => {
    const r = await api("/api/admin/mail/kontoauszuege", d);
    toast(`${r.gesendet} gesendet, ${r.uebersprungen} ohne Buchungen übersprungen${r.fehler.length ? ", " + r.fehler.length + " Fehler: " + r.fehler[0] : ""}.`, !r.fehler.length);
  }, "Versenden");
};
