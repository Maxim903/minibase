// Console Vantedge : formulaires générés depuis actions.json, registre GitHub Actions en direct.
"use strict";

const $ = (id) => document.getElementById(id);
const state = { actions: {}, runs: [], open: new Set(), details: new Map(), timer: null, lastRefresh: null };

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v === null || v === undefined) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false)
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return node;
}

async function api(path, { method = "GET", body } = {}) {
  const res = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== "/api/login") {
    showLogin("Votre session a expiré. Reconnectez-vous.");
    throw new Error("Session expirée");
  }
  if (!res.ok) throw new Error(data.error || `Erreur ${res.status}`);
  return data;
}

/* Connexion ------------------------------------------------------------------ */
function showLogin(message) {
  stopPolling();
  $("loading").hidden = true;
  $("workspace").hidden = true;
  $("dashboard").hidden = true;
  $("data").hidden = true;
  $("visibilite").hidden = true;
  $("rapports").hidden = true;
  $("notions").hidden = true;
  $("lieux").hidden = true;
  $("guide").hidden = true;
  $("tabs").hidden = true;
  $("logout").hidden = true;
  $("login").hidden = false;
  const err = $("login-error");
  err.hidden = !message;
  err.textContent = message || "";
  $("password").focus();
}

$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const button = e.submitter || e.target.querySelector("button");
  button.disabled = true;
  try {
    await api("/api/login", { method: "POST", body: { password: $("password").value } });
    $("password").value = "";
    await boot();
  } catch (err) {
    const box = $("login-error");
    box.hidden = false;
    box.textContent = err.message;
  } finally {
    button.disabled = false;
  }
});

$("logout").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST", body: {} }).catch(() => {});
  showLogin();
});

/* Secteurs : propositions, un autre nom reste possible. Mêmes noms que rapports/secteurs.json (vérifié par les tests). */
const SECTEURS = ["Droit", "Santé", "Immobilier", "Banque et assurance", "Tourisme", "Commerce", "Formation"];
function proposerSecteurs(utilises = []) {
  const vus = new Map([...SECTEURS, ...utilises].filter(Boolean).map((s) => [s.toLowerCase(), s]));
  $("secteurs").replaceChildren(...[...vus.values()].map((s) => el("option", { value: s })));
}
/** Vide = Droit : c'est le cas de tout ce qui a été collecté avant l'ajout du secteur. */
const secteurDe = (x) => x?.secteur || "Droit";

/* Actions ----------------------------------------------------------------------- */
function field(p) {
  const id = `f-${p.__action}-${p.name}`;
  if (p.type === "bool") {
    return el("label", { class: "check", for: id },
      el("input", { id, name: p.name, type: "checkbox", checked: p.default === true }), p.label);
  }
  const attrs = { id, name: p.name, required: p.required };
  if (p.type === "int" || p.type === "float") {
    Object.assign(attrs, { type: "number", inputmode: p.type === "int" ? "numeric" : "decimal",
      step: p.type === "int" ? "1" : "any", min: p.min, max: p.max });
  } else {
    Object.assign(attrs, { type: "text", maxlength: p.max_length || 200, placeholder: p.placeholder,
      autocomplete: "off", spellcheck: "false" });
  }
  if (p.widget === "secteur") attrs.list = "secteurs";
  if (p.default !== undefined && p.default !== null) attrs.value = p.default;
  return el("div", {}, el("label", { for: id, text: p.label }), el("input", attrs));
}

function collect(form, spec) {
  const params = {};
  for (const p of spec.params) {
    const input = form.elements[p.name];
    if (p.type === "bool") params[p.name] = input.checked;
    else if (input.value.trim() !== "") params[p.name] = p.type === "string" ? input.value.trim() : Number(input.value);
  }
  return params;
}

// Garde-fou : une collecte famille A sans filtre, sans maximum et sans reprise porte sur toute la taxonomie.
function scopeWarning(key, params) {
  if (key !== "famille_a_collecte" || params.run_id || params.match || params.max_notions) return null;
  return {
    text: "Aucun filtre ni nombre maximum de notions : la collecte portera sur TOUTES les notions actives du référentiel "
      + "(onglet « Notions »), à environ 0,07 $ par notion pour 100 résultats Labs. Elle s'arrêtera au plafond de dépense, "
      + "avec une collecte incomplète à reprendre.",
    ack: "Je veux vraiment collecter toutes les notions",
  };
}

const valeurAffichee = (form, p, v) => (p.type === "bool" ? (v ? "oui" : "non")
  : ["pays", "ville", "lieu"].includes(p.widget) ? window.nomLieu?.(form, v) || String(v) : String(v));

function confirmLaunch(form, spec, params, warning = null) {
  const dialog = $("confirm");
  const box = $("confirm-warning");
  const ack = $("confirm-warning-ack");
  box.hidden = !warning;
  ack.checked = false;
  $("confirm-ok").disabled = Boolean(warning);
  if (warning) {
    $("confirm-warning-text").textContent = warning.text;
    $("confirm-warning-ack-label").textContent = warning.ack;
    ack.onchange = () => { $("confirm-ok").disabled = !ack.checked; };
  }
  $("confirm-title").textContent = spec.label;
  $("confirm-cost").textContent = `Coût : ${spec.cost}`;
  const list = $("confirm-params");
  list.replaceChildren(...spec.params.filter((p) => p.name in params).flatMap((p) => [
    el("dt", { text: p.label }),
    el("dd", { text: valeurAffichee(form, p, params[p.name]) }),
  ]));
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"), { once: true });
  });
}

function renderActions() {
  const groups = new Map();
  for (const [key, spec] of Object.entries(state.actions)) {
    if (!groups.has(spec.group)) groups.set(spec.group, []);
    groups.get(spec.group).push([key, spec]);
  }
  // Les rapports se lancent depuis leur onglet, à côté des fichiers à télécharger.
  for (const [root, keep] of [["action-groups", (g) => g !== "Rapports"], ["rap-forms", (g) => g === "Rapports"]])
    $(root).replaceChildren(...[...groups].filter(([name]) => keep(name)).map(([name, items]) => el("div", { class: "group" },
    name === "Rapports" ? null : el("h3", { text: name }),
    ...items.map(([key, spec]) => {
      const message = el("p", { role: "status", hidden: true });
      const submit = el("button", { type: "submit", class: "primary", text: "Lancer" });
      const form = el("form", { "data-action": key, novalidate: false },
        ...spec.params.map((p) => field({ ...p, __action: key })), message, submit);
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const params = collect(form, spec);
        const paid = !/^gratuit/.test(spec.cost);
        if (paid && !(await confirmLaunch(form, spec, params, scopeWarning(key, params)))) return;
        submit.disabled = true;
        message.hidden = true;
        try {
          const res = await api("/api/dispatch", { method: "POST", body: { action: key, params } });
          message.className = "form-ok";
          const sent = spec.params.filter((p) => p.name in params)
            .map((p) => `${p.label.replace(/ \(.*\)$/, "")} : ${valeurAffichee(form, p, params[p.name])}`);
          message.textContent = `Lancée : ${res.label || spec.label}. Elle apparaît dans le registre d'ici quelques secondes.`
            + (sent.length ? ` Paramètres envoyés : ${sent.join(" · ")}.` : "");
          setTimeout(refreshRuns, 3000);
          setTimeout(refreshRuns, 8000);
        } catch (err) {
          message.className = "form-error";
          message.textContent = err.message;
        } finally {
          message.hidden = false;
          submit.disabled = false;
        }
      });
      let branche = false;
      return el("details", { class: "action", ontoggle: (e) => { if (e.target.open && !branche) { branche = true; window.brancherLieux?.(form, spec); window.brancherNotions?.(form, spec); } } },
        el("summary", {},
          el("span", { class: "action-name", text: spec.label }),
          el("span", { class: "action-cost", text: spec.cost }),
          el("span", { class: "action-desc", text: spec.description })),
        form);
    }))));
}

/* Registre ---------------------------------------------------------------------- */
const STAMPS = {
  queued: ["queued", "En attente"], running: ["running", "En cours"], success: ["success", "Terminé"],
  failure: ["failure", "Échec"], cancelled: ["cancelled", "Annulé"],
};

function stampOf(run) {
  if (run.status !== "completed") return STAMPS[run.status === "in_progress" ? "running" : "queued"];
  if (run.conclusion === "success") return STAMPS.success;
  if (run.conclusion === "cancelled" || run.conclusion === "skipped") return STAMPS.cancelled;
  return STAMPS.failure;
}

const dateFmt = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium", timeStyle: "short" });

function when(run) {
  const start = new Date(run.started_at || run.created_at);
  const end = run.status === "completed" ? new Date(run.updated_at) : new Date();
  const mins = Math.max(0, Math.round((end - start) / 60000));
  const duration = mins < 1 ? "moins d'une minute" : mins < 60 ? `${mins} min` : `${Math.floor(mins / 60)} h ${mins % 60} min`;
  return `${dateFmt.format(start)}, ${run.status === "completed" ? duration : `depuis ${duration}`}`;
}

function describeTitle(title) {
  const [key, ...rest] = (title || "").split(" · ");
  const spec = state.actions[key];
  if (!spec) return { name: title, label: "" };
  return { name: spec.label, label: [spec.group, rest.join(" · ")].filter(Boolean).join(", ") };
}

/* Résumé chiffré produit par run_action.py ------------------------------------------ */
const SAFE_LINK = /^https:\/\/(console\.cloud\.google\.com|github\.com)\//;
function extLink(href, text) {
  return SAFE_LINK.test(href || "") ? el("a", { href, target: "_blank", rel: "noopener", text }) : el("span", { text });
}

function copyButton(text, label = "Copier") {
  const b = el("button", { type: "button", class: "copy", text: label });
  b.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(text);
      b.textContent = "Copié ✓";
    } catch {
      b.textContent = "Copie impossible";
    }
    setTimeout(() => { b.textContent = label; }, 1800);
  });
  return b;
}

function renderResult(r) {
  const parts = [];
  if (r.error) {
    parts.push(el("div", { class: "result-error" }, el("strong", { text: "Arrêt : " }), r.error,
      r.log_tail?.length ? el("pre", { class: "log-tail", text: r.log_tail.join("\n") }) : null));
  }
  if (r.figures?.length) {
    parts.push(el("dl", { class: "figures" }, r.figures.map((f) =>
      el("div", { class: "figure" }, el("dt", { text: f.label }), el("dd", { text: f.value })))));
  }
  for (const n of r.notes || []) parts.push(el("p", { class: "result-note", text: n }));
  for (const t of r.tables || []) {
    parts.push(el("div", { class: "table-wrap" }, el("table", { class: "result-table" },
      el("caption", { text: t.title }),
      el("thead", {}, el("tr", {}, t.columns.map((c, i) => el("th", { scope: "col", class: i && /^[\d\s\u202f,.]+( \$)?$/.test(t.rows[0]?.[i] || "") ? "num" : null, text: c })))),
      el("tbody", {}, t.rows.map((row) => el("tr", {}, row.map((c, i) =>
        el("td", { class: i && /^[\d\s\u202f,.]+( \$)?$/.test(c) ? "num" : null, text: c }))))))));
  }
  const where = [];
  for (const g of r.gcs || []) {
    where.push(el("div", { class: "where-item" },
      el("h5", { text: "Bucket Cloud Storage" }),
      el("p", {}, el("code", { text: g.uri }), " ", copyButton(g.uri)),
      el("p", {}, extLink(g.url, "Ouvrir le dossier dans la console Google Cloud"))));
  }
  const bq = r.bigquery;
  if (bq) {
    where.push(el("div", { class: "where-item" },
      el("h5", { text: "BigQuery" }),
      el("p", {}, "Dataset ", el("code", { text: bq.dataset }), " · ", extLink(bq.url, "ouvrir")),
      bq.tables?.length ? el("ul", { class: "bq-tables" }, bq.tables.map((t) =>
        el("li", {}, extLink(t.url, t.table), el("span", { text: `${t.rows.toLocaleString("fr-FR")} lignes` }))))
        : el("p", { class: "muted", text: "Aucune table chargée par cette exécution." }),
      ...(bq.queries || []).map((q) => el("details", { class: "query" },
        el("summary", { text: `Requête : ${q.title}` }),
        el("pre", { text: q.sql }),
        el("p", {}, copyButton(q.sql, "Copier la requête"), " puis collez-la dans l'éditeur BigQuery.")))));
  }
  if (where.length) parts.push(el("section", { class: "where" }, el("h4", { text: "Où vérifier" }), ...where));
  return el("div", { class: "result" }, ...parts);
}

async function loadDetail(run, box) {
  try {
    const cached = state.details.get(run.id);
    const detail = cached || await api(`/api/run?id=${encodeURIComponent(run.id)}`);
    if (!cached && run.status === "completed") state.details.set(run.id, detail);
    const steps = detail.steps.map((s) => {
      const [cls, mark] = s.status !== "completed" ? (s.status === "in_progress" ? ["run", "●"] : ["wait", "○"])
        : s.conclusion === "success" ? ["done", "✓"] : s.conclusion === "skipped" ? ["wait", "–"] : ["fail", "✕"];
      const t = s.completed_at || s.started_at;
      return el("li", {}, el("span", { class: `dot ${cls}`, text: mark, "aria-hidden": "true" }),
        el("span", { text: s.name }), t ? el("time", { datetime: t, text: dateFmt.format(new Date(t)) }) : el("span"));
    });
    const stepList = steps.length ? el("ol", { class: "steps" }, steps) : el("p", { text: "Étapes pas encore disponibles." });
    const link = el("a", { href: run.url, target: "_blank", rel: "noopener", text: "Ouvrir le journal complet sur GitHub" });
    if (detail.result) {
      box.replaceChildren(renderResult(detail.result),
        el("details", { class: "steps-box" }, el("summary", { text: "Étapes GitHub Actions" }), stepList), link);
    } else {
      const pending = run.status !== "completed"
        ? el("p", { class: "muted", text: "Le résumé chiffré s'affichera ici à la fin de l'exécution." }) : null;
      box.replaceChildren(stepList, pending || "", link);
    }
  } catch (err) {
    box.replaceChildren(el("p", { class: "form-error", text: err.message }));
  }
}

/* Barre d'avancement d'une exécution en cours (état déposé par run_action.py dans le bucket) */
function progressBlock(run) {
  if (run.status !== "in_progress") return null;
  const p = run.progress;
  const known = p && Number.isFinite(p.total) && p.total > 0 && Number.isFinite(p.done);
  const ratio = known ? Math.min(1, p.done / p.total) : null;
  const fill = el("span", { class: "progress-fill" });
  if (ratio !== null) fill.style.width = `${Math.max(1, ratio * 100)}%`; // CSSOM, permis par la CSP
  const bar = el("span", { class: `progress-track${ratio === null ? " indeterminate" : ""}`, role: "progressbar",
    "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": ratio === null ? null : String(Math.round(ratio * 100)),
    "aria-label": "Avancement" }, fill);
  const head = [];
  if (p?.command) head.push(p.commands > 1 ? `${p.command} (${p.command_index}/${p.commands})` : p.command);
  if (p?.part) head.push(`étape ${p.part}/${p.parts}`);
  const line = [];
  line.push(p?.phase || (p ? "Démarrage…" : "Démarrage de l'exécution…"));
  if (known) line.push(`${num(p.done)} / ${num(p.total)} (${Math.floor(ratio * 100)} %)`);
  if (Number.isFinite(p?.cost)) line.push(`dépensé : ${usd(p.cost)}`);
  let stale = null;
  if (p?.updated_at) {
    const mins = Math.floor((Date.now() - new Date(p.updated_at)) / 60000);
    if (mins >= 2) stale = el("small", { class: "progress-stale", text: ` · dernière nouvelle il y a ${mins} min` });
  }
  return el("div", { class: "progress", "aria-live": "polite" },
    head.length ? el("span", { class: "progress-head", text: head.join(" · ") }) : null,
    bar,
    el("span", { class: "progress-text" }, line.join(" · "), stale));
}

function renderRuns() {
  const list = $("ledger-list");
  $("ledger-empty").hidden = state.runs.length > 0;
  list.replaceChildren(...state.runs.map((run) => {
    const [cls, text] = stampOf(run);
    const { name, label } = describeTitle(run.title);
    const detail = el("div", { class: "entry-detail", id: `d-${run.id}`, hidden: !state.open.has(run.id) });
    const row = el("button", { type: "button", class: "entry-row", "aria-expanded": String(state.open.has(run.id)),
      "aria-controls": `d-${run.id}` },
      el("span", { class: `stamp ${cls}`, text }),
      el("span", {}, el("span", { class: "entry-title", text: name }), label ? el("br") : null,
        label ? el("span", { class: "entry-label", text: label }) : null),
      el("span", { class: "entry-when", text: when(run) }));
    row.addEventListener("click", () => {
      const open = !state.open.has(run.id);
      open ? state.open.add(run.id) : state.open.delete(run.id);
      row.setAttribute("aria-expanded", String(open));
      detail.hidden = !open;
      if (open) loadDetail(run, detail);
    });
    if (state.open.has(run.id)) loadDetail(run, detail);
    return el("li", { class: "entry" }, row, progressBlock(run), detail);
  }));
}

async function refreshRuns() {
  try {
    const { runs } = await api("/api/runs");
    state.runs = runs;
    $("ledger-error").hidden = true;
    renderRuns();
    window.onRunsRefreshed?.(runs);
    state.lastRefresh = new Date();
  } catch (err) {
    if (err.message === "Session expirée") return;
    const box = $("ledger-error");
    box.hidden = false;
    box.textContent = `Registre indisponible : ${err.message}`;
  }
  const active = state.runs.some((r) => r.status !== "completed");
  $("ledger-refresh").textContent = state.lastRefresh
    ? `Mis à jour à ${state.lastRefresh.toLocaleTimeString("fr-FR")}${active ? ", actualisation toutes les 5 s" : ""}`
    : "";
  schedule(active ? 5000 : 20000);
}

function schedule(ms) {
  stopPolling();
  state.timer = setTimeout(() => { if (!document.hidden) refreshRuns(); else schedule(ms); }, ms);
}
function stopPolling() { clearTimeout(state.timer); state.timer = null; }
document.addEventListener("visibilitychange", () => { if (!document.hidden && !$("workspace").hidden) refreshRuns(); });

/* Tableau de bord ------------------------------------------------------------------- */
const nf = new Intl.NumberFormat("fr-FR");
const num = (n) => (n === null || n === undefined ? "–" : nf.format(n));
const usd = (n, d = 2) => `${new Intl.NumberFormat("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d }).format(n || 0)} $`;
const day = (iso) => (iso ? new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium" }).format(new Date(iso)) : "–");

function panel(title, body, wide = false) {
  return el("section", { class: `panel${wide ? " wide" : ""}` }, el("h3", { text: title }), body);
}

function table(columns, rows, empty) {
  if (!rows.length) return el("p", { class: "empty", text: empty });
  return el("div", { class: "table-wrap" }, el("table", { class: "result-table" },
    el("thead", {}, el("tr", {}, columns.map(([label, , isNum]) => el("th", { scope: "col", class: isNum ? "num" : null, text: label })))),
    el("tbody", {}, rows.map((r) => el("tr", {}, columns.map(([, get, isNum]) =>
      el("td", { class: isNum ? "num" : null, text: get(r) })))))));
}

function bar(kind, ratio) {
  const node = el("span", { class: `bar ${kind}` });
  node.style.width = `${Math.max(0, Math.min(1, ratio)) * 100}%`; // CSSOM : permis par la CSP, contrairement à style=""
  return node;
}

function spendBars(rows) {
  if (!rows.length) return el("p", { class: "empty", text: "Aucune dépense enregistrée dans BigQuery." });
  const max = Math.max(...rows.map((r) => r.kw + r.a), 0.0001);
  const monthName = (s) => {
    const [yy, mm] = s.split("-").map(Number);
    return new Intl.DateTimeFormat("fr-FR", { month: "short", year: "numeric" }).format(new Date(yy, mm - 1, 1));
  };
  return el("div", {},
    el("ul", { class: "bars" }, [...rows].reverse().map((r) => el("li", {},
      el("span", { class: "bar-label", text: monthName(r.month) }),
      el("span", { class: "bar-track", "aria-hidden": "true" },
        bar("kw", r.kw / max), bar("a", r.a / max)),
      el("span", { class: "bar-value", text: usd(r.kw + r.a) }))),
    ),
    el("p", { class: "legend" }, el("span", { class: "swatch kw" }), "Mot-clé 360° ", el("span", { class: "swatch a" }), "Famille A"));
}

function renderDashboard(d) {
  const t = d.totals || {};
  const kpis = [
    ["Analyses mot-clé", num(t.kw_runs)],
    ["Mots-clés analysés", num(t.kw_keywords)],
    ["Collectes famille A", num(t.a_runs)],
    ["Notions couvertes", num(t.a_notions)],
    ["Mots-clés de l'univers", num(t.a_keywords)],
    ["Dépense DataForSEO", usd((t.kw_cost || 0) + (t.a_cost || 0))],
    ["Dernier chargement", day(t.last_load)],
  ];
  $("kpis").replaceChildren(...kpis.map(([label, value]) =>
    el("div", { class: "kpi" }, el("dt", { text: label }), el("dd", { text: value }))));
  $("panels").replaceChildren(
    panel("Dépenses DataForSEO par mois", spendBars(d.spend || [])),
    panel("Dernières analyses mot-clé", table([
      ["Mot-clé", (r) => r.seed], ["Date", (r) => day(r.collected_at)],
      ["Mots-clés", (r) => num(r.total_keywords), true], ["Recherches/mois", (r) => num(r.total_search_volume), true],
      ["Coût", (r) => usd(r.api_cost_usd, 3), true],
    ], d.kw_runs || [], "Aucune analyse chargée dans BigQuery.")),
    panel("Dernières collectes famille A", table([
      ["Collecte", (r) => r.run_id], ["Date", (r) => day(r.collected_at)],
      ["Notions", (r) => num(r.notions_count), true], ["Mots-clés", (r) => num(r.keywords_count), true],
      ["Retenus", (r) => num(r.keywords_in_scope), true], ["Coût", (r) => usd(r.cost_total), true],
    ], d.a_runs || [], "Aucune collecte famille A chargée dans BigQuery pour l'instant. Lancez « Estimer le coût » puis « Lancer / reprendre la collecte ».")),
    panel("Notions les plus demandées (dernière collecte)", table([
      ["Notion", (r) => r.libelle_notion], ["Mots-clés", (r) => num(r.keywords_strong), true],
      ["Recherches/mois", (r) => num(r.search_volume_strong), true],
    ], d.top_notions || [], "Disponible après la première collecte famille A.")),
    panel("Mots-clés les plus recherchés (analyses mot-clé)", table([
      ["Mot-clé", (r) => r.keyword], ["Analyse", (r) => r.seed], ["Intention", (r) => r.intent || "–"],
      ["Recherches/mois", (r) => num(r.search_volume), true],
    ], d.top_keywords || [], "Aucun mot-clé chargé."), true),
  );
  $("dashboard-when").textContent = `Données BigQuery de ${new Date(d.generated_at).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })} · `;
}

async function loadDashboard(refresh = false) {
  const box = $("dashboard-error");
  const button = $("dashboard-refresh");
  button.disabled = true;
  try {
    renderDashboard(await api(`/api/dashboard${refresh ? "?refresh=1" : ""}`));
    box.hidden = true;
    state.dashboardAt = Date.now();
  } catch (err) {
    if (err.message === "Session expirée") return;
    box.hidden = false;
    box.textContent = err.message;
  } finally {
    button.disabled = false;
  }
}
$("dashboard-refresh").addEventListener("click", () => loadDashboard(true));

/* Inventaire : datasets, bucket, comparaison ------------------------------------------ */
function bytes(n) {
  if (!n) return "0 o";
  const units = ["o", "Ko", "Mo", "Go", "To"];
  const i = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
  return `${new Intl.NumberFormat("fr-FR", { maximumFractionDigits: i ? 1 : 0 }).format(n / 1024 ** i)} ${units[i]}`;
}
const stamp = (when) => (when ? dateFmt.format(new Date(when)) : "–");

const RUN_STATUS = {
  charge: ["success", "Chargé", "Fichiers présents dans le bucket et lignes présentes dans BigQuery."],
  a_charger: ["running", "À charger", "Fichiers complets dans le bucket, rien dans BigQuery : lancez le chargement."],
  incomplet: ["queued", "Incomplet", "Collecte interrompue ou en cours : fichiers incomplets, rien à charger pour l'instant."],
  absent_bucket: ["failure", "Absent du bucket", "Lignes dans BigQuery mais plus aucun fichier dans le bucket."],
  bq_inconnu: ["cancelled", "Inconnu", "BigQuery n'a pas pu être lu."],
  bucket_inconnu: ["cancelled", "Inconnu", "Le bucket n'a pas pu être lu."],
};

function datasetCard(d) {
  const rows = d.tables.reduce((a, t) => a + (t.rows || 0), 0);
  const size = d.tables.reduce((a, t) => a + (t.bytes || 0), 0);
  return el("section", { class: "panel wide inv" },
    el("h3", {}, el("span", { text: d.label }), " ", el("code", { text: `${d.project}.${d.name}` })),
    d.description ? el("p", { class: "result-note", text: d.description }) : null,
    el("p", { class: "inv-summary", text: `${d.tables.length} tables · ${num(rows)} lignes · ${bytes(size)} · région ${d.location || "?"}` }),
    el("div", { class: "tbl-list", role: "list" },
      el("div", { class: "tbl-row tbl-head", "aria-hidden": "true" },
        ...["Table", "Lignes", "Colonnes", "Taille", "Modifiée"].map((h, i) => el("span", { class: i ? "num" : null, text: h }))),
      d.tables.map((t) => el("details", { class: "tbl", role: "listitem" },
        el("summary", { class: "tbl-row" },
          el("span", {}, el("code", { text: t.name }), t.kind === "vue" ? " (vue)" : "",
            t.description ? el("small", { text: t.description }) : null),
          el("span", { class: "num", text: num(t.rows) }),
          el("span", { class: "num", text: num(t.columns.length) }),
          el("span", { class: "num", text: bytes(t.bytes) }),
          el("span", { class: "num", text: stamp(t.modified) })),
        el("div", { class: "table-wrap" }, el("table", { class: "result-table cols" },
          el("thead", {}, el("tr", {}, ["Colonne", "Type", "Description"].map((h) => el("th", { scope: "col", text: h })))),
          el("tbody", {}, t.columns.map((c) => el("tr", {},
            el("td", {}, el("code", { text: c.name }),
              c.partition ? el("span", { class: "badge", text: "partition" }) : null,
              c.cluster ? el("span", { class: "badge", text: `cluster ${c.cluster}` }) : null),
            el("td", { class: "type", text: c.type }),
            el("td", { text: c.description || "–" }))))))))));
}

function bucketCard(b) {
  return el("section", { class: "panel wide inv" },
    el("h3", {}, el("span", { text: "Bucket" }), " ", el("code", { text: `gs://${b.name}` })),
    el("p", { class: "inv-summary", text: `${num(b.objects)} objets · ${bytes(b.bytes)}${b.truncated ? " · liste tronquée (bucket très volumineux)" : ""}` }),
    table([
      ["Dossier", (p) => p.prefix], ["Objets", (p) => num(p.objects) + (p.truncated ? " +" : ""), true],
      ["Taille", (p) => bytes(p.bytes), true], ["Dernière modification", (p) => stamp(p.updated), true],
    ], b.prefixes, "Le bucket est vide."),
    el("p", {}, extLink(`https://console.cloud.google.com/storage/browser/${b.name}`, "Ouvrir le bucket dans la console Google Cloud")));
}

async function reloadRun(reload, button, note) {
  button.disabled = true;
  try {
    await api("/api/dispatch", { method: "POST", body: { action: reload.action, params: { target: reload.target } } });
    note.textContent = "Chargement lancé : suivez-le dans l'onglet « Lancer et suivre ».";
    setTimeout(refreshRuns, 3000);
  } catch (err) {
    note.textContent = err.message;
    button.disabled = false;
  }
}

function comparisonCard(c) {
  const t = c.totals;
  const note = el("p", { class: "result-note", role: "status" });
  const rows = c.rows.map((r) => {
    const [cls, label, help] = RUN_STATUS[r.status];
    const bqTables = r.bq ? Object.entries(r.bq).sort(([a], [b]) => a.localeCompare(b)) : [];
    const action = r.reload ? el("button", { type: "button", class: "copy", text: "Charger dans BigQuery" }) : null;
    if (action) action.addEventListener("click", () => reloadRun(r.reload, action, note));
    return el("tr", {},
      el("td", {}, el("code", { text: r.run })),
      el("td", { class: "num" }, r.bucket ? `${num(r.bucket.objects)} fichiers · ${bytes(r.bucket.bytes)}` : "–",
        r.bucket ? el("small", { text: Object.entries(r.bucket.folders).map(([f, n]) => `${f} ${n}`).join(" · ") }) : null),
      el("td", {}, r.bucket?.ndjson.length ? r.bucket.ndjson.join(", ") : "–"),
      el("td", { class: "num" }, r.bq ? num(r.bq_rows) : "–",
        bqTables.length ? el("small", { text: bqTables.map(([k, n]) => `${k} ${num(n)}`).join(" · ") }) : null),
      el("td", {}, el("span", { class: `stamp ${cls}`, title: help, text: label }), action ? el("br") : null, action));
  });
  return el("section", { class: "panel wide inv" },
    el("h3", { text: `Bucket ↔ BigQuery : ${c.label}` }),
    el("p", { class: "inv-summary", text: `${t.bucket} exécution(s) dans gs://…/${c.prefix} · ${t.bigquery} dans le dataset ${c.dataset} · `
      + `${t.charge} chargée(s), ${t.a_charger} à charger, ${t.incomplet} incomplète(s), ${t.absent_bucket} absente(s) du bucket` }),
    c.partial ? el("p", { class: "result-error", text: "Comparaison partielle : l'un des deux côtés n'a pas pu être lu (voir ci-dessus)." }) : null,
    rows.length ? el("div", { class: "table-wrap" }, el("table", { class: "result-table compare" },
      el("thead", {}, el("tr", {}, ["Exécution", "Bucket", "NDJSON préparés", "Lignes BigQuery", "Statut"].map((h, i) =>
        el("th", { scope: "col", class: i === 1 || i === 3 ? "num" : null, text: h })))),
      el("tbody", {}, rows))) : el("p", { class: "empty", text: "Aucune exécution, ni dans le bucket ni dans BigQuery." }),
    note,
    el("p", { class: "legend-status" }, Object.entries(RUN_STATUS).slice(0, 4).map(([, [cls, label, help]]) =>
      el("span", {}, el("span", { class: `stamp ${cls}`, text: label }), ` ${help}`))));
}

function renderInventory(d) {
  const parts = [];
  if (d.bigquery_error) parts.push(el("p", { class: "banner", text: `BigQuery : ${d.bigquery_error}` }));
  else parts.push(...d.datasets.map(datasetCard));
  if (d.bucket_error) parts.push(el("p", { class: "banner", text: `Bucket : ${d.bucket_error}` }));
  else parts.push(bucketCard(d.bucket));
  parts.push(...d.comparison.map(comparisonCard));
  $("inventory").replaceChildren(el("div", { class: "panels" }, parts));
  $("inventory-when").textContent = `Lu à ${new Date(d.generated_at).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })} · `;
}

async function loadInventory(refresh = false) {
  const button = $("inventory-refresh");
  button.disabled = true;
  $("inventory-loading").hidden = false;
  try {
    renderInventory(await api(`/api/inventory${refresh ? "?refresh=1" : ""}`));
    state.inventoryAt = Date.now();
  } catch (err) {
    if (err.message !== "Session expirée") {
      $("inventory").replaceChildren(el("p", { class: "banner", text: `Inventaire indisponible : ${err.message}` }));
    }
  } finally {
    $("inventory-loading").hidden = true;
    button.disabled = false;
  }
}
$("inventory-refresh").addEventListener("click", () => loadInventory(true));

function showView(name) {
  for (const v of ["dashboard", "data", "visibilite", "radar", "opportunites", "rapports", "notions", "lieux", "workspace", "guide"]) {
    $(v).hidden = v !== name;
    $(`tab-${v}`).setAttribute("aria-selected", String(v === name));
  }
  $(`tab-${name}`).scrollIntoView({ block: "nearest", inline: "center" }); // téléphone : la barre défile
  if (name === "dashboard" && (!state.dashboardAt || Date.now() - state.dashboardAt > 60000)) loadDashboard();
  if (name === "dashboard" && (!state.inventoryAt || Date.now() - state.inventoryAt > 300000)) loadInventory();
  if (name === "data") window.loadDataView?.();
  if (name === "visibilite") window.loadVisibiliteView?.();
  if (name === "radar") window.loadRadarView?.();
  if (name === "opportunites") window.loadOpportunitesView?.();
  if (name === "rapports") window.loadRapportsView?.();
  if (name === "notions") window.loadNotionsView?.();
  if (name === "lieux") window.loadLieuxView?.();
  if (name === "guide") window.loadGuideView?.();
}
$("tab-dashboard").addEventListener("click", () => showView("dashboard"));
$("tab-workspace").addEventListener("click", () => showView("workspace"));
$("tab-data").addEventListener("click", () => showView("data"));
$("tab-visibilite").addEventListener("click", () => showView("visibilite"));
$("tab-radar").addEventListener("click", () => showView("radar"));
$("tab-opportunites").addEventListener("click", () => showView("opportunites"));
$("tab-rapports").addEventListener("click", () => showView("rapports"));
$("tab-notions").addEventListener("click", () => showView("notions"));
$("tab-lieux").addEventListener("click", () => showView("lieux"));
$("tab-guide").addEventListener("click", () => showView("guide"));

/* Démarrage --------------------------------------------------------------------- */
async function boot() {
  let session;
  try {
    session = await api("/api/session");
  } catch (err) {
    $("loading").textContent = err.message;
    return;
  }
  if (!session.authenticated) return showLogin();
  state.actions = session.actions;
  $("loading").hidden = true;
  $("login").hidden = true;
  $("tabs").hidden = false;
  $("logout").hidden = false;
  proposerSecteurs();
  renderActions();
  showView("dashboard");
  refreshRuns();
}

boot();
