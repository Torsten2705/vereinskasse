// Vereinskasse – Verwaltung für Vorstand und Admin
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const euro = (c) => ((c || 0) / 100).toLocaleString("de-DE", { style: "currency", currency: "EUR" });
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (z) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[z]));
const zeit = (z) => new Date(z).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });
const datum = (d) => new Date(d + "T00:00").toLocaleDateString("de-DE");
const heute = () => new Date().toLocaleDateString("sv-SE");
const monatsanfang = () => heute().slice(0, 8) + "01";
const komma = (c) => (c / 100).toFixed(2).replace(".", ",");

let token = sessionStorage.getItem("admin_token");
let ich = null;
let seite = "uebersicht";
const ROLLEN = { mitglied: "Mitglied", gast: "Gastkonto", vorstand: "Vorstand", admin: "Admin" };
const TYP = { verkauf: "Verkauf", storno: "Storno", zahlung: "Zahlung", zahlung_storno: "Zahlungsstorno", gutschrift: "Gutschrift", startgeld: "Startgeld" };
const LAGERTYP = { wareneingang: "Wareneingang", verkauf: "Verkauf", storno: "Storno", inventur: "Inventur", schwund: "Schwund/Bruch" };

async function api(pfad, daten) {
  const opt = { method: daten === undefined ? "GET" : "POST", headers: { "Content-Type": "application/json" } };
  if (token) opt.headers["X-Token"] = token;
  if (daten !== undefined) opt.body = JSON.stringify(daten);
  const r = await fetch(pfad, opt);
  const j = await r.json().catch(() => ({ fehler: "Keine Verbindung zum Server" }));
  if (r.status === 401 && token && !pfad.endsWith("/login")) { abmelden(); throw new Error("Sitzung abgelaufen – bitte neu anmelden."); }
  if (!r.ok) throw new Error(j.fehler || "Fehler");
  return j;
}

function toast(text, ok = false) {
  const t = $("#toast");
  t.textContent = text; t.className = "toast" + (ok ? " ok" : ""); t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), ok ? 2500 : 5000);
}

function download(pfad) {
  const sep = pfad.includes("?") ? "&" : "?";
  window.location.href = pfad + sep + "token=" + encodeURIComponent(token);
}

// ---------------------------------------------------------------- Dialog
// felder: [{name, label, typ: text|zahl|betrag|select|check|textarea|info, wert, optionen, voll, pflicht}]
function dialog(titel, felder, onSpeichern, knopf = "Speichern") {
  const d = $("#dialog"), f = $("#dialog-form");
  f.innerHTML = `<h2>${esc(titel)}</h2><div class="raster">${felder.map((x) => {
    const v = x.wert ?? "";
    const kl = x.voll ? ' class="voll"' : "";
    if (x.typ === "info") return `<div class="voll">${x.html}</div>`;
    if (x.typ === "check") return `<label class="check${x.voll ? " voll" : ""}"><input type="checkbox" name="${x.name}" ${v ? "checked" : ""}> ${esc(x.label)}</label>`;
    if (x.typ === "select") return `<label${kl}>${esc(x.label)}<select name="${x.name}">${x.optionen.map(([w, t]) =>
      `<option value="${esc(w)}" ${String(w) === String(v) ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></label>`;
    if (x.typ === "textarea") return `<label${kl}>${esc(x.label)}<textarea name="${x.name}" rows="2">${esc(v)}</textarea></label>`;
    const typ = x.typ === "zahl" ? 'type="number" step="1"' : x.typ === "betrag" ? 'inputmode="decimal"' : x.typ === "datum" ? 'type="date"' : 'type="text"';
    return `<label${kl}>${esc(x.label)}<input name="${x.name}" ${typ} value="${esc(v)}" ${x.pflicht ? "required" : ""} ${x.platzhalter ? `placeholder="${esc(x.platzhalter)}"` : ""}></label>`;
  }).join("")}</div><p class="fehler" id="dialog-fehler"></p>
  <div class="knoepfe"><button type="button" class="btn" value="abbrechen" id="dialog-abbrechen">Abbrechen</button>
  ${onSpeichern ? `<button class="btn primaer" value="ok">${esc(knopf)}</button>` : ""}</div>`;
  $("#dialog-abbrechen").onclick = () => d.close();
  f.onsubmit = async (e) => {
    e.preventDefault();
    const daten = {};
    felder.forEach((x) => {
      if (!x.name) return;
      const el = f.elements[x.name];
      daten[x.name] = x.typ === "check" ? el.checked : el.value;
    });
    try { await onSpeichern(daten); d.close(); } catch (err) { $("#dialog-fehler").textContent = err.message; }
  };
  d.showModal();
  const erstes = f.querySelector("input:not([type=checkbox]), select");
  if (erstes) erstes.focus();
}

function info(titel, html) { dialog(titel, [{ typ: "info", html }], null); $("#dialog-abbrechen").textContent = "Schließen"; }

// ---------------------------------------------------------------- Anmeldung
async function start() {
  const status = await api("/api/admin/status");
  document.title = status.vereinsname + " – Verwaltung";
  $("#titel").textContent = status.vereinsname;
  designAnwenden(status);
  if (status.einrichtung_noetig) { $("#einrichtung").hidden = false; return; }
  if (token) {
    try { ich = await api("/api/admin/ich"); return appZeigen(); } catch (_) { token = null; }
  }
  $("#login-titel").textContent = status.vereinsname;
  $("#login").hidden = false;
}

$("#login-form").onsubmit = async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    const r = await api("/api/admin/login", { mitgliedsnr: f.mitgliedsnr.value, pin: f.pin.value });
    token = r.token; ich = r.mitglied; sessionStorage.setItem("admin_token", token);
    f.reset(); $("#login-fehler").textContent = "";
    appZeigen();
  } catch (err) { $("#login-fehler").textContent = err.message; }
};

$("#einrichtung-form").onsubmit = async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    await api("/api/admin/einrichtung", Object.fromEntries(new FormData(f)));
    $("#einrichtung").hidden = true; toast("Admin angelegt – bitte anmelden.", true); start();
  } catch (err) { $("#einrichtung-fehler").textContent = err.message; }
};

function abmelden() {
  if (token) fetch("/api/admin/logout", { method: "POST", headers: { "X-Token": token } }).catch(() => {});
  token = null; ich = null; sessionStorage.removeItem("admin_token");
  $("#app").hidden = true; start();
}
$("#abmelden").onclick = abmelden;

function appZeigen() {
  $("#login").hidden = true; $("#app").hidden = false;
  $("#wer").textContent = `${ich.vorname} ${ich.nachname} (${ROLLEN[ich.rolle]})`;
  document.querySelectorAll("[data-nur-admin]").forEach((b) => (b.hidden = ich.rolle !== "admin"));
  zeigeSeite(location.hash.slice(1) || seite);
}

$("#nav").onclick = (e) => { const b = e.target.closest("button"); if (b) zeigeSeite(b.dataset.seite); };

async function zeigeSeite(s) {
  if (!SEITEN[s]) s = "uebersicht";
  seite = s; location.hash = s;
  document.querySelectorAll("#nav button").forEach((b) => b.classList.toggle("aktiv", b.dataset.seite === s));
  try { await SEITEN[s]($("#inhalt")); } catch (e) { toast(e.message); }
}
const neuLaden = () => zeigeSeite(seite);

// ---------------------------------------------------------------- Seiten
const SEITEN = {};

SEITEN.uebersicht = async (el) => {
  const d = await api("/api/admin/dashboard");
  el.onclick = async (e) => {
    const ok = e.target.closest("[data-paypal-ok]"), nein = e.target.closest("[data-paypal-nein]");
    if (ok) {
      try { await api(`/api/admin/paypal/${ok.dataset.paypalOk}/bestaetigen`, {}); toast("PayPal-Eingang bestätigt, Deckel ausgeglichen.", true); neuLaden(); }
      catch (err) { toast(err.message); }
      return;
    }
    if (nein) return dialog("PayPal-Zahlung nicht eingegangen", [{ name: "grund", label: "Grund (z. B. kein Eingang nach 3 Tagen)", voll: true, pflicht: true }],
      async (d) => { await api(`/api/admin/paypal/${nein.dataset.paypalNein}/ablehnen`, d); toast("Meldung abgelehnt, der Deckel bleibt offen.", true); neuLaden(); }, "Ablehnen");
    const b = e.target.closest("[data-geprueft]"); if (!b) return;
    try { await api(`/api/admin/zahlung/${b.dataset.geprueft}/geprueft`, {}); toast("Als geprüft vermerkt.", true); neuLaden(); }
    catch (err) { toast(err.message); }
  };
  el.innerHTML = `
  <div class="kpis">
    <div class="karte kpi"><div class="bez">Offene Deckel gesamt</div><div class="wert">${euro(d.offene_forderungen_cent)}</div></div>
    <div class="karte kpi"><div class="bez">Umsatz heute</div><div class="wert">${euro(d.umsatz_heute_cent)}</div></div>
    <div class="karte kpi"><div class="bez">Umsatz diesen Monat</div><div class="wert">${euro(d.umsatz_monat_cent)}</div></div>
    <div class="karte kpi"><div class="bez">Zahlungseingang diesen Monat</div><div class="wert">${euro(d.zahlungen_monat_cent)}</div></div>
    <div class="karte kpi"><div class="bez">Bargeld in der Kasse (Soll)</div><div class="wert">${euro(d.barkasse_soll_cent)}</div>
      <div class="gedimmt" style="font-size:.8rem">${d.letzter_abschluss ? "Letzter Abschluss " + zeit(d.letzter_abschluss.zeit) : "Noch kein Tagesabschluss"}</div></div>
    <div class="karte kpi"><div class="bez">Bewirtung diesen Monat</div><div class="wert">${euro(d.bewirtung_monat_cent)}</div></div>
  </div>
  ${d.ueber_limit.length ? `<div class="karte" style="border-top-color:var(--gefahr)"><h2>Deckel über dem Limit (${d.ueber_limit.length})</h2>
    <p class="gedimmt" style="margin-top:0">Diese Mitglieder können erst wieder buchen, wenn sie bezahlt haben.</p>
    <table><tbody>${d.ueber_limit.map((m) => `<tr><td>${esc(m.mitgliedsnr)}</td><td>${esc(m.nachname)}, ${esc(m.vorname)}</td>
      <td class="r pos">${euro(m.saldo_cent)}</td><td class="r gedimmt">Limit ${euro(m.limit_cent)}</td></tr>`).join("")}</tbody></table></div>` : ""}
  ${d.backup_extern.ziel && (!d.backup_extern.zuletzt || (Date.now() - new Date(d.backup_extern.zuletzt)) > 2 * 86400000) ? `<div class="karte" style="border-top-color:var(--warn);background:var(--warn-bg)">
    <h2>⚠ Externe Sicherung überfällig</h2><p style="margin:0">Letzte Sicherung nach <code>${esc(d.backup_extern.ziel)}</code>:
    ${d.backup_extern.zuletzt ? zeit(d.backup_extern.zuletzt) : "noch nie"}. Ist der USB-Stick eingesteckt bzw. das Netzlaufwerk erreichbar?</p></div>` : ""}
  ${d.paypal_offen.length ? `<div class="karte" style="border-top-color:var(--verein)">
    <h2>PayPal-Zahlungen bestätigen (${d.paypal_offen.length})</h2>
    <p class="gedimmt" style="margin-top:0">Diese Zahlungen haben Mitglieder an der Kasse gemeldet. Bitte im PayPal-Konto des Vereins nachsehen:
      Ist das Geld da, „Eingang bestätigt“ wählen. Dann wird der Deckel ausgeglichen.</p>
    <table><thead><tr><th>Zeit</th><th>Mitglied</th><th class="r">Betrag</th><th></th></tr></thead><tbody>
    ${d.paypal_offen.map((p) => `<tr><td>${zeit(p.zeit)}</td><td>${esc(p.mitgliedsnr)} ${esc(p.vorname)} ${esc(p.nachname)}${p.rolle === "gast" ? ' <span class="marke">Gast</span>' : ""}</td>
      <td class="r">${euro(p.betrag_cent)}</td><td class="r" style="white-space:nowrap">
      <button class="btn klein" data-paypal-ok="${p.id}">✓ Eingang bestätigt</button>
      <button class="btn klein gefahr" data-paypal-nein="${p.id}">Nicht eingegangen</button></td></tr>`).join("")}
    </tbody></table></div>` : ""}
  ${d.pruefung_offen.length ? `<div class="karte" style="border-color:var(--warn);background:var(--warn-bg)">
    <h2>⚠ Zahlungen ohne Vorstand – bitte prüfen (${d.pruefung_offen.length})</h2>
    <p class="gedimmt" style="margin-top:0">Barzahlungen von Vereinsgästen, die ein Mitglied bestätigt hat, und sofort gutgeschriebene PayPal-Zahlungen.
      Bitte Bargeld bzw. PayPal-Konto kontrollieren und abhaken.</p>
    <table><thead><tr><th>Beleg</th><th>Zeit</th><th>Gast</th><th>Bestätigt durch</th><th class="r">Betrag</th><th></th></tr></thead><tbody>
    ${d.pruefung_offen.map((z) => `<tr><td>${z.id}</td><td>${zeit(z.zeit)}</td><td>${esc(z.vorname)} ${esc(z.nachname)}</td>
      <td>${z.b_vorname ? esc(z.b_vorname) + " " + esc(z.b_nachname) : "PayPal, vom Mitglied gemeldet"}</td><td class="r">${euro(z.betrag_cent)}</td>
      <td class="r"><button class="btn klein" data-geprueft="${z.id}">✓ Geprüft</button></td></tr>`).join("")}
    </tbody></table></div>` : ""}
  <div class="zwei">
    <div class="karte"><h2>Nachbestellen (Mindestbestand erreicht)</h2>
      ${d.mindestbestand.length ? `<table><thead><tr><th>Artikel</th><th class="r">Bestand</th><th class="r">Mindestbestand</th></tr></thead><tbody>
      ${d.mindestbestand.map((a) => `<tr class="knapp"><td>${esc(a.name)}</td><td class="r">${a.bestand}</td><td class="r">${a.mindestbestand}</td></tr>`).join("")}
      </tbody></table>` : '<p class="gedimmt">Alles ausreichend auf Lager.</p>'}
    </div>
    <div class="karte"><h2>Letzte Buchungen</h2>
      <table><tbody>${d.letzte_buchungen.map((b) => `<tr><td>${zeit(b.zeit)}</td><td>${esc(b.vorname)} ${esc(b.nachname)}</td>
      <td>${TYP[b.typ]}${b.artikelname ? ": " + esc(b.artikelname) : ""}${b.menge ? " ×" + Math.abs(b.menge) : ""}</td>
      <td class="r ${b.betrag_cent < 0 ? "neg" : ""}">${euro(b.betrag_cent)}</td></tr>`).join("") || '<tr><td class="gedimmt">Noch keine Buchungen.</td></tr>'}</tbody></table>
    </div>
  </div>`;
};

// --- Mitglieder
SEITEN.mitglieder = async (el) => {
  const alle = await api("/api/admin/mitglieder");
  const liste = alle.filter((m) => m.rolle !== "gast" && m.rolle !== "konto");
  const gaeste = alle.filter((m) => m.rolle === "gast");
  const admin = ich.rolle === "admin";
  el.innerHTML = `
  <div class="werkzeuge"><input id="m-suche" placeholder="Suchen: Name, Nummer …"><label class="check"><input type="checkbox" id="m-offen"> nur offene Deckel</label>
    <span class="platz"></span>${admin ? '<button class="btn primaer" id="m-neu">+ Mitglied anlegen</button>' : ""}</div>
  <div class="karte tabelle-wrap"><table><thead><tr><th>Nr.</th><th>Name</th><th>Rolle</th><th>Chip</th><th>PIN</th><th class="r">Offener Deckel</th><th></th></tr></thead>
  <tbody id="m-liste"></tbody></table></div>
  <div class="werkzeuge" style="margin-top:.5rem"><h2 style="margin:0">Gastzugänge</h2>
    <span class="gedimmt">${gaeste.filter((g) => !g.von_vorname).length} frei · ${gaeste.filter((g) => g.von_vorname).length} ausgegeben</span>
    <span class="platz"></span>${admin ? '<button class="btn" id="g-neu">+ Gastzugänge anlegen</button><button class="btn" id="g-drucken">PIN-Liste drucken</button>' : ""}</div>
  <p class="gedimmt" style="margin:0">Vereinsgäste: Jedes Mitglied kann an der Kasse über „Gast-PIN ausgeben“ einen freien Zugang ausgeben. Nur ausgegebene Zugänge können sich anmelden.
    Bezahlt der Gast seinen Deckel vollständig, wird der Zugang automatisch beendet und bekommt eine neue PIN. Manuell beenden geht nur mit ausgeglichenem Deckel.</p>
  <div class="karte tabelle-wrap"><table><thead><tr><th>Nr.</th><th>Gast</th><th>PIN</th><th>Status</th><th class="r">Offener Deckel</th><th></th></tr></thead>
  <tbody id="g-liste">${gaeste.map((g) => `<tr class="${g.aktiv ? "" : "inaktiv"}"><td>${esc(g.mitgliedsnr)}</td><td>${esc(g.vorname)} ${esc(g.nachname)}</td>
    <td><b>${esc(g.gast_pin || "—")}</b></td>
    <td>${g.von_vorname ? `<span class="marke warn">aktiv</span> ausgegeben durch ${esc(g.von_vorname)} ${esc(g.von_nachname)}, ${zeit(g.ausgegeben_am)}` : '<span class="marke ok">frei</span>'}</td>
    <td class="r ${g.saldo_cent > 0 ? "pos" : ""}">${euro(g.saldo_cent)}</td>
    <td class="r" style="white-space:nowrap">${g.von_vorname ? `<button class="btn klein" data-zahlung="${g.id}">Zahlung</button>
      <button class="btn klein" data-konto="${g.id}">Kontoauszug</button>
      <button class="btn klein" data-freigeben="${g.id}">Beenden</button>` : ""}
      ${admin ? `<button class="btn klein" data-bearbeiten="${g.id}">Bearbeiten</button>` : ""}</td></tr>`).join("")
    || '<tr><td colspan="6" class="gedimmt">Noch keine Gastzugänge angelegt.</td></tr>'}</tbody></table></div>`;
  if (admin) {
    $("#g-neu").onclick = () => dialog("Gastzugänge anlegen", [
      { typ: "info", html: "<p>Jeder Gastzugang bekommt automatisch eine eigene, eindeutige 4-stellige PIN.</p>" },
      { name: "anzahl", label: "Anzahl", typ: "zahl", wert: 20, pflicht: true },
    ], async (d) => { await api("/api/admin/gaeste", d); toast("Gastzugänge angelegt.", true); neuLaden(); }, "Anlegen");
    $("#g-drucken").onclick = () => drucken(`<div class="bericht"><h1>Gastzugänge – PIN-Liste</h1>
      <p class="gedimmt">Vertraulich aufbewahren · Stand ${zeit(new Date().toISOString())}</p>
      <table><thead><tr><th>Nr.</th><th>Gast</th><th>PIN</th><th>Status</th></tr></thead><tbody>
      ${gaeste.map((g) => `<tr><td>${esc(g.mitgliedsnr)}</td><td>${esc(g.vorname)} ${esc(g.nachname)}</td><td><b>${esc(g.gast_pin || "")}</b></td>
        <td>${g.von_vorname ? "aktiv, ausgegeben durch " + esc(g.von_vorname) + " " + esc(g.von_nachname) : "frei"}</td></tr>`).join("")}</tbody></table></div>`);
  }
  $("#g-liste").onclick = async (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const g = gaeste.find((x) => x.id === +(b.dataset.zahlung || b.dataset.konto || b.dataset.bearbeiten || b.dataset.freigeben));
    if (b.dataset.zahlung) zahlungDialog(g);
    if (b.dataset.konto) kontoauszugDialog(g);
    if (b.dataset.bearbeiten) mitgliedDialog(g);
    if (b.dataset.freigeben) {
      if (!confirm(`Gastzugang ${g.vorname} ${g.nachname} beenden? Die PIN wird danach ungültig und durch eine neue ersetzt.`)) return;
      try { await api(`/api/admin/gaeste/${g.id}/freigeben`, {}); toast("Gastzugang beendet.", true); neuLaden(); } catch (err) { toast(err.message); }
    }
  };
  const render = () => {
    const s = $("#m-suche").value.toLowerCase(), offen = $("#m-offen").checked;
    $("#m-liste").innerHTML = liste.filter((m) => (!s || `${m.mitgliedsnr} ${m.vorname} ${m.nachname}`.toLowerCase().includes(s)) && (!offen || m.saldo_cent > 0))
      .map((m) => `<tr class="${m.aktiv ? "" : "inaktiv"}">
        <td>${esc(m.mitgliedsnr)}</td><td>${esc(m.nachname)}, ${esc(m.vorname)}${m.ausgetreten_am ? ' <span class="marke">ausgetreten</span>' : m.aktiv ? "" : ' <span class="marke">inaktiv</span>'}
          ${m.alter !== null && m.alter < 18 ? ` <span class="marke warn">${m.alter} J.</span>` : ""}
          ${m.limit_cent !== null && m.saldo_cent > m.limit_cent ? ' <span class="marke rot">über Limit</span>' : ""}</td>
        <td><span class="marke ${m.rolle === "admin" || m.rolle === "vorstand" ? "ok" : ""}">${ROLLEN[m.rolle]}</span></td>
        <td>${m.chip_uid ? '<span class="marke ok">zugeordnet</span>' : '<span class="marke">—</span>'}</td>
        <td>${m.gesperrt_bis && new Date(m.gesperrt_bis) > new Date() ? '<span class="marke rot">gesperrt</span>'
          : m.pin_temporaer ? '<span class="marke warn">Einmal-PIN</span>' : m.pin_gesetzt ? '<span class="marke ok">gesetzt</span>' : '<span class="marke">keine</span>'}</td>
        <td class="r ${m.saldo_cent > 0 ? "pos" : ""}">${euro(m.saldo_cent)}${m.limit_cent !== null ? `<br><small class="gedimmt">Limit ${euro(m.limit_cent)}</small>` : ""}</td>
        <td class="r" style="white-space:nowrap">
          <button class="btn klein" data-zahlung="${m.id}">Zahlung</button>
          <button class="btn klein" data-konto="${m.id}">Kontoauszug</button>
          ${admin && !m.ausgetreten_am ? `<button class="btn klein" data-bearbeiten="${m.id}">Bearbeiten</button>
          <button class="btn klein gefahr" data-pin="${m.id}">PIN zurücksetzen</button>
          <button class="btn klein" data-auskunft="${m.id}" title="Datenauskunft nach DSGVO">Auskunft</button>
          <button class="btn klein gefahr" data-austritt="${m.id}">Austritt</button>` : ""}
        </td></tr>`).join("") || '<tr><td colspan="7" class="gedimmt">Keine Treffer.</td></tr>';
  };
  render();
  $("#m-suche").oninput = render; $("#m-offen").onchange = render;
  if (admin) $("#m-neu").onclick = () => mitgliedDialog();
  $("#m-liste").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const m = liste.find((x) => x.id === +(b.dataset.zahlung || b.dataset.konto || b.dataset.bearbeiten || b.dataset.pin || b.dataset.auskunft || b.dataset.austritt));
    if (b.dataset.zahlung) zahlungDialog(m);
    if (b.dataset.konto) kontoauszugDialog(m);
    if (b.dataset.bearbeiten) mitgliedDialog(m);
    if (b.dataset.pin) pinReset(m);
    if (b.dataset.auskunft) download(`/api/admin/mitglieder/${m.id}/auskunft.json`);
    if (b.dataset.austritt) austritt(m);
  };
};

function mitgliedDialog(m) {
  dialog(m ? "Mitglied bearbeiten" : "Neues Mitglied", [
    { name: "mitgliedsnr", label: "Mitgliedsnummer", wert: m?.mitgliedsnr, pflicht: true },
    { name: "rolle", label: "Rolle", typ: "select", wert: m?.rolle || "mitglied", optionen: Object.entries(ROLLEN).filter(([k]) => k !== "gast" || m?.rolle === "gast") },
    { name: "vorname", label: "Vorname", wert: m?.vorname, pflicht: true },
    { name: "nachname", label: "Nachname", wert: m?.nachname, pflicht: true },
    { name: "chip_uid", label: "Chip-Nummer (Feld anklicken und Chip an den Leser halten)", wert: m?.chip_uid, voll: true, platzhalter: "leer = kein Chip" },
    { name: "geburtsdatum", label: "Geburtsdatum (für den Jugendschutz)", typ: "datum", wert: m?.geburtsdatum },
    { name: "email", label: "E-Mail (für den Kontoauszug)", wert: m?.email, platzhalter: "optional" },
    { name: "deckel_limit", label: "Eigenes Deckel-Limit in € (leer = Vereinsstandard, 0 = kein Limit)", typ: "betrag",
      wert: m?.deckel_limit_cent != null ? komma(m.deckel_limit_cent) : "", voll: true },
    { name: "aktiv", label: "Aktiv (darf an der Kasse buchen)", typ: "check", wert: m ? m.aktiv : true, voll: true },
  ], async (d) => {
    await api(m ? `/api/admin/mitglieder/${m.id}` : "/api/admin/mitglieder", d);
    toast("Gespeichert.", true); neuLaden();
  });
  // Chip-Leser sendet Enter – im Chip-Feld nicht das Formular absenden
  $("#dialog-form").elements.chip_uid.addEventListener("keydown", (e) => { if (e.key === "Enter") e.preventDefault(); });
}

async function austritt(m) {
  if (!confirm(`Austritt von ${m.vorname} ${m.nachname} buchen?\n\nChip, PIN, E-Mail und Geburtsdatum werden gelöscht, der Zugang gesperrt.\n` +
    "Name, Mitgliedsnummer und Buchungen bleiben wegen der 10-jährigen Aufbewahrungspflicht erhalten.")) return;
  try { await api(`/api/admin/mitglieder/${m.id}/austritt`, {}); toast("Austritt gebucht, persönliche Daten gelöscht.", true); neuLaden(); }
  catch (e) { toast(e.message); }
}

async function pinReset(m) {
  if (!confirm(`PIN von ${m.vorname} ${m.nachname} zurücksetzen?\n\nEs wird eine Einmal-PIN erzeugt. Das Mitglied muss danach an der Kasse eine eigene PIN festlegen.`)) return;
  try {
    const r = await api(`/api/admin/mitglieder/${m.id}/pin-reset`, {});
    info("PIN zurückgesetzt", `<p>Einmal-PIN für <b>${esc(m.vorname)} ${esc(m.nachname)}</b> (Nr. ${esc(m.mitgliedsnr)}):</p>
      <div class="einmalpin">${r.einmal_pin}</div>
      <p class="gedimmt">Diese PIN wird nur jetzt angezeigt. Bitte dem Mitglied persönlich mitteilen.
      Bei der nächsten Anmeldung an der Kasse muss es eine eigene PIN festlegen.</p>`);
    neuLaden();
  } catch (e) { toast(e.message); }
}

function zahlungDialog(m) {
  dialog(`Zahlung erfassen – ${m.vorname} ${m.nachname}`, [
    { typ: "info", html: `<p>Offener Deckel: <b>${euro(m.saldo_cent)}</b>. Die Zahlung wird mit deinem Namen als bestätigendes Vorstandsmitglied gebucht.</p>` },
    { name: "betrag", label: "Betrag in €", typ: "betrag", wert: m.saldo_cent > 0 ? komma(m.saldo_cent) : "", pflicht: true },
    { name: "zahlart", label: "Zahlart", typ: "select", wert: "bar", optionen: [["bar", "Bar"], ["ueberweisung", "Überweisung"], ["paypal", "PayPal"]] },
    { name: "notiz", label: "Notiz (optional)", voll: true },
  ], async (d) => {
    const r = await api("/api/admin/zahlung", { ...d, mitglied_id: m.id });
    toast(`Zahlung gebucht. Neuer Deckel: ${euro(r.saldo_cent)}`, true); neuLaden();
  }, "Zahlung bestätigen");
}

function kontoauszugDialog(m) {
  dialog(`Kontoauszug – ${m.vorname} ${m.nachname}`, [
    { name: "von", label: "Von", typ: "datum", wert: monatsanfang() },
    { name: "bis", label: "Bis", typ: "datum", wert: heute() },
  ], async (d) => {
    const k = await api(`/api/admin/mitglieder/${m.id}/konto?von=${d.von}&bis=${d.bis}`);
    let lauf = k.vortrag_cent;
    drucken(`<div class="bericht"><h1>Kontoauszug</h1>
      <p>${esc(k.vorname)} ${esc(k.nachname)} · Mitgliedsnr. ${esc(k.mitgliedsnr)}<br>Zeitraum ${datum(d.von)} – ${datum(d.bis)}</p>
      <table><thead><tr><th>Datum</th><th>Vorgang</th><th class="r">Menge</th><th class="r">Betrag</th><th class="r">Stand</th></tr></thead><tbody>
      <tr><td></td><td>Vortrag</td><td></td><td></td><td class="r">${euro(lauf)}</td></tr>
      ${k.buchungen.map((b) => { lauf += b.betrag_cent; return `<tr><td>${zeit(b.zeit)}</td>
        <td>${TYP[b.typ]}${b.artikelname ? ": " + esc(b.artikelname) : ""}${b.gastpreis ? " (Gast)" : ""}${b.zahlart ? " (" + esc(b.zahlart) + ", bestätigt: " + esc(b.b_vorname || "") + " " + esc(b.b_nachname || "") + ")" : ""}</td>
        <td class="r">${b.menge ?? ""}</td><td class="r">${euro(b.betrag_cent)}</td><td class="r">${euro(lauf)}</td></tr>`; }).join("")}
      </tbody></table><p><b>Offener Betrag zum ${datum(d.bis)}: ${euro(lauf)}</b></p></div>`);
  }, "Drucken / PDF");
}

function drucken(html) {
  $("#druck").innerHTML = html;
  setTimeout(() => window.print(), 50);
}

// --- Artikel & Lager
SEITEN.artikel = async (el) => {
  const liste = await api("/api/admin/artikel");
  el.innerHTML = `
  <div class="werkzeuge"><input id="a-suche" placeholder="Suchen: Name oder Barcode scannen …"><span class="platz"></span>
    <button class="btn" id="a-bewegungen">Lagerbewegungen</button><button class="btn" id="a-neu">+ Artikel anlegen</button>
    <button class="btn primaer" id="a-scan">📦 Wareneingang scannen</button></div>
  <div class="karte tabelle-wrap"><table><thead><tr><th>Artikel</th><th>Kategorie</th><th>Barcode</th><th class="r">Mitglied</th><th class="r">Gast</th>
    <th class="r">MwSt</th><th class="r">Bestand</th><th class="r">Mindest</th><th></th></tr></thead><tbody id="a-liste"></tbody></table></div>`;
  const render = () => {
    const s = $("#a-suche").value.toLowerCase();
    $("#a-liste").innerHTML = liste.filter((a) => !s || `${a.name} ${a.barcode || ""} ${a.kategorie}`.toLowerCase().includes(s)).map((a) => `
      <tr class="${!a.aktiv ? "inaktiv" : a.bestand <= a.mindestbestand ? "knapp" : ""}">
        <td>${esc(a.name)}${a.altersgrenze ? ` <span class="marke warn">${a.altersgrenze}+</span>` : ""}${a.schnelltaste ? ' <span class="marke ok">Schnelltaste</span>' : ""}${a.aktiv ? "" : ' <span class="marke">inaktiv</span>'}</td>
        <td>${esc(a.kategorie)}</td><td>${esc(a.barcode || "—")}</td>
        <td class="r">${euro(a.preis_mitglied_cent)}</td><td class="r">${euro(a.preis_gast_cent)}</td><td class="r">${a.mwst_satz} %</td>
        <td class="r"><b>${a.bestand}</b></td><td class="r">${a.mindestbestand}</td>
        <td class="r" style="white-space:nowrap"><button class="btn klein" data-eingang="${a.id}">Wareneingang</button>
          <button class="btn klein" data-inventur="${a.id}">Inventur</button>
          <button class="btn klein" data-bearbeiten="${a.id}">Bearbeiten</button></td></tr>`).join("")
      || '<tr><td colspan="9" class="gedimmt">Keine Artikel.</td></tr>';
  };
  render();
  $("#a-suche").oninput = render;
  $("#a-neu").onclick = () => artikelDialog();
  $("#a-bewegungen").onclick = () => bewegungenZeigen();
  $("#a-scan").onclick = () => wareneingangScannen(liste);
  $("#a-liste").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const a = liste.find((x) => x.id === +(b.dataset.eingang || b.dataset.inventur || b.dataset.bearbeiten));
    if (b.dataset.eingang) wareneingangDialog(a);
    if (b.dataset.inventur) inventurDialog(a);
    if (b.dataset.bearbeiten) artikelDialog(a);
  };
};

function artikelDialog(a, neuerBarcode) {
  dialog(a ? "Artikel bearbeiten" : "Neuer Artikel", [
    { name: "name", label: "Bezeichnung", wert: a?.name, pflicht: true, voll: true },
    { name: "barcode", label: "Barcode (Feld anklicken und scannen)", wert: a?.barcode ?? neuerBarcode, platzhalter: "leer = nur Schnelltaste" },
    { name: "kategorie", label: "Kategorie", typ: "select", wert: a?.kategorie || "Getränke", optionen: [["Getränke", "Getränke"], ["Speisen", "Speisen"], ["Snacks", "Snacks"], ["Sonstiges", "Sonstiges"]] },
    { name: "preis_mitglied", label: "Preis Mitglied (€)", typ: "betrag", wert: a ? komma(a.preis_mitglied_cent) : "", pflicht: true },
    { name: "preis_gast", label: "Preis Gast (€)", typ: "betrag", wert: a ? komma(a.preis_gast_cent) : "", pflicht: true },
    { name: "mwst_satz", label: "MwSt-Satz", typ: "select", wert: a?.mwst_satz ?? 19, optionen: [[19, "19 %"], [7, "7 %"], [0, "0 % (steuerfrei)"]] },
    { name: "mindestbestand", label: "Mindestbestand (Warnung)", typ: "zahl", wert: a?.mindestbestand ?? 0 },
    { name: "altersgrenze", label: "Jugendschutz", typ: "select", wert: a?.altersgrenze ?? 0,
      optionen: [[0, "keine Altersgrenze"], [16, "ab 16 (Bier, Wein, Sekt)"], [18, "ab 18 (Spirituosen, Mischgetränke)"]] },
    ...(a ? [] : [{ name: "anfangsbestand", label: "Anfangsbestand", typ: "zahl", wert: 0 }]),
    { name: "schnelltaste", label: "Als Schnelltaste an der Kasse zeigen (für Artikel ohne Barcode)", typ: "check", wert: a?.schnelltaste, voll: true },
    { name: "aktiv", label: "Aktiv (verkäuflich)", typ: "check", wert: a ? a.aktiv : true, voll: true },
  ], async (d) => {
    await api(a ? `/api/admin/artikel/${a.id}` : "/api/admin/artikel", d);
    toast("Gespeichert. Preisänderungen gelten ab sofort und sind im Protokoll vermerkt.", true); neuLaden();
  });
  $("#dialog-form").elements.barcode.addEventListener("keydown", (e) => { if (e.key === "Enter") e.preventDefault(); });
}

function wareneingangDialog(a) {
  dialog(`Wareneingang – ${a.name}`, [
    { typ: "info", html: `<p>Aktueller Bestand: <b>${a.bestand}</b></p>` },
    { name: "menge", label: "Menge (Stück)", typ: "zahl", pflicht: true },
    { name: "einkaufspreis", label: "Einkaufspreis je Stück (€, optional)", typ: "betrag" },
    { name: "notiz", label: "Notiz / Lieferant / Rechnungsnr.", voll: true },
  ], async (d) => {
    const r = await api("/api/admin/lager/eingang", { ...d, artikel_id: a.id });
    toast(`Gebucht. Neuer Bestand: ${r.bestand}`, true); neuLaden();
  }, "Zubuchen");
}

// Schneller Wareneingang: Barcode scannen -> Menge antippen -> gebucht. Unbekannter Barcode -> neuen Artikel anlegen.
function wareneingangScannen(liste) {
  const d = $("#dialog"), f = $("#dialog-form");
  const gebucht = [];
  let aktuell = null;
  d.style.width = "min(640px, 95vw)";
  f.innerHTML = `<h2>📦 Wareneingang scannen</h2>
    <p class="gedimmt" style="margin:0">Barcode scannen (oder eintippen + Enter). Danach Menge wählen. Artikel ohne Barcode: Name eintippen.</p>
    <input id="ws-code" placeholder="Barcode scannen …" autocomplete="off" style="font-size:1.2rem">
    <div id="ws-artikel"></div>
    <div id="ws-liste"></div>
    <div class="knoepfe"><button type="button" class="btn primaer" id="ws-fertig">Fertig</button></div>`;
  d.addEventListener("close", () => { d.style.width = ""; if (gebucht.length) neuLaden(); }, { once: true });
  $("#ws-fertig").onclick = () => d.close();
  f.onsubmit = (e) => e.preventDefault();
  const feld = $("#ws-code");
  const renderListe = () => {
    $("#ws-liste").innerHTML = gebucht.length ? `<table><thead><tr><th>Gebucht</th><th class="r">Menge</th><th class="r">Neuer Bestand</th></tr></thead><tbody>
      ${gebucht.map((g) => `<tr><td>${esc(g.name)}</td><td class="r">+${g.menge}</td><td class="r">${g.bestand}</td></tr>`).join("")}</tbody></table>` : "";
  };
  const buchen = async (menge) => {
    menge = parseInt(menge, 10);
    if (!aktuell || !(menge > 0)) return;
    try {
      const r = await api("/api/admin/lager/eingang", { artikel_id: aktuell.id, menge, notiz: $("#ws-notiz")?.value || "Wareneingang (Scan)" });
      aktuell.bestand = r.bestand;
      gebucht.unshift({ name: aktuell.name, menge, bestand: r.bestand });
      toast(`+${menge} ${aktuell.name} gebucht`, true);
      aktuell = null; $("#ws-artikel").innerHTML = ""; renderListe(); feld.value = ""; feld.focus();
    } catch (err) { toast(err.message); }
  };
  const waehlen = (a) => {
    aktuell = a;
    $("#ws-artikel").innerHTML = `<div class="karte" style="background:#f4f6f8">
      <b style="font-size:1.15rem">${esc(a.name)}</b> <span class="gedimmt">· Bestand ${a.bestand}</span>
      <div class="werkzeuge" style="margin-top:.6rem">${[1, 6, 10, 12, 20, 24].map((n) => `<button type="button" class="btn" data-menge="${n}">+${n}</button>`).join("")}
        <input id="ws-menge" type="number" min="1" placeholder="andere Menge" style="width:9rem">
        <button type="button" class="btn primaer" id="ws-ok">Buchen</button></div>
      <input id="ws-notiz" placeholder="Notiz / Lieferant (optional)" style="margin-top:.5rem;width:100%"></div>`;
    $("#ws-artikel").querySelectorAll("[data-menge]").forEach((b) => (b.onclick = () => buchen(b.dataset.menge)));
    $("#ws-ok").onclick = () => buchen($("#ws-menge").value);
    $("#ws-menge").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); buchen(e.target.value); } };
  };
  feld.onkeydown = (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const code = feld.value.trim();
    if (!code) return;
    const a = liste.find((x) => x.barcode === code) || liste.find((x) => x.name.toLowerCase().includes(code.toLowerCase()) && !/^\d{6,}$/.test(code));
    if (a) return waehlen(a);
    if (/^\d{6,}$/.test(code) && confirm(`Barcode ${code} ist unbekannt. Jetzt als neuen Artikel anlegen?`)) {
      d.close();
      artikelDialog(null, code);
    } else toast("Kein Artikel gefunden.");
  };
  d.showModal(); feld.focus();
}

function inventurDialog(a) {
  dialog(`Inventur – ${a.name}`, [
    { typ: "info", html: `<p>Bestand laut System: <b>${a.bestand}</b>. Gib den tatsächlich gezählten Bestand ein; die Differenz wird als Lagerbewegung gebucht.</p>` },
    { name: "ist_bestand", label: "Gezählter Bestand", typ: "zahl", pflicht: true },
    { name: "schwund", label: "Fehlmenge als Schwund/Bruch verbuchen", typ: "check" },
    { name: "notiz", label: "Notiz", voll: true },
  ], async (d) => {
    const r = await api("/api/admin/lager/inventur", { ...d, artikel_id: a.id });
    toast(r.differenz ? `Differenz ${r.differenz > 0 ? "+" : ""}${r.differenz} gebucht.` : "Bestand stimmt.", true); neuLaden();
  });
}

async function bewegungenZeigen() {
  const l = await api("/api/admin/lager/bewegungen");
  info("Lagerbewegungen (letzte 500)", `<div class="tabelle-wrap" style="max-height:60vh"><table><thead><tr><th>Zeit</th><th>Artikel</th><th>Art</th><th class="r">Menge</th><th class="r">Bestand</th><th>Von</th></tr></thead><tbody>
    ${l.map((b) => `<tr><td>${zeit(b.zeit)}</td><td>${esc(b.artikelname)}</td><td>${LAGERTYP[b.typ]}${b.notiz ? `<br><small class="gedimmt">${esc(b.notiz)}</small>` : ""}</td>
    <td class="r">${b.menge > 0 ? "+" : ""}${b.menge}</td><td class="r">${b.bestand_nachher}</td><td>${esc(b.vorname || "")} ${esc(b.nachname || "")}</td></tr>`).join("")}</tbody></table></div>`);
  $("#dialog").style.width = "min(900px, 95vw)";
  $("#dialog").addEventListener("close", () => ($("#dialog").style.width = ""), { once: true });
}

// --- Journal
SEITEN.journal = async (el) => {
  const mitglieder = await api("/api/admin/mitglieder");
  el.innerHTML = `
  <div class="werkzeuge">
    <label>Von<input type="date" id="j-von" value="${monatsanfang()}"></label>
    <label>Bis<input type="date" id="j-bis" value="${heute()}"></label>
    <label>Art<select id="j-typ"><option value="">alle</option>${Object.entries(TYP).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></label>
    <label>Mitglied<select id="j-mitglied"><option value="">alle</option>${mitglieder.map((m) => `<option value="${m.id}">${esc(m.nachname)}, ${esc(m.vorname)}</option>`).join("")}</select></label>
    <span class="platz"></span>
    <p class="gedimmt" style="margin:0;max-width:420px;font-size:.85rem">Buchungen können nicht geändert oder gelöscht werden. Korrekturen erfolgen per Storno (Gegenbuchung) mit Begründung.</p>
  </div>
  <div class="karte tabelle-wrap"><table><thead><tr><th>Nr.</th><th>Zeit</th><th>Mitglied</th><th>Art</th><th>Vorgang</th><th class="r">Menge</th><th class="r">Betrag</th><th>Erfasst / bestätigt</th><th></th></tr></thead>
  <tbody id="j-liste"></tbody></table></div>`;
  const laden = async () => {
    const q = new URLSearchParams({ von: $("#j-von").value, bis: $("#j-bis").value, typ: $("#j-typ").value, mitglied_id: $("#j-mitglied").value });
    for (const [k, v] of [...q]) if (!v) q.delete(k);
    const l = await api("/api/admin/journal?" + q);
    $("#j-liste").innerHTML = l.map((j) => `<tr class="${j.storniert_durch ? "storniert" : ""}">
      <td>${j.id}</td><td>${zeit(j.zeit)}</td><td>${esc(j.nachname)}, ${esc(j.vorname)}</td>
      <td><span class="marke ${j.typ.includes("storno") ? "rot" : j.typ === "zahlung" ? "ok" : ""}">${TYP[j.typ]}</span></td>
      <td>${esc(j.artikelname || "")}${j.gastpreis ? " (Gast)" : ""}${j.zahlart ? esc(j.zahlart) : ""}${j.notiz ? `<br><small class="gedimmt">${esc(j.notiz)}</small>` : ""}${j.bezug_id ? `<br><small class="gedimmt">zu Nr. ${j.bezug_id}</small>` : ""}</td>
      <td class="r">${j.menge ?? ""}</td><td class="r ${j.betrag_cent < 0 ? "neg" : ""}">${euro(j.betrag_cent)}</td>
      <td><small>${esc(j.e_vorname || "")} ${esc(j.e_nachname || "")}${j.b_vorname ? ` / ${esc(j.b_vorname)} ${esc(j.b_nachname)}` : ""}</small></td>
      <td>${!j.storniert_durch && (j.typ === "verkauf" || j.typ === "zahlung") ? `<button class="btn klein gefahr" data-storno="${j.id}">Storno</button>` : ""}</td></tr>`).join("")
      || '<tr><td colspan="9" class="gedimmt">Keine Buchungen im Zeitraum.</td></tr>';
    $("#j-liste").onclick = (e) => {
      const b = e.target.closest("[data-storno]"); if (!b) return;
      const j = l.find((x) => x.id === +b.dataset.storno);
      dialog(`Buchung Nr. ${j.id} stornieren`, [
        { typ: "info", html: `<p>${TYP[j.typ]} ${esc(j.artikelname || j.zahlart || "")} über <b>${euro(j.betrag_cent)}</b> für ${esc(j.vorname)} ${esc(j.nachname)} vom ${zeit(j.zeit)}.</p><p class="gedimmt">Es wird eine Gegenbuchung erzeugt${j.typ === "verkauf" ? ", der Lagerbestand wird zurückgebucht" : ""}.</p>` },
        { name: "grund", label: "Grund (Pflicht)", voll: true, pflicht: true },
      ], async (d) => { await api("/api/admin/storno", { journal_id: j.id, grund: d.grund }); toast("Storniert.", true); laden(); }, "Stornieren");
    };
  };
  ["#j-von", "#j-bis", "#j-typ", "#j-mitglied"].forEach((s) => ($(s).onchange = laden));
  await laden();
};

// --- Berichte & Export
SEITEN.berichte = async (el) => {
  const admin = ich.rolle === "admin";
  el.innerHTML = `
  <div class="karte"><h2>Zeitraum</h2><div class="werkzeuge">
    <label>Von<input type="date" id="b-von" value="${monatsanfang()}"></label>
    <label>Bis<input type="date" id="b-bis" value="${heute()}"></label>
    <button class="btn primaer" id="b-zeigen">Bericht anzeigen</button>
    <button class="btn" id="b-drucken">Kassenbericht drucken</button>
    <button class="btn" id="b-kassenblatt">🧾 Kassenblatt drucken</button></div></div>
  <div class="zwei">
    <div class="karte"><h2>CSV-Export für Kassenwart / Steuerberater</h2>
      <p class="gedimmt">Semikolon-getrennt, öffnet direkt in Excel. Jeder Export wird protokolliert.</p>
      <div class="werkzeuge">
        <button class="btn" data-export="journal">Buchungsjournal</button>
        <button class="btn" data-export="artikel">Umsatz je Artikel</button>
        <button class="btn" data-export="salden">Offene Deckel</button>
        <button class="btn" data-export="lager">Lagerbewegungen</button>
        <button class="btn" data-export="barkasse">Barkasse</button>
        <button class="btn" data-export="protokoll">Änderungsprotokoll</button>
      </div></div>
    <div class="karte"><h2>Datensicherheit</h2>
      <p class="gedimmt">Die Datenbank wird täglich automatisch in <code>daten/backups</code> gesichert. Zusätzlich regelmäßig auf einen USB-Stick oder in die Cloud kopieren.</p>
      <div class="werkzeuge"><button class="btn" id="b-pruefen">Unveränderbarkeit prüfen</button>
      ${admin ? '<button class="btn" id="b-backup">Datenbank-Backup herunterladen</button>' : ""}</div>
      <p id="b-pruef-ergebnis"></p></div>
  </div>
  <div class="karte" id="b-bericht"></div>`;
  let daten = null;
  const zeigen = async () => {
    daten = await api(`/api/admin/bericht?von=${$("#b-von").value}&bis=${$("#b-bis").value}`);
    $("#b-bericht").innerHTML = berichtHtml(daten);
  };
  $("#b-zeigen").onclick = zeigen;
  $("#b-drucken").onclick = async () => { await zeigen(); drucken(berichtHtml(daten)); };
  $("#b-kassenblatt").onclick = async () => {
    const k = await api(`/api/admin/kassenblatt?von=${$("#b-von").value}&bis=${$("#b-bis").value}`);
    dialog("Kassenblatt drucken", [
      { typ: "info", html: `<p>Zeitraum ${datum(k.von)} – ${datum(k.bis)}. Das Kassenblatt zeigt je Tag alle Bareinnahmen mit Belegnummer,
        Ausgaben, Einlagen, Entnahmen und Tagesabschlüsse aus der Barkasse sowie Unterschriftsfelder.</p>
        <p>Anfangsbestand laut System: <b>${euro(k.anfang_cent)}</b> (aus dem letzten Tagesabschluss vor dem Zeitraum).</p>` },
      { name: "anfang", label: "Anderen Anfangsbestand verwenden (€, optional)", typ: "betrag", voll: true, platzhalter: komma(k.anfang_cent) },
    ], async (d) => {
      const anfang = d.anfang ? Math.round(parseFloat(d.anfang.replace(",", ".")) * 100) : k.anfang_cent;
      drucken(kassenblattHtml(k, anfang));
    }, "Drucken / PDF");
  };
  el.querySelectorAll("[data-export]").forEach((b) => (b.onclick = () =>
    download(`/api/admin/export/${b.dataset.export}.csv?von=${$("#b-von").value}&bis=${$("#b-bis").value}`)));
  $("#b-pruefen").onclick = async () => {
    const r = await api("/api/admin/pruefen");
    $("#b-pruef-ergebnis").innerHTML = r.ok
      ? `<span class="marke ok">✓ In Ordnung</span> ${r.journal_eintraege} Buchungen und ${r.protokoll_eintraege} Protokolleinträge lückenlos verkettet.`
      : `<span class="marke rot">Achtung</span> ${r.fehler.map(esc).join("<br>")}`;
  };
  if (admin) $("#b-backup").onclick = () => download("/api/admin/backup");
  await zeigen();
};

function kassenblattHtml(k, anfang) {
  // Alle Vorgänge der Barkasse in zeitlicher Reihenfolge, je Tag gruppiert
  const ereignisse = [
    ...k.zahlungen.map((z) => ({ art: "zahlung", zeit: z.zeit, tag: z.zeit.slice(0, 10), z })),
    ...k.bewegungen.map((b) => ({ art: "bewegung", zeit: b.zeit, tag: b.datum, b })),
    ...k.abschluesse.map((a) => ({ art: "abschluss", zeit: a.zeit, tag: a.zeit.slice(0, 10), a })),
  ].sort((x, y) => (x.tag + x.zeit).localeCompare(y.tag + y.zeit));
  const verzehr = Object.fromEntries(k.verzehr.map((v) => [v.tag, v.betrag_cent]));
  const tage = [...new Set([...ereignisse.map((e) => e.tag), ...Object.keys(verzehr)])].sort();
  const BEWEGUNG = { ausgabe: "Ausgabe", einlage: "Einlage", entnahme: "Entnahme", storno: "Storno" };
  let bestand = anfang, bar = 0, unbar = 0, ein = 0, aus = 0, korrektur = 0, letzterIst = null;
  const tageHtml = tage.map((tag) => {
    let tagBar = 0;
    const zeilen = ereignisse.filter((e) => e.tag === tag).map((e) => {
      if (e.art === "zahlung") {
        const z = e.z, istBar = z.zahlart === "bar";
        if (istBar) { tagBar += z.betrag_cent; bestand += z.betrag_cent; bar += z.betrag_cent; } else unbar += z.betrag_cent;
        return `<tr><td>${z.id}</td><td>${z.zeit.slice(11, 16)}</td><td>${esc(z.mitgliedsnr)} ${esc(z.vorname)} ${esc(z.nachname)}${z.typ === "zahlung_storno" ? " (Storno zu " + z.bezug_id + ")" : ""}</td>
          <td>${esc(z.zahlart)}${z.b_vorname ? " · bestätigt " + esc(z.b_vorname) + " " + esc(z.b_nachname) + (z.b_rolle === "mitglied" ? " (Mitglied)" : "") : ""}
            ${z.rolle === "gast" && z.b_rolle === "mitglied" && z.typ === "zahlung" ? (z.geprueft_von ? `<br><small>✓ geprüft: ${esc(z.geprueft_von)}</small>` : "<br><small><b>⚠ Prüfung durch Vorstand offen</b></small>") : ""}</td>
          <td class="r">${istBar ? euro(z.betrag_cent) : ""}</td><td class="r"></td><td class="r">${istBar ? "" : euro(z.betrag_cent)}</td></tr>`;
      }
      if (e.art === "bewegung") {
        const b = e.b;
        bestand += b.betrag_cent;
        if (b.typ === "storno") korrektur += b.betrag_cent; else if (b.betrag_cent > 0) ein += b.betrag_cent; else aus -= b.betrag_cent;
        return `<tr><td>K${b.id}</td><td>${b.zeit.slice(11, 16)}</td><td>${BEWEGUNG[b.typ]}: ${esc(b.zweck)}${b.empfaenger ? " · " + esc(b.empfaenger) : ""}</td>
          <td>${b.beleg_nr ? "Beleg " + esc(b.beleg_nr) : ""}${b.vorname ? " · " + esc(b.vorname) + " " + esc(b.nachname) : ""}</td>
          <td class="r">${b.betrag_cent > 0 ? euro(b.betrag_cent) : ""}</td><td class="r">${b.betrag_cent < 0 ? euro(-b.betrag_cent) : ""}</td><td></td></tr>`;
      }
      const a = e.a;
      bestand = a.ist_cent; letzterIst = a;
      return `<tr class="abschluss"><td>A${a.id}</td><td>${a.zeit.slice(11, 16)}</td><td colspan="2"><b>Tagesabschluss:</b> gezählt ${euro(a.ist_cent)}, Soll ${euro(a.soll_cent)},
        Differenz ${euro(a.differenz_cent)}${a.notiz ? " – " + esc(a.notiz) : ""}${a.vorname ? " · " + esc(a.vorname) + " " + esc(a.nachname) : ""}</td><td></td><td></td><td></td></tr>`;
    }).join("");
    return `<section class="kb-tag"><h2>${new Date(tag + "T00:00").toLocaleDateString("de-DE", { weekday: "long", day: "2-digit", month: "2-digit", year: "numeric" })}</h2>
      <p class="gedimmt">Verzehr auf Deckel an diesem Tag: ${euro(verzehr[tag] || 0)}</p>
      <table><thead><tr><th>Beleg</th><th>Uhrzeit</th><th>Vorgang</th><th>Art</th><th class="r">Einnahme bar</th><th class="r">Ausgabe bar</th><th class="r">unbar</th></tr></thead>
      <tbody>${zeilen || '<tr><td colspan="7" class="gedimmt">Keine Kassenvorgänge</td></tr>'}
      <tr><th colspan="4">Summe Bareinnahmen des Tages</th><th class="r">${euro(tagBar)}</th><th></th><th></th></tr>
      <tr><th colspan="4">Kassenbestand laut System nach diesem Tag</th><th class="r">${euro(bestand)}</th><th></th><th></th></tr></tbody></table></section>`;
  }).join("");
  const leer = (n) => Array.from({ length: n }, () => '<tr class="leerzeile"><td>&nbsp;</td><td></td><td></td><td></td><td></td><td></td></tr>').join("");
  return `<div class="bericht kassenblatt">
    <h1>Kassenblatt – ${esc(k.vereinsname)}</h1>
    <p>Zeitraum ${datum(k.von)} bis ${datum(k.bis)} · erstellt ${zeit(k.erstellt)}</p>
    <table><tbody>
      <tr><td>Anfangsbestand Barkasse</td><td class="r">${euro(anfang)}</td></tr>
      <tr><td>+ Bareinnahmen im Zeitraum</td><td class="r">${euro(bar)}</td></tr>
      <tr><td>+ Einlagen (z. B. Wechselgeld)</td><td class="r">${euro(ein)}</td></tr>
      <tr><td>− Ausgaben und Entnahmen</td><td class="r">${euro(aus)}</td></tr>
      ${korrektur ? `<tr><td>± Stornos von Barkassen-Einträgen</td><td class="r">${euro(korrektur)}</td></tr>` : ""}
      <tr><th>= Kassenbestand laut System am Ende</th><th class="r">${euro(bestand)}</th></tr>
      <tr><td>Zuletzt gezählt (Tagesabschluss)</td><td class="r">${letzterIst ? euro(letzterIst.ist_cent) + " am " + zeit(letzterIst.zeit) : "________________"}</td></tr>
      <tr><td>Unbare Zahlungseingänge (Überweisung/PayPal, zur Info)</td><td class="r">${euro(unbar)}</td></tr>
    </tbody></table>
    ${tageHtml || '<p class="gedimmt">Keine Buchungen im Zeitraum.</p>'}
    <section><h2>Nachträge (handschriftlich)</h2>
      <table><thead><tr><th>Datum</th><th>Beleg-Nr.</th><th>Zweck / Empfänger</th><th></th><th class="r">Betrag</th><th>Kürzel</th></tr></thead><tbody>${leer(4)}</tbody></table>
      <p class="gedimmt">Ausgaben bitte möglichst direkt in der Verwaltung unter „Barkasse“ erfassen.</p></section>
    <section class="unterschriften"><div>Kassenwart</div><div>Kassenprüfer / Vorstand</div></section>
  </div>`;
}

function berichtHtml(d) {
  const summe = (l, k) => l.reduce((s, x) => s + x[k], 0);
  const netto = (b, satz) => Math.round(b / (1 + satz / 100));
  return `<div class="bericht">
    <h1>${esc(d.vereinsname)} – Kassenbericht</h1>
    <p class="gedimmt">Zeitraum ${datum(d.von)} bis ${datum(d.bis)} · erstellt ${zeit(d.erstellt)}</p>
    <section><h2>Umsatz nach Steuersatz</h2><table><thead><tr><th>MwSt-Satz</th><th class="r">Brutto</th><th class="r">Netto</th><th class="r">Steuer</th></tr></thead><tbody>
      ${d.mwst.map((m) => `<tr><td>${m.mwst_satz} %</td><td class="r">${euro(m.brutto_cent)}</td><td class="r">${euro(netto(m.brutto_cent, m.mwst_satz))}</td><td class="r">${euro(m.brutto_cent - netto(m.brutto_cent, m.mwst_satz))}</td></tr>`).join("")}
      <tr><th>Summe</th><th class="r">${euro(summe(d.mwst, "brutto_cent"))}</th><th></th><th></th></tr></tbody></table>
      <p class="gedimmt">Darin enthalten: ${d.stornos.anzahl} Stornos über ${euro(d.stornos.betrag_cent)}.</p></section>
    <section><h2>Zahlungseingänge</h2><table><thead><tr><th>Zahlart</th><th class="r">Anzahl</th><th class="r">Betrag</th></tr></thead><tbody>
      ${d.zahlungen.map((z) => `<tr><td>${esc(z.zahlart)}</td><td class="r">${z.anzahl}</td><td class="r">${euro(z.betrag_cent)}</td></tr>`).join("") || '<tr><td colspan="3" class="gedimmt">Keine</td></tr>'}
      <tr><th>Summe</th><th></th><th class="r">${euro(summe(d.zahlungen, "betrag_cent"))}</th></tr></tbody></table></section>
    <section><h2>Umsatz je Artikel</h2><table><thead><tr><th>Artikel</th><th>Preis</th><th class="r">MwSt</th><th class="r">Menge</th><th class="r">Umsatz</th></tr></thead><tbody>
      ${d.artikel.map((a) => `<tr><td>${esc(a.artikelname)}</td><td>${a.gastpreis ? "Gast" : "Mitglied"}</td><td class="r">${a.mwst_satz} %</td><td class="r">${a.menge}</td><td class="r">${euro(a.betrag_cent)}</td></tr>`).join("") || '<tr><td colspan="5" class="gedimmt">Keine Verkäufe</td></tr>'}
    </tbody></table></section>
    ${d.startgelder.length ? `<section><h2>Startgelder</h2><table><thead><tr><th>Turnier</th><th class="r">Teilnehmer</th><th class="r">Betrag</th></tr></thead><tbody>
      ${d.startgelder.map((t) => `<tr><td>${esc(t.artikelname.replace(/^Startgeld: /, ""))}</td><td class="r">${t.anzahl}</td><td class="r">${euro(t.betrag_cent)}</td></tr>`).join("")}
      <tr><th>Summe</th><th></th><th class="r">${euro(summe(d.startgelder, "betrag_cent"))}</th></tr></tbody></table></section>` : ""}
    <section><h2>Vereinsbewirtung (Eigenverbrauch, nicht im Umsatz)</h2><table><thead><tr><th>Vereinskonto</th><th>Artikel</th><th class="r">Menge</th><th class="r">Wert</th></tr></thead><tbody>
      ${d.bewirtung.map((b) => `<tr><td>${esc(b.konto)}</td><td>${esc(b.artikelname)}</td><td class="r">${b.menge}</td><td class="r">${euro(b.betrag_cent)}</td></tr>`).join("") || '<tr><td colspan="4" class="gedimmt">Keine Bewirtung</td></tr>'}
      <tr><th>Summe</th><th></th><th></th><th class="r">${euro(summe(d.bewirtung, "betrag_cent"))}</th></tr></tbody></table>
      <p class="gedimmt">Gutschriften an Mitglieder (z. B. Helfer-Freigetränke): ${d.gutschriften.anzahl} über ${euro(d.gutschriften.betrag_cent)}, gegengebucht auf Vereinskonten.</p></section>
    <section><h2>Offene Deckel zum ${datum(d.bis)}</h2><table><thead><tr><th>Nr.</th><th>Name</th><th class="r">Saldo</th></tr></thead><tbody>
      ${d.salden.map((s) => `<tr><td>${esc(s.mitgliedsnr)}</td><td>${esc(s.nachname)}, ${esc(s.vorname)}</td><td class="r">${euro(s.saldo_cent)}</td></tr>`).join("") || '<tr><td colspan="3" class="gedimmt">Keine offenen Deckel</td></tr>'}
      <tr><th></th><th>Summe</th><th class="r">${euro(summe(d.salden, "saldo_cent"))}</th></tr></tbody></table></section>
    <section><h2>Lagerbestand (aktuell)</h2><table><thead><tr><th>Artikel</th><th class="r">Bestand</th><th class="r">Mindestbestand</th></tr></thead><tbody>
      ${d.lager.map((a) => `<tr class="${a.bestand <= a.mindestbestand ? "knapp" : ""}"><td>${esc(a.name)}</td><td class="r">${a.bestand}</td><td class="r">${a.mindestbestand}</td></tr>`).join("")}
    </tbody></table></section></div>`;
}

// --- Protokoll
const AKTIONEN = { mitglied_angelegt: "Mitglied angelegt", mitglied_geaendert: "Mitglied geändert", pin_zurueckgesetzt: "PIN zurückgesetzt",
  pin_selbst_gesetzt: "PIN selbst gesetzt", artikel_angelegt: "Artikel angelegt", artikel_geaendert: "Artikel/Preis geändert",
  einstellung_geaendert: "Einstellung geändert", export: "Export", backup_heruntergeladen: "Backup heruntergeladen",
  einrichtung: "Ersteinrichtung", demo_daten: "Demo-Daten" };

SEITEN.protokoll = async (el) => {
  const l = await api("/api/admin/protokoll");
  el.innerHTML = `<p class="gedimmt">Alle Änderungen an Stammdaten (Preise, Mitglieder, PINs, Einstellungen) werden hier unveränderbar festgehalten.</p>
  <div class="karte tabelle-wrap"><table><thead><tr><th>Nr.</th><th>Zeit</th><th>Benutzer</th><th>Aktion</th><th>Details</th></tr></thead><tbody>
  ${l.map((p) => `<tr><td>${p.id}</td><td>${zeit(p.zeit)}</td><td>${esc(p.vorname || "System")} ${esc(p.nachname || "")}</td>
    <td>${AKTIONEN[p.aktion] || esc(p.aktion)}</td><td><code style="font-size:.8rem;word-break:break-all">${esc(p.details)}</code></td></tr>`).join("")}
  </tbody></table></div>`;
};

// --- Einstellungen
SEITEN.einstellungen = async (el) => {
  if (ich.rolle !== "admin") { el.innerHTML = '<p class="gedimmt">Nur für Admins.</p>'; return; }
  const e = await api("/api/admin/einstellungen");
  const status = await api("/api/admin/status");
  const felder = [
    ["vereinsname", "Name des Vereins", "text"],
    ["kasse_timeout_sekunden", "Automatische Abmeldung an der Kasse nach (Sekunden)", "number"],
    ["storno_minuten_selbst", "Mitglied darf eigene letzte Buchung stornieren innerhalb von (Minuten)", "number"],
    ["max_pin_fehlversuche", "PIN-Fehlversuche bis zur Sperre", "number"],
    ["sperre_minuten", "Dauer der Sperre (Minuten)", "number"],
  ];
  el.innerHTML = `<div class="zwei" style="align-items:start">
  <form class="karte" id="e-form" style="display:flex;flex-direction:column;gap:.75rem">
    <h2>Einstellungen</h2>
    ${felder.map(([k, t, typ]) => `<label>${t}<input name="${k}" type="${typ}" value="${esc(e[k])}"></label>`).join("")}
    <label class="check"><input type="checkbox" name="vier_augen_zahlung" ${e.vier_augen_zahlung === "1" ? "checked" : ""}>
      Vier-Augen-Prinzip: Vorstandsmitglieder dürfen ihre eigene Zahlung nicht selbst bestätigen</label>
    <div><button class="btn primaer">Speichern</button></div></form>
  <div class="karte" style="display:flex;flex-direction:column;gap:.9rem">
    <h2>Vereinsdesign</h2>
    <div class="logo-vorschau"><span data-wappen="mittel" style="margin:0"></span>
      <div style="color:#fff"><b style="font-family:var(--schrift-titel);text-transform:uppercase;font-size:1.3rem">${esc(e.vereinsname)}</b><br>
      <small>So erscheint es an der Kasse und hier in der Verwaltung.</small></div></div>
    <label>Vereinsfarbe
      <span style="display:flex;gap:.5rem;align-items:center"><input type="color" id="d-farbe" value="${esc(e.vereinsfarbe)}" style="width:64px;height:44px;padding:2px">
      <input id="d-farbcode" value="${esc(e.vereinsfarbe)}" style="width:8rem"><button type="button" class="btn" id="d-farbe-speichern">Farbe übernehmen</button></span></label>
    <label>Vereinslogo / Wappen (PNG, JPG oder WebP, am besten mit transparentem Hintergrund)
      <input type="file" id="d-logo" accept="image/png,image/jpeg,image/webp"></label>
    <div class="werkzeuge">${status.logo ? '<button type="button" class="btn gefahr" id="d-logo-weg">Logo entfernen</button>' : '<span class="gedimmt">Noch kein Logo – es wird ein Wappen mit den Initialen angezeigt.</span>'}</div>
  </div></div>`;
  designAnwenden(status);
  $("#e-form").onsubmit = async (ev) => {
    ev.preventDefault();
    const d = Object.fromEntries(new FormData(ev.target));
    d.vier_augen_zahlung = ev.target.vier_augen_zahlung.checked ? "1" : "0";
    try { await api("/api/admin/einstellungen", d); toast("Gespeichert.", true); start(); } catch (err) { toast(err.message); }
  };
  // Farbe: Live-Vorschau, Speichern per Knopf
  $("#d-farbe").oninput = (ev) => { $("#d-farbcode").value = ev.target.value.toUpperCase(); document.documentElement.style.setProperty("--verein", ev.target.value); };
  $("#d-farbcode").oninput = (ev) => { if (/^#[0-9a-f]{6}$/i.test(ev.target.value)) { $("#d-farbe").value = ev.target.value; document.documentElement.style.setProperty("--verein", ev.target.value); } };
  $("#d-farbe-speichern").onclick = async () => {
    try { await api("/api/admin/einstellungen", { vereinsfarbe: $("#d-farbcode").value.toUpperCase() }); toast("Vereinsfarbe gespeichert.", true); }
    catch (err) { toast(err.message); }
  };
  $("#d-logo").onchange = (ev) => {
    const datei = ev.target.files[0]; if (!datei) return;
    if (datei.size > 2_000_000) return toast("Das Logo ist zu groß (max. 2 MB).");
    const leser = new FileReader();
    leser.onload = async () => {
      try { const r = await api("/api/admin/logo", { daten: leser.result }); designAnwenden(r); toast("Logo gespeichert.", true); neuLaden(); }
      catch (err) { toast(err.message); }
    };
    leser.readAsDataURL(datei);
  };
  if ($("#d-logo-weg")) $("#d-logo-weg").onclick = async () => {
    if (!confirm("Logo entfernen? Es wird dann ein Wappen mit den Initialen angezeigt.")) return;
    try { const r = await api("/api/admin/logo-entfernen", {}); designAnwenden(r); toast("Logo entfernt.", true); neuLaden(); }
    catch (err) { toast(err.message); }
  };
};

start().catch((e) => toast(e.message));
