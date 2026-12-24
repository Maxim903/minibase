// Onglet « Visibilité » : études Vantedge. Synthèse, détail d'une recherche, classement des sites par famille.
// Utilise les fonctions de app.js (el, api, $, num, usd, day, panel, table) et de data.js (hbars, kpiList, pct).
"use strict";

const visState = { data: null, loadedAt: 0, sitesFilter: "ecart", shown: 30, request: 0 };
const NON_CLASSE = "à classer";
const plural = (n, one, many) => `${num(n)} ${n > 1 ? many : one}`;
const sum = (rows, get) => rows.reduce((a, r) => a + (get(r) || 0), 0);

/* Réponse de l'IA : Markdown réduit (titres, listes, gras), construit en nœuds, jamais en HTML. */
function answerNodes(text) {
  const clean = text
    .replace(/`?[ \t]*\[(Highlight (start|end)|(Début|Fin) de la mise en surbrillance)\][ \t]*`?/g, " ")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/\u2060[^\u2060\n[]*(?=\[\[\d+\]\])/g, "") // nom du site collé à l'appel de note
    .replace(/\[\[\d+\]\]\([^)]*\)/g, "") // appels de note : les sources sont listées à part
    .replace(/([\p{L}\d])\[[^\]]+\]\([^)]*\)/gu, "$1") // lien répété juste après son propre texte
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/[\u2060\u200b]/g, " ");
  const inline = (s) => s.split(/(\*\*[^*]+\*\*)/).filter(Boolean).map((part) =>
    (/^\*\*[^*]+\*\*$/.test(part) ? el("strong", { text: part.slice(2, -2) }) : part.replace(/`/g, "")));
  const out = [];
  let list = null;
  for (const raw of clean.split("\n")) {
    const line = raw.replace(/[ \t]+/g, " ").replace(/ ([.,])(?=\s|$)/g, "$1").trim();
    if (!line) continue;
    const item = line.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/);
    if (item) {
      if (!list) out.push(list = el("ul"));
      list.append(el("li", {}, inline(item[1])));
      continue;
    }
    list = null;
    const title = line.match(/^#{1,6}\s+(.*)$/);
    out.push(title ? el("h4", {}, inline(title[1])) : el("p", {}, inline(line)));
  }
  return out;
}

/* Synthèse ------------------------------------------------------------------------------ */
function familyBars(sites, get, unit) {
  const totals = new Map();
  for (const s of sites) {
    const f = s.famille || NON_CLASSE;
    totals.set(f, (totals.get(f) || 0) + get(s));
  }
  const total = sum([...totals], ([, n]) => n);
  const rows = [...totals].filter(([, n]) => n).sort((a, b) => (a[0] === NON_CLASSE) - (b[0] === NON_CLASSE) || b[1] - a[1]);
  return hbars(rows, {
    label: ([f]) => f, value: ([, n]) => n, fmt: (n) => pct(n, total),
    tipLines: ([f, n]) => [f, `${num(n)} ${unit} sur ${num(total)}`],
    empty: "Aucun site relevé.",
  });
}

const SITE_FILTERS = {
  ecart: ["Plus cités que classés", (s) => s.recherches_ia > s.recherches_google, (a, b) =>
    (b.recherches_ia - b.recherches_google) - (a.recherches_ia - a.recherches_google) || b.recherches_ia - a.recherches_ia],
  absents: ["Classés, jamais cités", (s) => s.recherches_google && !s.recherches_ia, (a, b) => b.recherches_google - a.recherches_google],
  cabinets: ["Cabinets et professionnels", (s) => ["cabinet", "professionnel"].includes(s.famille), (a, b) =>
    (b.recherches_google + b.recherches_ia) - (a.recherches_google + a.recherches_ia)],
  tous: ["Tous les sites", () => true, (a, b) => b.recherches_ia - a.recherches_ia || b.recherches_google - a.recherches_google],
};

function sitesPanel(d) {
  const box = el("div");
  const total = d.recherches.length;
  function draw() {
    const [, test, order] = SITE_FILTERS[visState.sitesFilter];
    const rows = d.sites.filter(test).sort(order);
    box.replaceChildren(
      el("div", { class: "segmented wrap vis-controls", role: "group", "aria-label": "Sites affichés" },
        Object.entries(SITE_FILTERS).map(([id, [label]]) => el("button", { type: "button", text: label,
          "aria-pressed": String(id === visState.sitesFilter), "aria-selected": String(id === visState.sitesFilter),
          onclick: () => { visState.sitesFilter = id; visState.shown = 30; draw(); } }))),
      table([
        ["Site", (s) => s.site], ["Famille", (s) => s.famille || NON_CLASSE],
        [`Recherches où il est classé (sur ${total})`, (s) => num(s.recherches_google), true],
        ["Meilleur rang", (s) => num(s.meilleur_rang), true],
        [`Recherches où l'IA le cite (sur ${total})`, (s) => num(s.recherches_ia), true],
      ], rows.slice(0, visState.shown), "Aucun site dans cette catégorie."),
      rows.length > visState.shown ? el("button", { type: "button", class: "secondary more", text: `Afficher plus (${num(rows.length - visState.shown)})`,
        onclick: () => { visState.shown += 100; draw(); } }) : "");
  }
  draw();
  visState.drawSites = draw;
  return box;
}

function recherchesTable(d) {
  const present = (n, of) => (of ? `${num(n)} sur ${num(of)}` : "–");
  return el("div", { class: "table-wrap" }, el("table", { class: "result-table" },
    el("thead", {}, el("tr", {}, [["Recherche"], ["Thème"], ["Aperçu IA affiché", 1], ["Mode IA répond", 1]].map(([t, n]) =>
      el("th", { scope: "col", class: n ? "num" : null, text: t })))),
    el("tbody", {}, d.recherches.map((r) => el("tr", {},
      el("td", {}, el("button", { type: "button", class: "row-button", text: r.texte, onclick: () => openRecherche(r) })),
      el("td", { text: r.theme || "–" }),
      el("td", { class: "num", text: present(r.google_ia, r.google_releves) }),
      el("td", { class: "num", text: present(r.mode_ia, r.mode_releves) }))))));
}

/* Classement des sites --------------------------------------------------------------------- */
function classifyPanel(d) {
  const todo = d.sites.filter((s) => !s.verifie_le)
    .sort((a, b) => Boolean(a.famille) - Boolean(b.famille) || (b.places + b.citations) - (a.places + a.citations));
  const count = el("p", { class: "explorer-count", "aria-live": "polite" });
  let left = todo.length;
  const refresh = () => { count.textContent = left ? `${plural(left, "site à vérifier", "sites à vérifier")}, les plus présents d'abord` : "Tous les sites sont vérifiés."; };
  refresh();
  // Choisir une famille l'enregistre aussitôt ; « Annuler » rend au site son état d'avant (proposé ou vide).
  const row = (s) => {
    const before = s.famille;
    const select = el("select", { "aria-label": `Famille de ${s.site}` }, el("option", { value: "", text: "Choisir…", disabled: true, selected: !before }),
      d.familles.map((f) => el("option", { value: f, text: f, selected: f === before })));
    const confirm = el("button", { type: "button", class: "secondary", text: "Confirmer", "aria-label": `Confirmer ${before} pour ${s.site}`, hidden: !before });
    const undo = el("button", { type: "button", class: "link-button", text: "Annuler", "aria-label": `Annuler le classement de ${s.site}`, hidden: true });
    const status = el("span", { class: "classify-status", role: "status" });
    const error = el("span", { class: "form-error", role: "alert", hidden: true });
    async function send(body, famille, verified) {
      const wasVerified = Boolean(s.verifie_le);
      select.disabled = confirm.disabled = undo.disabled = true;
      error.hidden = true;
      status.textContent = "Enregistrement…";
      try {
        await api("/api/visibilite", { method: "POST", body: { site: s.site, ...body } });
        s.famille = famille;
        s.verifie_le = verified ? new Date().toISOString().slice(0, 10) : null;
        left += Number(wasVerified) - Number(verified);
        refresh();
        drawFamilies(d);
        visState.drawSites();
      } catch (err) {
        error.textContent = `Non enregistré. ${err.message}`;
        error.hidden = false;
      }
      select.value = s.famille || "";
      status.textContent = s.verifie_le ? "Enregistré " : "";
      undo.hidden = !s.verifie_le;
      confirm.hidden = Boolean(s.verifie_le) || !s.famille;
      select.disabled = confirm.disabled = undo.disabled = false;
      if (document.activeElement === document.body) select.focus({ preventScroll: true });
    }
    const save = () => send({ op: "classer", famille: select.value }, select.value, true);
    select.addEventListener("change", save);
    confirm.addEventListener("click", save);
    undo.addEventListener("click", () => send({ op: "annuler", famille: before || "" }, before, false));
    return el("tr", {},
      el("td", {}, el("a", { href: `https://${s.site}`, target: "_blank", rel: "noopener noreferrer", text: s.site })),
      el("td", { class: "num", text: num(s.recherches_google) }), el("td", { class: "num", text: num(s.recherches_ia) }),
      el("td", {}, select), el("td", {}, confirm, status, undo, error));
  };
  const body = el("tbody", {}, todo.slice(0, 40).map(row));
  let shown = 40;
  const more = el("button", { type: "button", class: "secondary more", text: "Afficher plus", hidden: todo.length <= shown,
    onclick: () => { body.append(...todo.slice(shown, shown + 100).map(row)); shown += 100; more.hidden = todo.length <= shown; } });
  return el("div", { class: "classify" }, el("p", { class: "section-note", text: "Choisissez une famille : elle est enregistrée aussitôt. Si la famille proposée est juste, cliquez sur « Confirmer »." }), count, todo.length ? el("div", { class: "table-wrap" }, el("table", { class: "result-table" },
    el("thead", {}, el("tr", {}, [["Site"], ["Recherches Google", 1], ["Recherches citées", 1], ["Famille"], ["Enregistrement"]].map(([t, n]) =>
      el("th", { scope: "col", class: n ? "num" : null, text: t })))), body)) : "", more);
}

function drawFamilies(d) {
  $("vis-fam-google")?.replaceChildren(familyBars(d.sites, (s) => s.places, "places"));
  $("vis-fam-ia")?.replaceChildren(familyBars(d.sites, (s) => s.citations, "citations"));
  const missing = sum(d.sites.filter((s) => !s.famille), (s) => s.places);
  const notes = [];
  if (d.passages.length < 3) notes.push(`${plural(d.passages.length, "passage", "passages")} sur les trois conseillés : les réponses de l'IA varient, ces constats restent provisoires.`);
  if (missing) notes.push(`${pct(missing, sum(d.sites, (s) => s.places))} des places dans Google reviennent à des sites sans famille : classez-les en bas de page.`);
  const box = $("vis-warning");
  if (box) { box.textContent = notes.join(" "); box.hidden = !notes.length; }
}

function renderSynthese() {
  const d = visState.data;
  const g = sum(d.recherches, (r) => r.google_releves);
  const m = sum(d.recherches, (r) => r.mode_releves);
  const etude = d.etudes.find((e) => e.etude_id === d.etude) || {};
  const last = d.passages.at(-1);
  $("vis-content").replaceChildren(
    kpiList([
      ["Recherches suivies", num(d.recherches.length), [secteurDe(etude), etude.domaine, `lieu ${etude.location_code}`].filter(Boolean).join(", ")],
      ["Passages", num(d.passages.length), last ? `dernier le ${day(last.debut)}` : ""],
      ["Aperçu IA affiché", pct(sum(d.recherches, (r) => r.google_ia), g), `des ${num(g)} relevés Google`],
      ["Mode IA répond", pct(sum(d.recherches, (r) => r.mode_ia), m), `des ${num(m)} relevés`],
      ["Coût des relevés", usd(sum(d.passages, (p) => p.cout), 3), "tous passages confondus"],
    ]),
    el("p", { class: "vis-warning", id: "vis-warning", hidden: true }),
    el("div", { class: "panels" },
      panel("Dix premiers résultats Google, par famille de sites", el("div", { id: "vis-fam-google" })),
      panel("Sources citées par l'IA, par famille de sites", el("div", { id: "vis-fam-ia" })),
      panel("Recherches : cliquez pour lire les réponses", recherchesTable(d), true),
      panel("Sites : classement Google et citations de l'IA", sitesPanel(d), true),
      panel("Classer les sites", classifyPanel(d), true)));
  drawFamilies(d);
}

/* Détail d'une recherche --------------------------------------------------------------------- */
const ORIGINES = { google: "Aperçu IA", mode_ia: "Mode IA", apercu: "Aperçu IA" };
const TYPES_RESULTAT = { organic: "naturel", local_pack: "cabinets locaux", featured_snippet: "extrait", people_also_ask: "question associée" };

async function openRecherche(r) {
  const box = $("vis-content");
  const token = ++visState.request;
  const back = el("button", { type: "button", class: "secondary vis-back", text: "Retour à l'étude",
    onclick: () => { visState.request += 1; renderSynthese(); window.scrollTo({ top: 0 }); } });
  const head = el("div", { class: "vis-detail-head" }, el("h3", { text: `« ${r.texte} »`, tabindex: "-1" }), el("p", { text: r.theme || "Sans thème" }));
  box.replaceChildren(back, head, el("p", { class: "loading", text: "Lecture des réponses…" }));
  window.scrollTo({ top: 0 });
  head.firstChild.focus({ preventScroll: true });
  let d;
  try {
    d = await api(`/api/visibilite?${new URLSearchParams({ etude: visState.data.etude, requete: r.requete_id })}`);
  } catch (err) {
    if (token === visState.request && err.message !== "Session expirée") box.lastChild.replaceWith(el("p", { class: "banner", text: err.message }));
    return;
  }
  if (token !== visState.request) return;
  const content = el("div");
  const select = el("select", { "aria-label": "Relevé affiché" }, d.reponses.map((x, i) => el("option", { value: i,
    text: `${ORIGINES[x.type_releve]}, ${x.appareil}, ${day(x.releve_le)}${x.ia_presente ? "" : " (pas de réponse)"}` })));
  const draw = () => {
    const x = d.reponses[Number(select.value)];
    const same = (c) => c.appareil === x.appareil && c.origine === (x.type_releve === "google" ? "apercu" : "mode_ia");
    // Le Mode IA n'a pas de page de résultats : on montre celle de Google pour le même passage.
    const page = d.resultats.filter((y) => y.passage_id === x.passage_id && y.appareil === x.appareil);
    content.replaceChildren(el("div", { class: "panels" },
      panel(`Réponse de l'IA : ${ORIGINES[x.type_releve]}`, x.texte ? el("div", { class: "answer", tabindex: "0", role: "region", "aria-label": "Réponse de l'IA" }, answerNodes(x.texte))
        : el("p", { class: "empty", text: x.ia_presente ? "Réponse affichée, sans texte enregistré." : "Aucune réponse de l'IA pour ce relevé." })),
      panel("Sites cités, tous passages confondus", table([
        ["Site", (c) => c.site], ["Famille", (c) => c.famille],
        ["Fréquence", (c) => `cité dans ${num(c.cite_dans)} sur ${num(c.releves)}${c.phase ? ` (${c.phase === "apres" ? "après" : c.phase})` : ""}`],
        ["Meilleure position", (c) => num(c.meilleur_ordre), true],
      ], d.citations.filter(same), "Aucun site cité.")),
      panel("Page de résultats Google", table([
        ["Rang", (y) => num(y.rank_group), true], ["Type", (y) => TYPES_RESULTAT[y.type] || y.type],
        ["Site", (y) => y.site || "–"], ["Famille", (y) => (y.site ? y.famille || NON_CLASSE : "–")],
        ["Titre ou question", (y) => y.question || y.titre || "–"],
      ], page, "Aucun résultat enregistré."), true)));
  };
  select.addEventListener("change", draw);
  if (!d.reponses.length) { box.lastChild.replaceWith(el("p", { class: "empty", text: "Aucun relevé valable pour cette recherche." })); return; }
  box.lastChild.replaceWith(el("label", { class: "run-picker vis-controls" }, "Relevé ", select), content);
  draw();
}

/* Chargement ------------------------------------------------------------------------------- */
async function loadVisibilite(etude = "") {
  const token = ++visState.request;
  const select = $("vis-etude");
  $("vis-status").textContent = "Lecture de BigQuery…";
  select.disabled = true;
  try {
    const d = await api(`/api/visibilite${etude ? `?${new URLSearchParams({ etude })}` : ""}`);
    if (token !== visState.request) return;
    select.replaceChildren(...d.etudes.map((e) => el("option", { value: e.etude_id, selected: e.etude_id === d.etude,
      text: `${e.etude_id} · ${plural(e.nb_requetes, "recherche", "recherches")}` })));
    $("vis-status").textContent = `Lu à ${new Date(d.generated_at).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })} · `;
    visState.data = d;
    visState.loadedAt = Date.now();
    visState.shown = 30;
    if (d.etude) renderSynthese();
    else $("vis-content").replaceChildren(el("p", { class: "empty", text: "Aucune étude chargée. Lancez un passage dans l'onglet « Lancer et suivre », groupe « Vantedge : relevés de visibilité »." }));
  } catch (err) {
    if (err.message === "Session expirée" || token !== visState.request) return;
    $("vis-status").textContent = "";
    $("vis-content").replaceChildren(el("p", { class: "banner", text: err.message }));
  } finally {
    select.disabled = false;
  }
}

$("vis-etude").addEventListener("change", (e) => loadVisibilite(e.target.value));
$("vis-refresh").addEventListener("click", () => loadVisibilite($("vis-etude").value));
window.loadVisibiliteView = () => { if (!visState.loadedAt) loadVisibilite(); };
