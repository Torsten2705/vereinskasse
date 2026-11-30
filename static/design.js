// Vereinsdesign für Kasse und Verwaltung: setzt die Vereinsfarbe und füllt alle [data-wappen]-Platzhalter
// mit dem hochgeladenen Logo – oder, falls keines da ist, mit einem Ersatz-Wappen aus den Initialen.
"use strict";

function vereinsInitialen(name) {
  const woerter = String(name || "").replace(/\be\.?\s?V\.?/gi, "").split(/[\s\-]+/).filter(Boolean);
  if (woerter.length === 1) return woerter[0].slice(0, 3).toUpperCase();
  return woerter.slice(0, 3).map((w) => w[0]).join("").toUpperCase();
}

function ersatzWappen(name) {
  const ini = vereinsInitialen(name).replace(/[&<>"]/g, "");
  return `<svg class="wappen-ersatz" viewBox="0 0 100 120" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Wappen">
    <path d="M50 4 L94 16 V58 C94 86 74 106 50 116 C26 106 6 86 6 58 V16 Z" fill="#fff"/>
    <path d="M50 10 L88 20 V58 C88 82 71 99 50 108 C29 99 12 82 12 58 V20 Z" fill="var(--verein)"/>
    <path d="M12 44 L88 30 V46 L12 60 Z" fill="#fff" opacity=".18"/>
    <text x="50" y="${ini.length > 2 ? 72 : 75}" text-anchor="middle" fill="#fff" font-size="${ini.length > 2 ? 30 : 38}">${ini}</text>
  </svg>`;
}

function designAnwenden(info) {
  if (!info) return;
  if (info.farbe) document.documentElement.style.setProperty("--verein", info.farbe);
  document.querySelectorAll("[data-wappen]").forEach((platz) => {
    const groesse = platz.dataset.wappen;
    platz.innerHTML = info.logo
      ? `<img class="wappen ${groesse}" src="${info.logo}" alt="Vereinswappen">`
      : ersatzWappen(info.vereinsname).replace('class="wappen-ersatz"', `class="wappen wappen-ersatz ${groesse}"`);
  });
}
