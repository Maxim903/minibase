// Onglet « Notions » : saisie et consultation du référentiel referentiel.notions (source des collectes famille A).
// Utilise les fonctions de app.js (el, api, $, num, day, panel).
"use strict";

const notionsState = { rows: [], loadedAt: 0, loading: null, selected: new Set(), shown: 200,
  filter: { q: "", secteur: "", categorie: "", statut: "" }, sort: { key: "libelle_notion", dir: 1 } };

// Même règle que l'API et univers_mots_cles.py : la requête, sinon le libellé sans parenthèses.
const seedPreview = (libelle, requete) =>
  (requete.trim() || libelle.replace(/\([^)]*\)/g, " ")).replace(/\s+/g, " ").trim();

function seedHint(form, out) {
  const update = () => {
    const seed = seedPreview(form.elements.libelle.value, form.elements.requete.value);
    const words = seed ? seed.split(" ").length : 0;
    out.className = seed.length > 80 || words > 10 ? "hint form-error" : "hint";
    out.textContent = !seed ? ""
      : seed.length > 80 || words > 10
        ? `Envoyé à DataForSEO : « ${seed} » — trop long (${words} mots, ${seed.length} caractères ; 10 mots et 80 caractères au plus). Renseignez une requête plus courte.`
        : `Envoyé à DataForSEO : « ${seed} »`;
  };
  form.elements.libelle.addEventListener("input", update);
  form.elements.requete.addEventListener("input", update);
  return update;
}

function formValues(form) {
  const f = form.elements;
  return { libelle: f.libelle.value, requete: f.requete.value, secteur: f.secteur.value, categorie: f.categorie.value,
    description: f.description.value, actif: f.actif.checked };
}

function say(node, ok, text) {
  node.className = ok ? "form-ok" : "form-error";
  node.textContent = text;
  node.hidden = false;
}

async function post(body, button) {
  if (button) button.disabled = true;
  try {
    return await api("/api/notions", { method: "POST", body });
  } finally {
    if (button) button.disabled = false;
  }
}

/* Chargement ----------------------------------------------------------------------------- */
async function loadNotions(force = false) {
  if (!force && notionsState.loadedAt && Date.now() - notionsState.loadedAt < 60000) return;
  if (notionsState.loading) return notionsState.loading;
  $("notions-status").textContent = "Lecture de la table…";
  notionsState.loading = (async () => {
    try {
      const d = await api("/api/notions");
      notionsState.rows = d.notions;
      notionsState.loadedAt = Date.now();
      $("notions-table").textContent = d.table;
      const ids = new Set(d.notions.map((n) => n.id_notion));
      for (const id of [...notionsState.selected]) if (!ids.has(id)) notionsState.selected.delete(id);
      const flash = notionsState.flash ? `${notionsState.flash} · ` : "";
      notionsState.flash = "";
      $("notions-status").textContent = `${flash}Lu à ${new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}`;
      renderNotions();
    } catch (err) {
      $("notions-status").textContent = "";
      $("notions-list").replaceChildren(el("p", { class: "banner", role: "alert", text: err.message }));
    } finally {
      notionsState.loading = null;
    }
  })();
  return notionsState.loading;
}
window.loadNotionsView = () => loadNotions();
$("notions-refresh").addEventListener("click", () => loadNotions(true));

/* Chiffres et catégories --------------------------------------------------------------------- */
function renderKpis(rows) {
  const actives = rows.filter((n) => n.actif).length;
  const cats = new Set(rows.map((n) => n.categorie).filter(Boolean));
  const never = rows.filter((n) => n.actif && !n.last_run).length;
  const kpis = [["Notions", num(rows.length)], ["Actives (collectées)", num(actives)],
    ["Désactivées", num(rows.length - actives)], ["Catégories", num(cats.size)],
    ["Actives jamais collectées", num(never)]];
  $("notions-kpis").replaceChildren(...kpis.map(([label, value]) =>
    el("div", { class: "kpi" }, el("dt", { text: label }), el("dd", { text: value }))));
  $("notion-categories").replaceChildren(...[...cats].sort((a, b) => a.localeCompare(b, "fr"))
    .map((c) => el("option", { value: c })));
  return [...cats].sort((a, b) => a.localeCompare(b, "fr"));
}

/* Tableau ------------------------------------------------------------------------------ */
const COLUMNS = [
  ["libelle_notion", "Notion", false],
  ["seed", "Texte envoyé à DataForSEO", false],
  ["secteur", "Secteur", false],
  ["categorie", "Catégorie", false],
  ["actif", "Statut", false],
  ["last_collected_at", "Dernière collecte", false],
  ["keywords_strong", "Mots-clés retenus", true],
  ["search_volume_strong", "Volume mensuel", true],
  ["updated_at", "Modifiée le", false],
];

const norm = (s) => String(s ?? "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

function filtered() {
  const { q, secteur, categorie, statut } = notionsState.filter;
  const words = norm(q).split(/\s+/).filter(Boolean);
  const { key, dir } = notionsState.sort;
  return notionsState.rows.filter((n) => {
    if (secteur && n.secteur.toLowerCase() !== secteur) return false;
    if (categorie === "__none" ? n.categorie : categorie && n.categorie !== categorie) return false;
    if (statut === "actif" && !n.actif) return false;
    if (statut === "inactif" && n.actif) return false;
    if (statut === "jamais" && n.last_run) return false;
    const hay = norm(`${n.libelle_notion} ${n.requete || ""} ${n.secteur} ${n.categorie || ""} ${n.description || ""} ${n.id_notion}`);
    return words.every((w) => hay.includes(w));
  }).sort((a, b) => {
    const x = a[key], y = b[key];
    if (x === y) return 0;
    if (x === null || x === undefined) return 1;
    if (y === null || y === undefined) return -1;
    return (typeof x === "string" ? x.localeCompare(y, "fr", { sensitivity: "base" }) : x < y ? -1 : 1) * dir;
  });
}

function renderNotions() {
  const rows = notionsState.rows;
  const cats = renderKpis(rows);
  const box = $("notions-list");
  if (!rows.length) {
    box.replaceChildren(el("p", { class: "empty",
      text: "La table est vide. Ajoutez vos premières notions avec les formulaires ci-dessus : la collecte famille A ne partira que de cette liste." }));
    return;
  }
  const f = notionsState.filter;
  const search = el("input", { type: "search", value: f.q, placeholder: "Rechercher une notion, une requête, une catégorie…",
    "aria-label": "Rechercher une notion" });
  search.addEventListener("input", () => { f.q = search.value; notionsState.shown = 200; renderBody(); });
  const catSel = el("select", { "aria-label": "Catégorie" },
    el("option", { value: "", text: "Toutes les catégories" }),
    el("option", { value: "__none", text: "Sans catégorie" }),
    cats.map((c) => el("option", { value: c, text: c })));
  catSel.value = f.categorie;
  catSel.addEventListener("change", () => { f.categorie = catSel.value; notionsState.shown = 200; renderBody(); });
  const secteurs = new Map(rows.map((n) => [n.secteur.toLowerCase(), n.secteur]));
  proposerSecteurs([...secteurs.values()]);
  if (!secteurs.has(f.secteur)) f.secteur = "";
  const secSel = el("select", { "aria-label": "Secteur" }, el("option", { value: "", text: "Tous les secteurs" }),
    [...secteurs].map(([k, nom]) => el("option", { value: k, text: nom })));
  secSel.value = f.secteur;
  secSel.addEventListener("change", () => { f.secteur = secSel.value; notionsState.shown = 200; renderBody(); });
  const statSel = el("select", { "aria-label": "Statut" },
    el("option", { value: "", text: "Tous les statuts" }),
    el("option", { value: "actif", text: "Actives" }),
    el("option", { value: "inactif", text: "Désactivées" }),
    el("option", { value: "jamais", text: "Jamais collectées" }));
  statSel.value = f.statut;
  statSel.addEventListener("change", () => { f.statut = statSel.value; notionsState.shown = 200; renderBody(); });

  const bulkBar = el("div", { class: "notion-bulkbar" });
  const count = el("p", { class: "explorer-count", "aria-live": "polite" });
  const body = el("div");
  box.replaceChildren(el("div", { class: "explorer explorer-filters" }, search, secSel, catSel, statSel), bulkBar, count, body);

  function renderBulkBar() {
    const n = notionsState.selected.size;
    bulkBar.replaceChildren(...(n ? [
      el("span", { text: `${num(n)} sélectionnée(s)` }),
      el("button", { type: "button", class: "secondary", onclick: (e) => bulkSet(true, e.target) }, "Activer"),
      el("button", { type: "button", class: "secondary", onclick: (e) => bulkSet(false, e.target) }, "Désactiver"),
      el("button", { type: "button", class: "secondary danger", onclick: (e) => removeNotions([...notionsState.selected], e.target) }, "Supprimer"),
      el("button", { type: "button", class: "link-button", onclick: () => { notionsState.selected.clear(); renderBody(); } }, "Tout désélectionner"),
    ] : []));
    bulkBar.hidden = !n;
  }

  function renderBody() {
    const list = filtered();
    const visible = list.slice(0, notionsState.shown);
    count.textContent = `${num(list.length)} notion(s) sur ${num(rows.length)}`
      + (list.length > visible.length ? ` · ${num(visible.length)} affichées` : "");
    const allBox = el("input", { type: "checkbox", "aria-label": "Sélectionner toutes les notions affichées" });
    allBox.checked = visible.length > 0 && visible.every((n) => notionsState.selected.has(n.id_notion));
    allBox.addEventListener("change", () => {
      for (const n of visible) allBox.checked ? notionsState.selected.add(n.id_notion) : notionsState.selected.delete(n.id_notion);
      renderBody();
    });
    const head = el("tr", {}, el("th", { scope: "col", class: "sel" }, allBox), COLUMNS.map(([key, label, isNum]) => {
      const sorted = notionsState.sort.key === key;
      const th = el("th", { scope: "col", class: isNum ? "num" : null,
        "aria-sort": sorted ? (notionsState.sort.dir > 0 ? "ascending" : "descending") : null },
      el("button", { type: "button", class: "sort", onclick: () => {
        notionsState.sort = { key, dir: sorted ? -notionsState.sort.dir : isNum || key.endsWith("_at") ? -1 : 1 };
        renderBody();
      } }, label));
      return th;
    }), el("th", { scope: "col" }, el("span", { class: "visually-hidden", text: "Actions" })));
    const trs = visible.map((n) => {
      const box = el("input", { type: "checkbox", "aria-label": `Sélectionner ${n.libelle_notion}` });
      box.checked = notionsState.selected.has(n.id_notion);
      box.addEventListener("change", () => {
        box.checked ? notionsState.selected.add(n.id_notion) : notionsState.selected.delete(n.id_notion);
        allBox.checked = visible.every((v) => notionsState.selected.has(v.id_notion));
        renderBulkBar();
      });
      const toggle = el("button", { type: "button", class: `status-toggle${n.actif ? " on" : ""}`, "aria-pressed": String(n.actif),
        title: n.actif ? "Cliquer pour désactiver" : "Cliquer pour activer",
        onclick: async () => {
          toggle.disabled = true;
          try {
            await post({ op: "set_actif", ids: [n.id_notion], actif: !n.actif });
            n.actif = !n.actif;
            renderNotions();
          } catch (err) { alert(err.message); toggle.disabled = false; }
        } }, n.actif ? "Active" : "Désactivée");
      return el("tr", { class: n.actif ? null : "off" },
        el("td", { class: "sel" }, box),
        el("td", {}, el("strong", { text: n.libelle_notion }),
          n.description ? el("small", { class: "desc", text: n.description }) : null,
          el("small", { class: "id", text: n.id_notion })),
        el("td", {}, n.seed, n.requete ? null : el("small", { text: "(libellé)" })),
        el("td", { text: n.secteur }),
        el("td", { text: n.categorie || "–" }),
        el("td", {}, toggle),
        el("td", {}, n.last_run ? [day(n.last_collected_at), el("small", { text: n.last_run })] : el("span", { class: "muted", text: "jamais" })),
        el("td", { class: "num", text: num(n.keywords_strong) }),
        el("td", { class: "num", text: num(n.search_volume_strong) }),
        el("td", { text: day(n.updated_at) }),
        el("td", { class: "row-actions" },
          el("button", { type: "button", class: "link-button", onclick: () => openEdit(n) }, "Modifier"),
          el("button", { type: "button", class: "link-button danger", onclick: (e) => removeNotions([n.id_notion], e.target) }, "Supprimer")));
    });
    const more = list.length > visible.length
      ? el("button", { type: "button", class: "secondary", onclick: () => { notionsState.shown += 300; renderBody(); } },
        `Afficher plus (${num(list.length - visible.length)} restantes)`)
      : null;
    body.replaceChildren(list.length
      ? el("div", { class: "table-wrap" }, el("table", { class: "result-table notions-table" }, el("thead", {}, head), el("tbody", {}, trs)))
      : el("p", { class: "empty", text: "Aucune notion ne correspond à ces filtres." }), ...(more ? [more] : []));
    renderBulkBar();
  }
  renderBody();
}

/* Actions ----------------------------------------------------------------------------------- */
async function bulkSet(actif, button) {
  const ids = [...notionsState.selected];
  try {
    const r = await post({ op: "set_actif", ids, actif }, button);
    notionsState.flash = r.message;
    await loadNotions(true);
  } catch (err) { alert(err.message); }
}

async function removeNotions(ids, button) {
  const names = ids.map((id) => notionsState.rows.find((n) => n.id_notion === id)?.libelle_notion || id);
  const text = ids.length === 1 ? `Supprimer la notion « ${names[0]} » du référentiel ?`
    : `Supprimer ${ids.length} notions du référentiel ?\n\n${names.slice(0, 10).join("\n")}${ids.length > 10 ? "\n…" : ""}`;
  if (!confirm(`${text}\n\nLes collectes déjà faites restent dans BigQuery. Pour simplement ne plus la collecter, préférez « Désactiver ».`)) return;
  try {
    const r = await post({ op: "delete", ids }, button);
    for (const id of ids) notionsState.selected.delete(id);
    notionsState.flash = r.message;
    await loadNotions(true);
  } catch (err) { alert(err.message); }
}

/* Formulaire d'ajout ------------------------------------------------------------------------- */
{
  const form = $("notion-add");
  const status = form.querySelector('[role="status"]');
  const refreshSeed = seedHint(form, $("na-seed"));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    status.hidden = true;
    const notion = formValues(form);
    if (!notion.libelle.trim()) return say(status, false, "Le libellé est obligatoire.");
    try {
      const r = await post({ op: "create", notion }, form.querySelector('button[type="submit"]'));
      say(status, true, r.message);
      const keep = form.elements.categorie.value, secteur = form.elements.secteur.value;
      form.reset();
      form.elements.secteur.value = secteur;
      form.elements.categorie.value = keep; // on saisit souvent plusieurs notions de la même catégorie
      refreshSeed();
      form.elements.libelle.focus();
      await loadNotions(true);
    } catch (err) { say(status, false, err.message); }
  });
}

/* Ajout en lot ------------------------------------------------------------------------------- */
{
  const form = $("notion-bulk");
  const status = form.querySelector('[role="status"]');
  const lines = () => form.elements.lignes.value.split(/\r?\n/).filter((l) => l.trim()).length;
  form.elements.lignes.addEventListener("input", () => {
    const n = lines();
    $("nb-count").className = n > 300 ? "hint form-error" : "hint";
    $("nb-count").textContent = n ? `${num(n)} ligne(s)${n > 300 ? " : 300 au plus par envoi" : ""}. Les notions déjà présentes sont ignorées.`
      : "300 lignes au plus par envoi. Les notions déjà présentes sont ignorées.";
  });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    status.hidden = true;
    if (!lines()) return say(status, false, "Saisissez au moins une notion.");
    try {
      const r = await post({ op: "bulk", lignes: form.elements.lignes.value, secteur: form.elements.secteur.value, categorie: form.elements.categorie.value,
        actif: form.elements.actif.checked }, form.querySelector('button[type="submit"]'));
      say(status, true, r.message);
      form.elements.lignes.value = "";
      form.elements.lignes.dispatchEvent(new Event("input"));
      await loadNotions(true);
    } catch (err) { say(status, false, err.message); }
  });
}

/* Modification -------------------------------------------------------------------------------- */
const editDialog = $("notion-edit");
const editForm = $("notion-edit-form");
const editStatus = editForm.querySelector('[role="status"]');
const refreshEditSeed = seedHint(editForm, $("ne-seed"));
let editing = null;

function openEdit(n) {
  editing = n.id_notion;
  const f = editForm.elements;
  $("ne-id").textContent = n.id_notion;
  f.libelle.value = n.libelle_notion;
  f.requete.value = n.requete || "";
  f.secteur.value = n.secteur;
  f.categorie.value = n.categorie || "";
  f.description.value = n.description || "";
  f.actif.checked = n.actif;
  editStatus.hidden = true;
  refreshEditSeed();
  editDialog.showModal();
}
$("ne-cancel").addEventListener("click", () => editDialog.close());
editForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  editStatus.hidden = true;
  try {
    const r = await post({ op: "update", id: editing, notion: formValues(editForm) }, editForm.querySelector('button[type="submit"]'));
    notionsState.flash = r.message;
    editDialog.close();
    await loadNotions(true);
  } catch (err) { say(editStatus, false, err.message); }
});
