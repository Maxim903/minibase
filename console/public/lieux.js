// Pays, villes et langues DataForSEO : listes de choix des formulaires et onglet « Pays et villes ».
// Utilise les fonctions de app.js (el, api, $, num, panel).
"use strict";

const lieuxState = { pays: null, details: new Map(), choisi: null, q: "", categorie: "ville", shown: 200 };
const SERVICE = { google: 1, ads: 2 };
const CATEGORIES = { ville: "Villes et communes", region: "Régions et départements", quartier: "Quartiers et arrondissements", autre: "Aéroports, universités, parcs", tout: "Tous les lieux" };
const plat = (s) => String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();

const nomsPays = new Intl.DisplayNames(["fr"], { type: "region" });
const nomsLangues = new Intl.DisplayNames(["fr"], { type: "language" });
function traduit(noms, code, defaut) {
  try { const n = noms.of(code); return n && n !== code ? n : defaut; } catch { return defaut; }
}

/** Liste des pays, lue une seule fois ; un échec pourra être retenté. */
function lirePays() {
  lieuxState.pays ??= api("/api/rapports?lieux=pays").then((d) => {
    d.pays = d.pays.map((p) => ({ ...p, fr: traduit(nomsPays, p.iso, p.nom) })).sort((a, b) => a.fr.localeCompare(b.fr, "fr"));
    lieuxState.noms = new Map(d.pays.map((p) => [p.code, p.fr]));
    d.langues = d.langues.map(([code, nom]) => [code, traduit(nomsLangues, code, nom)]);
    return d;
  }).catch((err) => { lieuxState.pays = null; throw err; });
  return lieuxState.pays;
}

function lireDetails(iso) {
  if (!lieuxState.details.has(iso)) {
    lieuxState.details.set(iso, api(`/api/rapports?lieux=${iso}`).then((d) => d.lieux.map(([code, nom, region, type, categorie, services]) =>
      ({ code, nom, region, type, categorie, services, cherche: plat(`${nom} ${region} ${code}`) })))
      .catch((err) => { lieuxState.details.delete(iso); throw err; }));
  }
  return lieuxState.details.get(iso);
}

/** Les mots cherchés sont tous présents ; les noms qui commencent par la recherche passent devant. */
function chercher(lieux, q, garde = () => true) {
  const mots = plat(q).split(" ").filter(Boolean);
  const trouves = lieux.filter((l) => garde(l) && mots.every((m) => l.cherche.includes(m)));
  if (!mots.length) return trouves;
  const debut = plat(q);
  const rang = (l) => { const n = plat(l.nom); return n === debut ? 0 : n.startsWith(debut) ? 1 : 2; };
  return trouves.map((l) => [rang(l), l]).sort((a, b) => a[0] - b[0]).map(([, l]) => l);
}

/** Langue proposée pour un pays : celle de la base de mots-clés, sinon la langue la plus probable du pays. */
function langueProposee(pays, langues) {
  if (!pays) return "fr";
  let probable = "";
  try { probable = new Intl.Locale(`und-${pays.iso}`).maximize().language; } catch { /* territoire inconnu */ }
  if (pays.langues_labs.length) return pays.langues_labs.includes(probable) ? probable : pays.langues_labs[0];
  return langues.some(([c]) => c === probable) ? probable : "en";
}

/* Listes de choix des formulaires --------------------------------------------------------------- */
// Le champ d'origine (le code) reste visible et modifiable : les listes ne font que le remplir.
async function brancherLieux(form, spec) {
  const champ = (w) => spec.params.find((p) => p.widget === w);
  const pLieu = champ("lieu"), pPays = champ("pays") || pLieu, pVille = champ("ville"), pVilles = champ("villes"), pLangue = champ("langue");
  if (!pPays) return;
  const note = el("p", { class: "hint", role: "status", text: "Lecture de la liste des pays…" });
  form.elements[pPays.name].closest("div").append(note);
  let d;
  try {
    d = await lirePays();
  } catch (err) {
    note.textContent = `${err.message} En attendant, saisissez le code à la main.`;
    form.addEventListener("focusin", () => { note.remove(); brancherLieux(form, spec); }, { once: true });
    return;
  }
  note.remove();
  const code = form.elements[pPays.name];
  const labs = !pLieu; // ces collectes passent par la base de mots-clés, limitée à certains pays
  const possibles = d.pays.filter((p) => (labs ? p.langues_labs.length : p.services & SERVICE.google));
  const idPays = `${code.id}-pays`;
  const select = el("select", { id: idPays }, possibles.map((p) => el("option", { value: p.iso, "data-code": p.code, text: `${p.fr} (${p.iso}, ${p.code ?? "sans code"})` })));
  select.value = possibles.find((p) => String(p.code) === code.value)?.iso || "FR"; // pays déjà rempli par un autre onglet
  const courant = () => possibles.find((p) => p.iso === select.value);

  /** Recherche + liste de villes ; remplir() reçoit le code choisi (ou null). */
  function choixVille(input, { vide, garde, remplir }) {
    const q = el("input", { type: "text", placeholder: "Chercher une ville ou un code", autocomplete: "off", spellcheck: "false", "aria-label": "Chercher une ville" });
    const liste = el("select", { "aria-label": "Ville" });
    const tout = el("input", { type: "checkbox" });
    const compte = el("p", { class: "hint", "aria-live": "polite" });
    let demande = 0;
    async function remplirListe() {
      const id = ++demande, pays = courant();
      compte.textContent = "Lecture des villes…";
      let lieux;
      try { lieux = await lireDetails(pays.iso); } catch (err) { if (id === demande) compte.textContent = err.message; return; }
      if (id !== demande) return;
      const admis = (l) => garde(l) && (tout.checked || l.categorie === "ville");
      const total = lieux.filter(admis).length, trouves = chercher(lieux, q.value, admis);
      // La ville déjà choisie reste toujours dans la liste, même au-delà des 300 premières.
      const choisie = q.value.trim() ? null : lieux.find((l) => String(l.code) === input.value);
      const montres = [...(choisie ? [choisie] : []), ...trouves.filter((l) => l !== choisie).slice(0, 300)];
      liste.replaceChildren(el("option", { value: "", text: vide(pays) }),
        ...montres.map((l) => el("option", { value: l.code, text: `${l.nom}${l.region ? `, ${l.region}` : ""} (${l.code})` })));
      if (choisie) liste.value = input.value;
      compte.textContent = q.value.trim() ? `${num(trouves.length)} résultat(s)${trouves.length > 300 ? ", les 300 premiers sont affichés : précisez" : ""}`
        : `${num(total)} ${tout.checked ? "lieux" : "villes"} pour ${pays.fr}. Tapez un nom pour filtrer.`;
      if (q.value.trim() && trouves.length) { liste.value = String(trouves[0].code); remplir(liste.value); }
    }
    let delai;
    q.addEventListener("input", () => { clearTimeout(delai); delai = setTimeout(remplirListe, 200); });
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") e.preventDefault(); });
    tout.addEventListener("change", remplirListe);
    liste.addEventListener("change", () => remplir(liste.value));
    input.before(el("div", { class: "lieu" }, q, liste, el("label", { class: "check" }, tout, "Aussi les régions, départements et quartiers"), compte));
    remplirListe();
    return { remplirListe, vider: () => { q.value = ""; } };
  }

  code.before(el("div", { class: "lieu" }, select));
  form.querySelector(`label[for="${code.id}"]`).htmlFor = idPays;
  code.setAttribute("aria-label", `${pPays.label} : code DataForSEO`);
  code.classList.add("code-lieu");
  const villes = [];
  if (pLieu) villes.push(choixVille(code, { vide: (p) => (p.code ? `Tout le pays (${p.code})` : "Choisissez une ville"),
    garde: (l) => l.services & SERVICE.google, remplir: (v) => { code.value = v || courant().code || ""; } }));
  if (pVille) {
    const input = form.elements[pVille.name];
    input.classList.add("code-lieu");
    villes.push(choixVille(input, { vide: (p) => `Tout le pays (${p.code})`, garde: (l) => l.services & SERVICE.google, remplir: (v) => { input.value = v; } }));
  }
  if (pVilles) {
    const input = form.elements[pVilles.name];
    let choix = "";
    villes.push(choixVille(input, { vide: () => "Choisissez une ville", garde: (l) => l.services & SERVICE.ads, remplir: (v) => { choix = v; } }));
    input.before(el("button", { type: "button", class: "secondary ajouter-ville", onclick: () => {
      const codes = input.value.split(",").map((c) => c.trim()).filter(Boolean);
      if (choix && !codes.includes(choix)) input.value = [...codes, choix].join(",");
    } }, "Ajouter cette ville"));
  }

  let langue = null;
  if (pLangue) {
    const input = form.elements[pLangue.name];
    langue = el("select", { id: `${input.id}-liste` });
    langue.addEventListener("change", () => { input.value = langue.value; });
    input.before(el("div", { class: "lieu" }, langue));
    form.querySelector(`label[for="${input.id}"]`).htmlFor = langue.id;
    input.hidden = true;
  }
  function remplirLangues(proposer) {
    if (!langue) return;
    const input = form.elements[pLangue.name], pays = courant();
    const connues = pays.langues_labs.map((c) => [c, traduit(nomsLangues, c, c)]);
    const autres = labs ? [] : d.langues.filter(([c]) => !pays.langues_labs.includes(c)).sort((a, b) => a[1].localeCompare(b[1], "fr"));
    const option = ([c, n]) => el("option", { value: c, text: `${n} (${c})` });
    langue.replaceChildren(...(connues.length ? [el("optgroup", { label: `Langues de la base de mots-clés, ${pays.fr}` }, connues.map(option))] : []),
      ...(autres.length ? [el("optgroup", { label: "Autres langues de Google" }, autres.map(option))] : []));
    if (proposer) input.value = langueProposee(pays, d.langues);
    langue.value = input.value;
  }
  select.addEventListener("change", () => {
    code.value = courant().code ?? "";
    for (const n of [pVille, pVilles]) if (n) form.elements[n.name].value = "";
    for (const v of villes) { v.vider(); v.remplirListe(); }
    remplirLangues(true);
  });
  remplirLangues(select.value !== "FR");
}
window.brancherLieux = brancherLieux;
/** Nom d'un code choisi dans un formulaire, pour l'afficher avant de lancer. */
window.nomLieu = (form, code) => [...form.querySelectorAll(".lieu option")]
  .find((o) => o.value === String(code) || o.dataset.code === String(code))?.text;

/* Onglet « Pays et villes » ------------------------------------------------------------------- */
function telecharger(nom, lignes) {
  // Une cellule qui commence par = + - @ serait lue comme une formule par un tableur.
  const cellule = (v) => { const t = String(v ?? ""); return `"${(/^[=+\-@]/.test(t) ? `'${t}` : t).replace(/"/g, '""')}"`; };
  const url = URL.createObjectURL(new Blob([`\ufeff${lignes.map((l) => l.map(cellule).join(";")).join("\r\n")}`], { type: "text/csv;charset=utf-8" }));
  el("a", { href: url, download: nom }).click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
const oui = (x) => (x ? "Oui" : "Non");

function renderPays(d) {
  const q = el("input", { type: "search", placeholder: "Chercher un pays, un code…", "aria-label": "Chercher un pays" });
  const corps = el("div", { class: "table-wrap lieux-scroll" });
  function lignes() {
    const m = plat(q.value);
    const pays = d.pays.filter((p) => plat(`${p.fr} ${p.nom} ${p.iso} ${p.code}`).includes(m));
    corps.replaceChildren(pays.length ? el("table", { class: "result-table" },
      el("thead", {}, el("tr", {}, ["Pays", "Code DataForSEO", "Code ISO", "Villes", "Base de mots-clés (langues)"].map((t, i) => el("th", { scope: "col", class: i === 3 ? "num" : null, text: t })))),
      el("tbody", {}, pays.map((p) => el("tr", { class: p.iso === lieuxState.choisi ? "choisi" : null },
        el("td", {}, el("button", { type: "button", class: "link-button", onclick: () => ouvrirPays(d, p.iso), text: p.fr })),
        el("td", {}, el("code", { text: p.code ?? "aucun" })), el("td", { text: p.iso }), el("td", { class: "num", text: num(p.villes) }),
        el("td", { text: p.langues_labs.map((c) => traduit(nomsLangues, c, c)).join(", ") || "Non" }))))) : el("p", { class: "empty", text: "Aucun pays trouvé." }));
  }
  q.addEventListener("input", lignes);
  lignes();
  const total = d.pays.reduce((a, p) => a + p.villes, 0);
  $("lieux-pays").replaceChildren(panel(`${num(d.pays.length)} pays et territoires, ${num(total)} villes et communes`, el("div", {},
    el("div", { class: "explorer explorer-filters" }, q, el("button", { type: "button", class: "secondary", onclick: () => telecharger("pays-dataforseo.csv",
      [["Pays", "Nom DataForSEO", "Code DataForSEO", "Code ISO", "Villes", "Langues de la base de mots-clés"], ...d.pays.map((p) => [p.fr, p.nom, p.code, p.iso, p.villes, p.langues_labs.join(", ")])]) }, "Télécharger (tableur)")),
    corps), true));
}

async function ouvrirPays(d, iso) {
  Object.assign(lieuxState, { choisi: iso, q: "", categorie: "ville", shown: 200 });
  renderPays(d);
  const pays = d.pays.find((p) => p.iso === iso), zone = $("lieux-villes");
  zone.replaceChildren(el("p", { class: "loading", text: `Lecture des villes : ${pays.fr}…` }));
  let lieux;
  try { lieux = await lireDetails(iso); } catch (err) { zone.replaceChildren(el("p", { class: "banner", role: "alert", text: err.message })); return; }
  if (lieuxState.choisi !== iso) return;
  if (!pays.villes) lieuxState.categorie = "tout";
  const q = el("input", { type: "search", placeholder: "Chercher une ville, une région, un code…", "aria-label": "Chercher une ville" });
  const cat = el("select", { "aria-label": "Type de lieu" }, Object.entries(CATEGORIES).map(([k, nom]) => {
    const n = k === "tout" ? lieux.length : lieux.filter((l) => l.categorie === k).length;
    return el("option", { value: k, text: `${nom} (${num(n)})`, disabled: !n && k !== lieuxState.categorie });
  }));
  cat.value = lieuxState.categorie;
  const corps = el("div");
  const trouves = () => chercher(lieux, lieuxState.q, (l) => lieuxState.categorie === "tout" || l.categorie === lieuxState.categorie);
  function lignes() {
    const t = trouves();
    corps.replaceChildren(el("p", { class: "explorer-count", "aria-live": "polite", text: `${num(t.length)} lieu(x)${t.length > lieuxState.shown ? `, ${num(lieuxState.shown)} affichés` : ""}` }),
      t.length ? el("div", { class: "table-wrap lieux-scroll" }, el("table", { class: "result-table" },
        el("thead", {}, el("tr", {}, ["Lieu", "Code DataForSEO", "Région", "Type", "Résultats Google", "Google Ads"].map((x) => el("th", { scope: "col", text: x })))),
        el("tbody", {}, t.slice(0, lieuxState.shown).map((l) => el("tr", {}, el("td", {}, el("strong", { text: l.nom })), el("td", {}, el("code", { text: l.code })),
          el("td", { text: l.region || "–" }), el("td", { text: l.type }), el("td", { text: oui(l.services & SERVICE.google) }), el("td", { text: oui(l.services & SERVICE.ads) })))))) : el("p", { class: "empty", text: "Aucun lieu trouvé." }),
      ...(t.length > lieuxState.shown ? [el("button", { type: "button", class: "secondary more", onclick: () => { lieuxState.shown += 500; lignes(); } }, "Afficher plus")] : []));
  }
  q.addEventListener("input", () => { lieuxState.q = q.value; lieuxState.shown = 200; lignes(); });
  cat.addEventListener("change", () => { lieuxState.categorie = cat.value; lieuxState.shown = 200; lignes(); });
  lignes();
  zone.replaceChildren(panel(`${pays.fr} : code pays ${pays.code ?? "absent chez DataForSEO"} (${iso})`, el("div", {},
    el("div", { class: "explorer explorer-filters" }, q, cat, el("button", { type: "button", class: "secondary", onclick: () => telecharger(`villes-${iso}.csv`,
      [["Lieu", "Code DataForSEO", "Région", "Type", "Résultats Google", "Google Ads", "Pays", "Code pays"], ...trouves().map((l) => [l.nom, l.code, l.region, l.type, oui(l.services & 1), oui(l.services & 2), pays.fr, pays.code])]) }, "Télécharger (tableur)")),
    corps), true));
  zone.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
}

window.loadLieuxView = async () => {
  if ($("lieux-pays").childElementCount && lieuxState.pays) return;
  $("lieux-status").textContent = "Lecture en cours…";
  try {
    const d = await lirePays();
    renderPays(d);
    $("lieux-status").textContent = `Liste du ${dateFmt.format(new Date(d.mis_a_jour_le))}`;
  } catch (err) {
    $("lieux-status").textContent = "";
    $("lieux-pays").replaceChildren(el("p", { class: "banner", role: "alert", text: err.message }));
  }
};
