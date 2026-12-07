// Console des collectes : formulaires générés depuis actions.json, registre GitHub Actions en direct.
"use strict";

const $ = (id) => document.getElementById(id);
const state = { actions: {}, runs: [], open: new Set(), timer: null, lastRefresh: null };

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

function confirmLaunch(spec, params) {
  const dialog = $("confirm");
  $("confirm-title").textContent = spec.label;
  $("confirm-cost").textContent = `Coût : ${spec.cost}`;
  const list = $("confirm-params");
  list.replaceChildren(...spec.params.filter((p) => p.name in params).flatMap((p) => [
    el("dt", { text: p.label }),
    el("dd", { text: p.type === "bool" ? (params[p.name] ? "oui" : "non") : String(params[p.name]) }),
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
  const root = $("action-groups");
  root.replaceChildren(...[...groups].map(([name, items]) => el("div", { class: "group" },
    el("h3", { text: name }),
    ...items.map(([key, spec]) => {
      const message = el("p", { role: "status", hidden: true });
      const submit = el("button", { type: "submit", class: "primary", text: "Lancer" });
      const form = el("form", { novalidate: false },
        ...spec.params.map((p) => field({ ...p, __action: key })), message, submit);
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const params = collect(form, spec);
        const paid = !/^gratuit/.test(spec.cost);
        if (paid && !(await confirmLaunch(spec, params))) return;
        submit.disabled = true;
        message.hidden = true;
        try {
          const res = await api("/api/dispatch", { method: "POST", body: { action: key, params } });
          message.className = "form-ok";
          message.textContent = `Lancée : ${res.label || spec.label}. Elle apparaît dans le registre d'ici quelques secondes.`;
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
      return el("details", { class: "action" },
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

async function loadDetail(run, box) {
  try {
    const detail = await api(`/api/run?id=${encodeURIComponent(run.id)}`);
    const steps = detail.steps.map((s) => {
      const [cls, mark] = s.status !== "completed" ? (s.status === "in_progress" ? ["run", "●"] : ["wait", "○"])
        : s.conclusion === "success" ? ["done", "✓"] : s.conclusion === "skipped" ? ["wait", "–"] : ["fail", "✕"];
      const t = s.completed_at || s.started_at;
      return el("li", {}, el("span", { class: `dot ${cls}`, text: mark, "aria-hidden": "true" }),
        el("span", { text: s.name }), t ? el("time", { datetime: t, text: dateFmt.format(new Date(t)) }) : el("span"));
    });
    box.replaceChildren(
      steps.length ? el("ol", { class: "steps" }, steps) : el("p", { text: "Étapes pas encore disponibles." }),
      el("a", { href: run.url, target: "_blank", rel: "noopener", text: "Ouvrir le journal et le résumé sur GitHub" }));
  } catch (err) {
    box.replaceChildren(el("p", { class: "form-error", text: err.message }));
  }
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
    return el("li", { class: "entry" }, row, detail);
  }));
}

async function refreshRuns() {
  try {
    const { runs } = await api("/api/runs");
    state.runs = runs;
    $("ledger-error").hidden = true;
    renderRuns();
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
  $("workspace").hidden = false;
  $("logout").hidden = false;
  renderActions();
  refreshRuns();
}

boot();
