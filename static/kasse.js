// Vereinskasse – Kassenoberfläche
// Chip-Leser und Barcodescanner arbeiten als USB-Tastatur: Sie "tippen" den Code und drücken Enter.
"use strict";

const $ = (s) => document.querySelector(s);
const euro = (c) => (c / 100).toLocaleString("de-DE", { style: "currency", currency: "EUR" });
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (z) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[z]));

let token = null, mitglied = null, saldo = 0, warenkorb = [], modus = "start";
let info = { timeout: 60, schnelltasten: [] };
let np = null;                 // Kontext des Nummernblocks
let zahlBetrag = 0;
let letzteAktivitaet = Date.now();
let scanPuffer = "";
let fertigTimer = null;
let runde = 1;              // "Runde ausgeben": Anzahl Personen
let letzterBeleg = null;    // für "Beleg drucken"
let fertigDanach = null;    // was nach der Bestätigungsseite passiert

// ---------------------------------------------------------------- API
async function api(pfad, daten) {
  const opt = { method: daten === undefined ? "GET" : "POST", headers: { "Content-Type": "application/json" } };
  if (token) opt.headers["X-Token"] = token;
  if (daten !== undefined) opt.body = JSON.stringify(daten);
  const r = await fetch(pfad, opt);
  const j = await r.json().catch(() => ({ fehler: "Keine Verbindung zum Server" }));
  if (!r.ok) {
    if (r.status === 401 && token && pfad !== "/api/kasse/bezahlen" && pfad !== "/api/kasse/pin") { zuruecksetzen(); }
    throw new Error(j.fehler || "Fehler");
  }
  return j;
}

// ---------------------------------------------------------------- Töne
let audio;
function ton(ok = true) {
  try {
    audio = audio || new (window.AudioContext || window.webkitAudioContext)();
    const o = audio.createOscillator(), g = audio.createGain();
    o.frequency.value = ok ? 1200 : 220; o.type = ok ? "sine" : "square";
    g.gain.value = 0.08; o.connect(g); g.connect(audio.destination);
    o.start(); o.stop(audio.currentTime + (ok ? 0.08 : 0.3));
  } catch (_) { /* kein Ton möglich */ }
}

function toast(text, ok = false) {
  const t = $("#toast");
  t.textContent = text; t.className = "toast" + (ok ? " ok" : ""); t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), ok ? 2000 : 3500);
  if (!ok) ton(false);
}

// ---------------------------------------------------------------- Bildschirme
function zeige(name) {
  modus = name;
  document.querySelectorAll(".screen").forEach((s) => s.classList.toggle("aktiv", s.id === "s-" + name));
  letzteAktivitaet = Date.now();
}

function zuruecksetzen() {
  token = null; mitglied = null; saldo = 0; warenkorb = []; np = null; runde = 1;
  $("#gast-toggle").checked = false;
  $("#bewirtung-toggle").checked = false;
  clearTimeout(fertigTimer);
  zeige("start");
}

async function abmelden() {
  if (token) { try { await api("/api/kasse/logout", {}); } catch (_) {} }
  zuruecksetzen();
}

function hauptZeigen() {
  $("#h-name").textContent = `${mitglied.vorname} ${mitglied.nachname}`;
  $("#h-saldo").textContent = euro(saldo) + (mitglied.limit_cent ? ` (Limit ${euro(mitglied.limit_cent)})` : "");
  $("#gast-schalter").hidden = mitglied.rolle === "gast";
  $("#btn-gast").hidden = mitglied.rolle === "gast";
  // Bewirtung: nur Vorstand/Admin dürfen auf ein Vereinskonto buchen
  const darfBewirten = ["vorstand", "admin"].includes(mitglied.rolle) && (info.vereinskonten || []).length > 0;
  $("#bewirtung-schalter").hidden = !darfBewirten;
  if (darfBewirten) $("#bewirtung-konto").innerHTML = info.vereinskonten.map((k) => `<option value="${k.id}">${esc(k.vorname)} ${esc(k.nachname)}</option>`).join("");
  renderWarenkorb();
  renderSchnelltasten();
  zeige("haupt");
}

function fertig(titel, text, danach = zuruecksetzen, beleg = null) {
  $("#f-titel").textContent = titel; $("#f-text").textContent = text;
  letzterBeleg = beleg; fertigDanach = danach;
  const modus = info.beleg_modus || "frage";
  $("#f-beleg").hidden = !(beleg && modus === "frage");
  zeige("fertig"); ton(true);
  if (beleg && modus === "immer") belegDrucken(beleg);
  fertigTimer = setTimeout(danach, beleg && modus === "frage" ? 6000 : 3500);
}

// ---------------------------------------------------------------- Beleg
function belegDrucken(b) {
  if (!b) return;
  const z = (t) => new Date(t).toLocaleString("de-DE", { dateStyle: "medium", timeStyle: "short" });
  $("#beleg").innerHTML = `<h3>${esc(b.vereinsname)}</h3>
    <div class="mitte">${esc(b.titel)} · Nr. ${esc(b.bon_nr)}<br>${z(b.zeit)}<br>${esc(b.kunde)}</div>
    <div class="linie"></div>
    <table>${b.positionen.map((p) => `<tr><td>${p.menge ? p.menge + "× " : ""}${esc(p.name)}${p.gast ? " (Gast)" : ""}</td>
      <td class="r">${euro(p.betrag_cent)}</td></tr>`).join("")}
    <tr><td colspan="2"><div class="linie"></div></td></tr>
    <tr class="summe-zeile"><td>Summe</td><td class="r">${euro(b.summe_cent)}</td></tr>
    ${b.mwst.map((m) => `<tr><td>enth. ${String(m.satz).replace(".", ",")} % MwSt</td><td class="r">${euro(m.steuer_cent)}</td></tr>`).join("")}</table>
    <div class="linie"></div>
    <div class="mitte">${b.titel === "Quittung" ? "Betrag dankend erhalten." : b.titel === "Bewirtungsbeleg" ? "Als Vereinsbewirtung gebucht." : "Auf den Deckel gebucht."}${b.notiz ? "<br>" + esc(b.notiz) : ""}</div>`;
  setTimeout(() => window.print(), 50);
}

// ---------------------------------------------------------------- Anmeldung
async function nachLogin(r) {
  token = r.token; mitglied = r.mitglied; saldo = r.saldo_cent; warenkorb = [];
  ton(true);
  if (r.pin_setzen) {
    numpad({ zweck: "pin-neu", titel: "Bitte eigene 4-stellige PIN festlegen",
      hinweis: "Die PIN brauchst du, wenn du deinen Chip einmal nicht dabei hast.", maske: true, max: 4 });
  } else {
    hauptZeigen();
  }
}

async function chipLogin(code) {
  try { await nachLogin(await api("/api/kasse/login", { chip: code })); }
  catch (e) { toast(e.message); }
}

// ---------------------------------------------------------------- Nummernblock
function numpad(kontext) {
  scanPuffer = "";
  np = Object.assign({ wert: "", maske: false, max: 10, komma: false }, kontext);
  $("#np-titel").textContent = np.titel;
  $("#np-hinweis").textContent = np.hinweis || "";
  $("#np-komma").hidden = !np.komma;
  renderNumpad();
  zeige("numpad");
}

function renderNumpad() {
  const w = np.wert;
  $("#np-anzeige").textContent = np.maske ? "●".repeat(w.length) : (np.komma ? (w || "0") + " €" : w);
}

function npTaste(t, vonTastatur = false) {
  letzteAktivitaet = Date.now();
  if (!np) return;
  if (t === "zurueck") np.wert = np.wert.slice(0, -1);
  else if (t === "ok") return npOk();
  else if (t === ",") { if (np.komma && !np.wert.includes(",")) np.wert += np.wert ? "," : "0,"; }
  else if (np.wert.length < np.max) {
    if (np.komma && np.wert.includes(",") && np.wert.split(",")[1].length >= 2) return;
    np.wert += t;
  }
  renderNumpad();
  if (np.maske && np.wert.length === np.max && !vonTastatur) setTimeout(npOk, 150);
}

async function npOk() {
  const k = np, w = k.wert;
  if (!w) return;
  try {
    switch (k.zweck) {
      case "login-pin":
        return await nachLogin(await api("/api/kasse/login", { pin: w }));
      case "pin-alt":
        return numpad({ zweck: "pin-neu", titel: "Neue PIN", maske: true, max: 4, alt: w });
      case "pin-neu":
        if (w.length !== 4) return toast("Die PIN muss 4 Ziffern haben.");
        return numpad({ zweck: "pin-neu2", titel: "Neue PIN wiederholen", maske: true, max: 4, neu: w, alt: k.alt });
      case "pin-neu2":
        if (w !== k.neu) { toast("Die PINs stimmen nicht überein. Bitte neu eingeben."); return numpad({ zweck: "pin-neu", titel: "Neue PIN", maske: true, max: 4, alt: k.alt }); }
        await api("/api/kasse/pin", { pin: w, alter_pin: k.alt });
        mitglied.pin_gesetzt = true;
        toast("PIN gespeichert.", true);
        return hauptZeigen();
      case "betrag": {
        zahlBetrag = Math.round(parseFloat(w.replace(",", ".")) * 100);
        if (!(zahlBetrag > 0)) return toast("Bitte einen Betrag eingeben.");
        $("#v-betrag").textContent = euro(zahlBetrag);
        $("#za-betrag").textContent = euro(zahlBetrag);
        return zeige(info.paypal_aktiv ? "zahlart" : "vorstand");
      }
      case "vorstand-pin":
        return vorstandBestaetigt({ pin: w });
      case "runde": {
        const n = parseInt(w, 10);
        if (!(n >= 2 && n <= 50)) return toast("Bitte 2 bis 50 Personen eingeben.");
        runde = n;
        warenkorb.forEach((p) => (p.menge *= n));
        return hauptZeigen();
      }
    }
  } catch (e) {
    toast(e.message);
    if (k.zweck === "pin-neu2" && k.alt && e.message.includes("Alte PIN")) return hauptZeigen();
    if (k.zweck === "pin-neu2") return numpad({ zweck: "pin-neu", titel: "Neue PIN", maske: true, max: 4, alt: k.alt });
    if (k.zweck === "pin-alt") return hauptZeigen();
    if (k.zweck === "login-pin" || k.zweck === "vorstand-pin") { k.wert = ""; np = k; renderNumpad(); zeige("numpad"); }
  }
}

function npAbbrechen() {
  const z = np && np.zweck;
  np = null;
  if (!token) return zuruecksetzen();
  if (z === "pin-neu" && !mitglied.pin_gesetzt) {
    toast("Ohne eigene PIN bitte beim nächsten Mal mit Chip anmelden.");
  }
  if (z === "vorstand-pin") return zeige("vorstand");
  hauptZeigen();
}

// ---------------------------------------------------------------- Warenkorb
function preisVon(a, gast) { return gast ? a.preis_gast_cent : a.preis_mitglied_cent; }
function istGast() { return mitglied.rolle === "gast" || ($("#gast-toggle").checked && !bewirtungAktiv()); }
function bewirtungAktiv() { return $("#bewirtung-toggle").checked && !$("#bewirtung-schalter").hidden; }

function hinzufuegen(a) {
  const gast = istGast();
  const pos = warenkorb.find((p) => p.artikel.id === a.id && p.gast === gast);
  if (pos) pos.menge++; else warenkorb.push({ artikel: a, menge: 1, gast });
  if (a.bestand <= 0) toast(`Hinweis: Laut Lager ist „${a.name}“ nicht mehr vorrätig.`, false);
  else ton(true);
  renderWarenkorb();
}

function renderWarenkorb() {
  const ul = $("#wk-liste");
  ul.innerHTML = warenkorb.map((p, i) => `
    <li>
      <span>${esc(p.artikel.name)}${p.gast ? '<span class="gast">Gast</span>' : ""}</span>
      <span class="menge"><button data-minus="${i}">−</button><b>${p.menge}</b><button data-plus="${i}">+</button></span>
      <span class="preis">${euro(preisVon(p.artikel, p.gast) * p.menge)}</span>
      <button class="weg" data-weg="${i}" aria-label="Entfernen">✕</button>
    </li>`).join("");
  const summe = warenkorb.reduce((s, p) => s + preisVon(p.artikel, p.gast) * p.menge, 0);
  $("#wk-summe").textContent = euro(summe);
  $("#wk-leer").hidden = warenkorb.length > 0;
  $("#btn-buchen").disabled = warenkorb.length === 0;
  $("#btn-runde").disabled = warenkorb.length === 0 || runde > 1;
  $("#runde-info").textContent = runde > 1 ? `Runde für ${runde} Personen` : "";
  const bewirtung = $("#bewirtung-toggle").checked && !$("#bewirtung-schalter").hidden;
  $("#btn-buchen").textContent = bewirtung ? "Als Bewirtung buchen" : "Auf meinen Deckel buchen";
}

function renderSchnelltasten() {
  $("#schnelltasten").innerHTML = info.schnelltasten.map((a, i) => `
    <button class="kachel" data-schnell="${i}"><b>${esc(a.name)}</b>
    <span>${euro(a.preis_mitglied_cent)} · Gast ${euro(a.preis_gast_cent)}</span></button>`).join("")
    || '<p class="leer">Keine Schnelltasten angelegt.</p>';
}

async function buchen(danachAbmelden = false) {
  if (!warenkorb.length) return danachAbmelden ? abmelden() : undefined;
  try {
    const r = await api("/api/kasse/buchen", {
      positionen: warenkorb.map((p) => ({ artikel_id: p.artikel.id, menge: p.menge, gast: p.gast })),
      runde, konto_id: bewirtungAktiv() ? +$("#bewirtung-konto").value : null,
    });
    saldo = r.saldo_cent; warenkorb = []; runde = 1;
    $("#bewirtung-toggle").checked = false;
    const text = r.konto ? `${euro(r.summe_cent)} als Bewirtung auf „${r.konto}“ gebucht.`
                         : `${euro(r.summe_cent)} gebucht. Offener Deckel: ${euro(saldo)}`;
    if (danachAbmelden) {
      await api("/api/kasse/logout", {}).catch(() => {});
      fertig("Gebucht – bis bald!", text, zuruecksetzen, r.beleg);
    } else {
      fertig("Gebucht", text, abmelden, r.beleg);
    }
  } catch (e) { toast(e.message); }
}

// ---------------------------------------------------------------- Konto, Storno, Bezahlen
const TYP = { verkauf: "Kauf", storno: "Storno", zahlung: "Zahlung", zahlung_storno: "Zahlungsstorno", gutschrift: "Gutschrift", startgeld: "Startgeld" };

const ZEITRAUM = { offen: "Seit letzter Abrechnung", monat: "Dieser Monat", vormonat: "Letzter Monat", "3monate": "Letzte 3 Monate", jahr: "Dieses Jahr" };
const datumKurz = (d) => new Date(d + "T00:00").toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric" });
let kontoZeitraum = "offen";

async function kontoZeigen(zeitraum = kontoZeitraum) {
  kontoZeitraum = zeitraum;
  try {
    const k = await api("/api/kasse/konto?zeitraum=" + zeitraum);
    saldo = k.saldo_cent;
    $("#k-saldo").textContent = euro(saldo) + (k.paypal_offen_cent ? ` · PayPal gemeldet, noch nicht bestätigt: ${euro(k.paypal_offen_cent)}` : "");
    $("#btn-storno").hidden = !k.storno_moeglich;
    $("#btn-pin-aendern").hidden = mitglied.rolle === "gast";
    document.querySelectorAll("#k-zeitraeume button").forEach((b) => b.classList.toggle("aktiv", b.dataset.zeitraum === zeitraum));
    $("#k-zeitraum").textContent = k.von === k.bis ? datumKurz(k.von) : `${datumKurz(k.von)} – ${datumKurz(k.bis)}`;
    $("#k-verzehr").textContent = euro(k.verzehr_cent);
    $("#k-bezahlt").textContent = euro(k.bezahlt_cent);
    $("#k-artikel").innerHTML = k.artikel.map((a) => `<tr><td>${esc(a.artikelname)}${a.gastpreis ? " (Gast)" : ""}</td>
      <td class="r">${a.menge}×</td><td class="r">${euro(a.betrag_cent)}</td></tr>`).join("")
      + (k.artikel.length ? `<tr><th>Summe</th><th></th><th class="r">${euro(k.verzehr_cent)}</th></tr>` : '<tr><td colspan="3" class="leer">Nichts verzehrt in diesem Zeitraum.</td></tr>');

    // Buchungen nach Tagen gruppiert
    const tage = {};
    k.buchungen.forEach((b) => (tage[b.zeit.slice(0, 10)] ||= []).push(b));
    $("#k-liste").innerHTML = Object.entries(tage).map(([tag, liste]) => {
      const summe = liste.filter((b) => b.typ === "verkauf" || b.typ === "storno").reduce((s, b) => s + b.betrag_cent, 0);
      return `<div class="tag"><div class="tag-kopf"><span>${new Date(tag + "T00:00").toLocaleDateString("de-DE", { weekday: "long", day: "2-digit", month: "long", year: "numeric" })}</span>
        <span>${summe ? euro(summe) : ""}</span></div>
        ${liste.map((b) => `<div class="tag-zeile ${b.typ === "storno" ? "storno" : ""}">
          <span class="uhr">${b.zeit.slice(11, 16)}</span>
          <span>${b.typ === "zahlung" ? "💶 Zahlung (" + esc(b.zahlart) + ")" : b.typ === "zahlung_storno" ? "Zahlung storniert"
            : `${Math.abs(b.menge)}× ${esc(b.artikelname)}${b.gastpreis ? " (Gast)" : ""}${b.typ === "storno" ? " – storniert" : ""}`}</span>
          <span class="betrag ${b.betrag_cent < 0 ? "neg" : ""}">${euro(b.betrag_cent)}</span></div>`).join("")}</div>`;
    }).join("") || '<p class="leer">Keine Buchungen in diesem Zeitraum.</p>';

    if (modus !== "konto") zeige("konto");
  } catch (e) { toast(e.message); }
}

async function gastAusgeben() {
  if (!confirm("Einen Gastzugang für einen Vereinsgast ausgeben?")) return;
  try {
    const r = await api("/api/kasse/gast-ausgeben", {});
    $("#g-name").textContent = r.gast.name;
    $("#g-pin").textContent = r.gast.pin;
    ton(true);
    zeige("gast");
  } catch (e) { toast(e.message); }
}


async function stornoLetzte() {
  if (!confirm("Letzte Buchung wirklich stornieren?")) return;
  try {
    const r = await api("/api/kasse/storno-letzte", {});
    saldo = r.saldo_cent;
    toast("Letzte Buchung storniert.", true);
    kontoZeigen();
  } catch (e) { toast(e.message); }
}

function bezahlenStarten() {
  if (saldo <= 0) return toast("Dein Deckel ist bereits ausgeglichen.");
  const gast = mitglied.rolle === "gast";
  $("#v-text").textContent = gast ? "Ein Vereinsmitglied oder Vorstand nimmt das Bargeld entgegen und hält seinen Chip vor"
                                  : "Vorstandsmitglied: Bargeld entgegennehmen und Chip vorhalten";
  $("#v-hinweis").textContent = gast ? "Ist kein Vorstand da, darf jedes Mitglied bestätigen. Der Vorstand prüft die Zahlung später." : "";
  $("#v-pin-btn").textContent = gast ? "Ohne Chip: PIN des Mitglieds eingeben" : "Vorstand ohne Chip: PIN eingeben";
  numpad({ zweck: "betrag", titel: "Wie viel wird bar bezahlt?", hinweis: `Offener Deckel: ${euro(saldo)}`,
    wert: (saldo / 100).toFixed(2).replace(".", ","), komma: true, max: 8 });
}

// ---------------------------------------------------------------- PayPal
async function paypalZeigen() {
  try {
    const r = await api(`/api/kasse/paypal?betrag=${(zahlBetrag / 100).toFixed(2)}`);
    $("#p-qr").innerHTML = r.svg;
    $("#p-betrag").textContent = euro(r.betrag_cent);
    $("#p-beispiel").hidden = !r.beispiel;
    $("#p-hinweis").textContent = r.sofort
      ? "Die Zahlung wird sofort gutgeschrieben. Der Vorstand prüft den Eingang im PayPal-Konto."
      : "Dein Deckel wird ausgeglichen, sobald der Vorstand den Eingang im PayPal-Konto bestätigt hat.";
    zeige("paypal");
  } catch (e) { toast(e.message); }
}

async function paypalGemeldet() {
  if (!confirm(`Hast du ${euro(zahlBetrag)} per PayPal an den Verein gezahlt?`)) return;
  try {
    const r = await api("/api/kasse/paypal-gemeldet", { betrag: zahlBetrag / 100 });
    saldo = r.saldo_cent;
    if (r.gast_beendet) { token = null; return fertig("Danke für deinen Besuch!", "PayPal-Zahlung erhalten. Der Gastzugang ist beendet."); }
    fertig("Danke!", r.sofort
      ? `${euro(zahlBetrag)} per PayPal gutgeschrieben. Der Vorstand prüft den Eingang. Offener Deckel: ${euro(saldo)}`
      : `${euro(zahlBetrag)} per PayPal gemeldet. Sobald der Vorstand den Eingang bestätigt, ist dein Deckel ausgeglichen.`, hauptZeigen);
  } catch (e) { toast(e.message); }
}

async function vorstandBestaetigt(vorstand) {
  try {
    const r = await api("/api/kasse/bezahlen", { betrag: zahlBetrag / 100, zahlart: "bar", vorstand });
    saldo = r.saldo_cent;
    if (r.gast_beendet) {
      token = null;
      return fertig("Danke für deinen Besuch!", `${euro(zahlBetrag)} bar erhalten, bestätigt von ${r.bestaetigt_von}. Der Gastzugang ist beendet.`, zuruecksetzen, r.quittung);
    }
    fertig("Zahlung bestätigt", `${euro(zahlBetrag)} bar erhalten, bestätigt von ${r.bestaetigt_von}. ` +
      (saldo < 0 ? `Guthaben: ${euro(-saldo)}` : `Offener Deckel: ${euro(saldo)}`), hauptZeigen, r.quittung);
  } catch (e) {
    toast(e.message);
    zeige("vorstand");
  }
}

// ---------------------------------------------------------------- Scanner / Chip (Tastatur-Eingabe)
async function codeVerarbeiten(code) {
  if (!code) return;
  letzteAktivitaet = Date.now();
  if (modus === "start") return chipLogin(code);
  if (modus === "vorstand") return vorstandBestaetigt({ chip: code });
  if (modus === "haupt") {
    try {
      const r = await api("/api/kasse/scan", { code });
      if (r.typ === "artikel") hinzufuegen(r.artikel);
      else if (r.typ === "eigener_chip") buchen(true);
      else if (r.typ === "fremder_chip") toast("Das ist ein anderer Chip. Bitte zuerst abmelden.");
    } catch (e) { toast(e.message); }
  }
}

document.addEventListener("change", (e) => {
  if (e.target.id === "bewirtung-toggle" || e.target.id === "bewirtung-konto") {
    if (e.target.id === "bewirtung-toggle" && e.target.checked) $("#gast-toggle").checked = false;
    renderWarenkorb();
  }
  if (e.target.id === "gast-toggle" && e.target.checked) { $("#bewirtung-toggle").checked = false; renderWarenkorb(); }
});

document.addEventListener("keydown", (e) => {
  letzteAktivitaet = Date.now();
  if (modus === "numpad") {
    if (e.key.length === 1) scanPuffer += e.key;
    if (/^[0-9]$/.test(e.key)) npTaste(e.key, true);
    else if (e.key === "," || e.key === ".") npTaste(",", true);
    else if (e.key === "Backspace") npTaste("zurueck", true);
    else if (e.key === "Enter") {
      // Lange Eingabe + Enter = Chip wurde vorgehalten, während der PIN-Block offen war
      const code = scanPuffer.trim(); scanPuffer = "";
      if (code.length >= 6 && np && np.zweck === "login-pin") { np = null; chipLogin(code); }
      else if (code.length >= 6 && np && np.zweck === "vorstand-pin") { np = null; vorstandBestaetigt({ chip: code }); }
      else npOk();
    }
    else if (e.key === "Escape") npAbbrechen();
    e.preventDefault();
    return;
  }
  if (e.key === "Enter") { const c = scanPuffer.trim(); scanPuffer = ""; codeVerarbeiten(c); e.preventDefault(); }
  else if (e.key.length === 1) { scanPuffer += e.key; e.preventDefault(); }
});

// ---------------------------------------------------------------- Klicks
document.addEventListener("click", (e) => {
  letzteAktivitaet = Date.now();
  const t = e.target.closest("button, [data-aktion]");
  if (!t) return;
  if (t.dataset.np !== undefined) return npTaste(t.dataset.np);
  if (t.dataset.schnell !== undefined) return hinzufuegen(info.schnelltasten[+t.dataset.schnell]);
  if (t.dataset.plus !== undefined) { warenkorb[+t.dataset.plus].menge++; return renderWarenkorb(); }
  if (t.dataset.minus !== undefined) {
    const p = warenkorb[+t.dataset.minus];
    if (--p.menge <= 0) warenkorb.splice(+t.dataset.minus, 1);
    return renderWarenkorb();
  }
  if (t.dataset.zeitraum !== undefined) return kontoZeigen(t.dataset.zeitraum);
  if (t.dataset.weg !== undefined) { warenkorb.splice(+t.dataset.weg, 1); return renderWarenkorb(); }
  switch (t.dataset.aktion) {
    case "pin-login": return numpad({ zweck: "login-pin", titel: "Deine PIN eingeben", maske: true, max: 4 });
    case "np-abbrechen": return npAbbrechen();
    case "buchen": return buchen(false);
    case "abmelden":
      if (warenkorb.length && !confirm("Der Warenkorb ist noch nicht gebucht. Trotzdem abmelden und verwerfen?")) return;
      return abmelden();
    case "konto": return kontoZeigen("offen");
    case "zurueck": return hauptZeigen();
    case "storno": return stornoLetzte();
    case "bezahlen": return bezahlenStarten();
    case "vorstand-pin": return numpad({ zweck: "vorstand-pin", titel: mitglied.rolle === "gast" ? "PIN des bestätigenden Mitglieds" : "PIN Vorstand", maske: true, max: 4 });
    case "gast-ausgeben": return gastAusgeben();
    case "zahlart-bar": return zeige("vorstand");
    case "zahlart-paypal": return paypalZeigen();
    case "paypal-bezahlt": return paypalGemeldet();
    case "runde": return numpad({ zweck: "runde", titel: "Runde für wie viele Personen?",
      hinweis: "Jeder Artikel im Warenkorb wird so oft gebucht – alles auf deinen Deckel.", max: 2 });
    case "beleg-drucken":
      clearTimeout(fertigTimer);
      belegDrucken(letzterBeleg);
      $("#f-beleg").hidden = true;
      fertigTimer = setTimeout(fertigDanach || zuruecksetzen, 3000);
      return;
    case "pin-aendern":
      return numpad({ zweck: "pin-alt", titel: "Aktuelle PIN eingeben", maske: true, max: 4 });
  }
});

// ---------------------------------------------------------------- Automatische Abmeldung
// Nach Ablauf der Zeit wird ein gefüllter Warenkorb gebucht (die Ware wurde ja entnommen) und abgemeldet.
setInterval(() => {
  const hinweis = $("#timeout-hinweis");
  if (modus === "start" || modus === "fertig") { hinweis.hidden = true; return; }
  const grenze = modus === "paypal" ? Math.max(info.timeout, 180) : info.timeout;
  const rest = grenze - Math.floor((Date.now() - letzteAktivitaet) / 1000);
  if (rest <= 5 && rest > 0) {
    hinweis.hidden = false;
    hinweis.textContent = warenkorb.length && modus === "haupt"
      ? `Keine Eingabe – Warenkorb wird in ${rest} s gebucht und du wirst abgemeldet`
      : `Automatische Abmeldung in ${rest} s`;
  } else hinweis.hidden = true;
  if (rest <= 0) {
    hinweis.hidden = true;
    if (warenkorb.length && token) buchen(true); else abmelden();
  }
}, 1000);

// ---------------------------------------------------------------- Start
(async function start() {
  try {
    info = await api("/api/kasse/info");
    $("#vereinsname").textContent = info.vereinsname;
    designAnwenden(info);
    document.title = info.vereinsname + " – Kasse";
  } catch (e) { toast("Server nicht erreichbar"); }
  setInterval(async () => {   // Schnelltasten/Einstellungen alle 5 Minuten aktualisieren
    if (modus === "start") { try { info = await api("/api/kasse/info"); $("#vereinsname").textContent = info.vereinsname; designAnwenden(info); } catch (_) {} }
  }, 300000);
})();
