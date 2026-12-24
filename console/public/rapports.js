// Onglet « Rapports » : fabrication en cours, puis liste des rapports à télécharger en Word ou en PDF.
// Utilise les fonctions de app.js (el, api, $, num, dateFmt, panel, progressBlock, describeTitle, refreshRuns).
"use strict";

const rapState = { loadedAt: 0, request: 0, active: new Set(), seen: new Set() };
const isReport = (run) => /^rapport(_modele)?( |$)/.test(run.title || "");

function downloadLink(f) {
  const name = f.type === "docx" ? "Word" : "PDF";
  const size = f.taille ? ` (${num(Math.max(1, Math.round(f.taille / 1000)))} ko)` : "";
  return el("a", { href: `/api/rapports?fichier=${encodeURIComponent(f.chemin)}`, download: true, text: `${name}${size}` });
}

function renderReports({ rapports, total }) {
  const juridique = (r) => secteurDe(r) === "Droit";
  const etat = (r) => (r.theme === "modele" ? "À remplir" : r.droit ? "Partie juridique remplie, à valider"
    : `Brouillon, partie ${juridique(r) ? "juridique" : "de contrôle"} à rédiger`);
  const contexte = (r) => [secteurDe(r), r.theme === "modele" ? "" : traduit(nomsPays, r.pays?.pays_iso || "FR", "France")].filter(Boolean).join(", ");
  const body = rapports.length
    ? el("div", { class: "table-wrap" }, el("table", { class: "result-table" },
      el("thead", {}, el("tr", {}, ["Rapport", "Télécharger", "Secteur et pays", "État", "Pages", "Fabriqué le"].map((c) => el("th", { scope: "col", class: c === "Pages" ? "num" : null, text: c })))),
      el("tbody", {}, rapports.map((r) => el("tr", {},
        el("td", {}, el("strong", { text: r.nom || r.theme })), el("td", {}, el("span", { class: "rap-files" }, r.fichiers.map(downloadLink))), el("td", { text: contexte(r) }), el("td", { text: etat(r) }),
        el("td", { class: "num", text: num(r.pages) }), el("td", { text: dateFmt.format(new Date(r.cree_le)) }))))))
    : el("p", { class: "empty", text: "Aucun rapport pour l'instant. Ouvrez « Rapport sur un thème » ci-dessus, tapez un thème et lancez." });
  $("rap-list").replaceChildren(panel("Rapports à télécharger", body, true));
  if (total > rapports.length) $("rap-list").append(el("p", { class: "section-note", text: `Les ${rapports.length} plus récents sur ${total}.` }));
}

window.loadRapportsView = async (force = false) => {
  if (!force && Date.now() - rapState.loadedAt < 60000) return;
  const request = ++rapState.request;
  $("rap-status").textContent = "Lecture en cours…";
  try {
    const data = await api("/api/rapports");
    if (request !== rapState.request) return;
    renderReports(data);
    rapState.loadedAt = Date.now();
    $("rap-status").textContent = `Lu à ${new Date().toLocaleTimeString("fr-FR")}`;
  } catch (err) {
    if (request !== rapState.request) return;
    $("rap-status").textContent = "";
    $("rap-list").replaceChildren(el("p", { class: "banner", role: "alert", text: `Rapports indisponibles : ${err.message}` }));
  }
};

/* Appelé par le registre à chaque actualisation : suit les rapports lancés, puis recharge la liste. */
window.onRunsRefreshed = (runs) => {
  const reports = runs.filter(isReport);
  const active = reports.filter((r) => r.status !== "completed");
  const finished = reports.filter((r) => r.status === "completed" && rapState.active.has(r.id));
  for (const r of finished) if (r.conclusion !== "success") rapState.seen.add(r.id);
  $("rap-progress").replaceChildren(
    ...active.map((r) => el("div", { class: "rap-run" }, el("strong", { text: `En fabrication : ${describeTitle(r.title).label.replace(/^Rapports(, )?/, "") || "modèle vierge"}` }),
      progressBlock(r) || el("p", { class: "muted", text: "En attente de démarrage…" }))),
    ...reports.filter((r) => rapState.seen.has(r.id)).map((r) => el("p", { class: "banner", role: "alert",
      text: `Le rapport « ${describeTitle(r.title).label.replace(/^Rapports(, )?/, "") || "modèle vierge"} » n'a pas pu être fabriqué. La raison est dans « Lancer et suivre », en ouvrant cette exécution.` })));
  rapState.active = new Set(active.map((r) => r.id));
  if (finished.length) window.loadRapportsView(true);
};

$("rap-refresh").addEventListener("click", () => { window.loadRapportsView(true); refreshRuns(); });
