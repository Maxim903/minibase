// Écran « Données » : lecture des résultats (mot-clé 360° et famille A) sous forme de graphiques et de tableaux.
// Utilise les fonctions de app.js (el, api, $, num, usd, day).
"use strict";

/** Secteur et pays d'une collecte, seulement s'ils sortent de l'ordinaire (Droit, France). */
const contexte = (r) => [secteurDe(r) === "Droit" ? "" : `${r.secteur} · `, r.location_code && r.location_code !== 2250 ? `pays ${r.location_code} · ` : ""].join("");

const dataState = { view: "keyword_360", runs: {}, data: {}, loadedAt: {} };

/* Infobulle partagée ----------------------------------------------------------------- */
const tip = el("div", { class: "tip", role: "tooltip", hidden: true });
document.body.append(tip);
function showTip(target, lines, x, y) {
  tip.replaceChildren(...lines.map((l, i) => el(i ? "span" : "strong", { text: l })));
  tip.hidden = false;
  const r = target.getBoundingClientRect();
  const px = x ?? r.left + r.width / 2;
  const py = y ?? r.top;
  const w = tip.offsetWidth;
  tip.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, px - w / 2))}px`;
  tip.style.top = `${Math.max(8, py - tip.offsetHeight - 10)}px`;
}
function hideTip() { tip.hidden = true; }
function withTip(node, lines) {
  node.tabIndex = 0;
  node.addEventListener("pointerenter", () => showTip(node, lines()));
  node.addEventListener("pointerleave", hideTip);
  node.addEventListener("focus", () => showTip(node, lines()));
  node.addEventListener("blur", hideTip);
  return node;
}
window.addEventListener("scroll", hideTip, { passive: true });

/* Barres horizontales (grandeur, une seule teinte) ---------------------------------------- */
function hbars(rows, { label, value, fmt = num, sub, tipLines, empty = "Aucune donnée.", onPick, picked }) {
  if (!rows.length) return el("p", { class: "empty", text: empty });
  const max = Math.max(...rows.map(value), 1);
  return el("ol", { class: "hbars" }, rows.map((r) => {
    const fill = el("span", { class: "hbar-fill" });
    fill.style.width = `${Math.max(0.5, (value(r) / max) * 100)}%`;
    const item = withTip(el("li", {},
      el("span", { class: "hbar-label" }, label(r), sub ? el("small", { text: sub(r) }) : null),
      el("span", { class: "hbar-track", "aria-hidden": "true" }, fill),
      el("span", { class: "hbar-value", text: fmt(value(r)) })),
    () => (tipLines ? tipLines(r) : [label(r), fmt(value(r))]));
    if (onPick) {
      item.classList.add("pickable");
      item.setAttribute("role", "button");
      if (picked && picked(r)) item.setAttribute("aria-pressed", "true");
      item.addEventListener("click", () => onPick(r));
      item.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(r); } });
    }
    return item;
  }));
}

/* Courbe mensuelle (une série, survol avec repère vertical) ----------------------------------- */
const SVG = "http://www.w3.org/2000/svg";
function svg(tag, attrs = {}) {
  const n = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  return n;
}
const monthLabel = (ym, long = false) => {
  const [y, m] = ym.split("-").map(Number);
  return new Intl.DateTimeFormat("fr-FR", { month: long ? "long" : "short", year: "numeric" }).format(new Date(y, m - 1, 1));
};

function lineChart(points, { value, label, tipLines }) {
  if (points.length < 2) return el("p", { class: "empty", text: "Pas assez de mois pour tracer une évolution." });
  const W = 1100, H = 260, L = 56, R = 16, T = 12, B = 28;
  const vals = points.map(value);
  const max = Math.max(...vals) * 1.08 || 1;
  const x = (i) => L + (i * (W - L - R)) / (points.length - 1);
  const y = (v) => T + (H - T - B) * (1 - v / max);
  const chart = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "line-chart", role: "img",
    "aria-label": `Évolution de ${monthLabel(label(points[0]), true)} à ${monthLabel(label(points.at(-1)), true)}` });
  for (const f of [0, 0.5, 1]) {
    const v = max * f;
    chart.append(svg("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: "grid" }));
    const t = svg("text", { x: L - 8, y: y(v) + 4, class: "axis", "text-anchor": "end" });
    t.textContent = new Intl.NumberFormat("fr-FR", { notation: "compact" }).format(v);
    chart.append(t);
  }
  const step = Math.ceil(points.length / 6);
  points.forEach((p, i) => {
    if (i % step && i !== points.length - 1) return;
    const anchor = i === 0 ? "start" : i === points.length - 1 ? "end" : "middle";
    const t = svg("text", { x: x(i), y: H - 8, class: "axis", "text-anchor": anchor });
    t.textContent = monthLabel(label(p));
    chart.append(t);
  });
  chart.append(svg("path", { d: points.map((p, i) => `${i ? "L" : "M"}${x(i)},${y(value(p))}`).join(""), class: "line" }));
  const cross = svg("line", { y1: T, y2: H - B, class: "cross", visibility: "hidden" });
  const dot = svg("circle", { r: 5, class: "dot", visibility: "hidden" });
  chart.append(cross, dot);
  const band = (W - L - R) / (points.length - 1);
  points.forEach((p, i) => {
    const hit = svg("rect", { x: x(i) - band / 2, y: T, width: band, height: H - T - B, class: "hit" });
    hit.addEventListener("pointerenter", (e) => {
      for (const n of [cross, dot]) n.setAttribute("visibility", "visible");
      cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i));
      dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(value(p)));
      const r = dot.getBoundingClientRect();
      showTip(hit, tipLines(p), r.left + r.width / 2, r.top);
      void e;
    });
    chart.append(hit);
  });
  chart.addEventListener("pointerleave", () => {
    for (const n of [cross, dot]) n.setAttribute("visibility", "hidden");
    hideTip();
  });
  const table = el("details", { class: "chart-table" }, el("summary", { text: "Voir les valeurs" }),
    el("div", { class: "table-wrap" }, el("table", { class: "result-table" },
      el("thead", {}, el("tr", {}, el("th", { text: "Mois" }), el("th", { class: "num", text: "Recherches" }))),
      el("tbody", {}, points.map((p) => el("tr", {}, el("td", { text: monthLabel(label(p), true) }),
        el("td", { class: "num", text: num(value(p)) })))))));
  return el("div", {}, chart, table);
}

/* Tableau de mots-clés filtrable ------------------------------------------------------- */
function keywordExplorer(rows, { columns, filters, initialSort = "search_volume", pageSize = 100 }) {
  const st = { q: "", values: {}, sort: initialSort, dir: -1, shown: pageSize };
  const count = el("p", { class: "explorer-count", "aria-live": "polite" });
  const body = el("tbody");
  const more = el("button", { type: "button", class: "secondary more", text: "Afficher plus" });
  const search = el("input", { type: "search", placeholder: "Rechercher un mot-clé", "aria-label": "Rechercher un mot-clé" });
  search.addEventListener("input", () => { st.q = search.value.trim().toLowerCase(); st.shown = pageSize; draw(); });
  const controls = filters.map((f) => {
    if (f.type === "check") {
      const box = el("input", { type: "checkbox" });
      box.addEventListener("change", () => { st.values[f.id] = box.checked; st.shown = pageSize; draw(); });
      return el("label", { class: "check" }, box, f.label);
    }
    const sel = el("select", { "aria-label": f.label }, el("option", { value: "", text: f.label }),
      f.options.map(([v, t]) => el("option", { value: v, text: t })));
    sel.addEventListener("change", () => { st.values[f.id] = sel.value; st.shown = pageSize; draw(); });
    return sel;
  });
  const heads = columns.map((c) => {
    const th = el("th", { scope: "col", class: c.num ? "num" : null });
    if (c.sort) {
      const b = el("button", { type: "button", class: "sort", text: c.label });
      b.addEventListener("click", () => {
        st.dir = st.sort === c.sort ? -st.dir : -1;
        st.sort = c.sort;
        draw();
      });
      th.append(b);
    } else th.textContent = c.label;
    return th;
  });
  more.addEventListener("click", () => { st.shown += pageSize; draw(); });

  function draw() {
    let list = rows.filter((r) => !st.q || r.keyword.toLowerCase().includes(st.q));
    for (const f of filters) if (st.values[f.id]) list = list.filter((r) => f.test(r, st.values[f.id]));
    const k = st.sort;
    list = [...list].sort((a, b) => {
      const va = a[k] ?? -Infinity, vb = b[k] ?? -Infinity;
      return (typeof va === "string" ? va.localeCompare(vb) : va - vb) * st.dir;
    });
    const vol = list.reduce((a, r) => a + (r.search_volume || 0), 0);
    count.textContent = `${num(list.length)} mot(s)-clé(s) · ${num(vol)} recherches/mois`;
    body.replaceChildren(...list.slice(0, st.shown).map((r) => el("tr", {},
      columns.map((c) => el("td", { class: c.num ? "num" : null, text: c.get(r) })))));
    more.hidden = list.length <= st.shown;
    heads.forEach((th, i) => th.setAttribute("aria-sort",
      columns[i].sort === st.sort ? (st.dir < 0 ? "descending" : "ascending") : "none"));
  }
  draw();
  return el("div", { class: "explorer" },
    el("div", { class: "explorer-filters" }, search, ...controls),
    count,
    el("div", { class: "table-wrap" }, el("table", { class: "result-table" }, el("thead", {}, el("tr", {}, heads)), body)),
    more);
}

const pct = (n, total) => (total ? `${new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 }).format((n / total) * 100)} %` : "–");
const money = (n) => (n === null || n === undefined ? "–" : usd(n));
const kpiList = (items) => el("dl", { class: "kpis" }, items.map(([label, value, note]) =>
  el("div", { class: "kpi" }, el("dt", { text: label }), el("dd", { text: value }), note ? el("p", { class: "kpi-note", text: note }) : null)));

/* Vue Mot-clé 360° ---------------------------------------------------------------------- */
function renderKeyword360(d) {
  const info = d.run_info || {};
  const kws = d.keywords || [];
  const total = kws.reduce((a, r) => a + (r.search_volume || 0), 0);
  const withCpc = kws.filter((r) => r.cpc && r.search_volume);
  const cpcW = withCpc.reduce((a, r) => a + r.cpc * r.search_volume, 0) / (withCpc.reduce((a, r) => a + r.search_volume, 0) || 1);
  const questions = kws.filter((r) => r.is_question);
  const intents = d.intents || [];
  const lex = d.lexical || [];
  const serp = d.serp || [];
  return [
    kpiList([
      ["Mots-clés", num(kws.length)],
      ["Recherches/mois", num(total), "cumul des volumes connus"],
      ["CPC moyen", withCpc.length ? usd(cpcW) : "–", "pondéré par le volume"],
      ["Questions", num(questions.length), pct(questions.length, kws.length) + " des mots-clés"],
      ["Facettes", num(info.facet_count)],
      ["Collecte", day(info.collected_at), `coût ${money(info.api_cost_usd)}`],
    ]),
    el("div", { class: "panels" },
      panel("Intentions de recherche", hbars(intents, {
        label: (r) => r.intent, value: (r) => r.volume, sub: (r) => `${num(r.keywords)} mots-clés · ${pct(r.volume, total)} du volume`,
        tipLines: (r) => [r.intent, `${num(r.volume)} recherches/mois (${pct(r.volume, total)})`, `${num(r.keywords)} mots-clés`],
      })),
      panel("Facettes thématiques les plus recherchées", hbars(d.facets || [], {
        label: (r) => r.facet, value: (r) => r.total_search_volume, sub: (r) => `${num(r.keyword_count)} mots-clés · ex. « ${r.top_keyword} »`,
        tipLines: (r) => [r.facet, `${num(r.total_search_volume)} recherches/mois`, `${num(r.keyword_count)} mots-clés`, `Le plus recherché : ${r.top_keyword}`],
      })),
      panel("Questions les plus posées", questions.length ? el("ol", { class: "rank-list" },
        questions.slice(0, 12).map((r) => el("li", {}, el("span", { text: r.keyword }), el("span", { class: "num", text: num(r.search_volume) }))))
        : el("p", { class: "empty", text: "Aucune question dans cette analyse." })),
      panel("Champ lexical", el("div", {},
        ...[["unigram", "Termes associés"], ["bigram", "Expressions"]].map(([type, title]) => {
          const terms = lex.filter((t) => t.term_type === type);
          const top = Math.max(...terms.map((t) => t.weight), 1);
          return el("div", { class: "lexical" }, el("h4", { text: title }),
            terms.length ? el("ul", { class: "chips" }, terms.map((t) => {
              const chip = el("li", { class: "chip", text: t.term });
              chip.style.setProperty("--w", (0.35 + 0.65 * (t.weight / top)).toFixed(2));
              return withTip(chip, () => [t.term, `rang ${t.term_rank} · poids ${new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 }).format(t.weight)}`]);
            })) : el("p", { class: "empty", text: "–" }));
        }))),
      panel("Google : première page pour « " + (info.seed || "") + " »", serp.length ? table([
        ["Rang", (r) => String(r.rank_absolute), true], ["Type", (r) => (r.item_type === "local_pack" ? "pack local" : "naturel")],
        ["Site", (r) => r.domain || "–"], ["Titre", (r) => r.title || "–"],
        ["Avis", (r) => (r.rating_value ? `${r.rating_value} ★ (${num(r.rating_votes)})` : "–"), true],
      ], serp, "") : el("p", { class: "empty", text: "Pas de résultats Google enregistrés." }), true),
      panel("Tous les mots-clés", keywordExplorer(kws, {
        columns: [
          { label: "Mot-clé", get: (r) => r.keyword, sort: "keyword" },
          { label: "Recherches/mois", get: (r) => num(r.search_volume), num: true, sort: "search_volume" },
          { label: "CPC", get: (r) => (r.cpc ? usd(r.cpc) : "–"), num: true, sort: "cpc" },
          { label: "Difficulté", get: (r) => (r.keyword_difficulty ?? "–").toString(), num: true, sort: "keyword_difficulty" },
          { label: "Intention", get: (r) => r.intent || "–" },
          { label: "Facette", get: (r) => r.facet || "–" },
        ],
        filters: [
          { id: "facet", label: "Toutes les facettes", options: [...new Set(kws.map((r) => r.facet).filter(Boolean))].sort().map((f) => [f, f]), test: (r, v) => r.facet === v },
          { id: "intent", label: "Toutes les intentions", options: intents.map((i) => [i.intent, i.intent]), test: (r, v) => (r.intent || "inconnue") === v },
          { id: "q", type: "check", label: "Questions uniquement", test: (r) => r.is_question },
        ],
      }), true),
    ),
  ];
}

/* Vue Famille A ------------------------------------------------------------------------- */
function renderFamilleA(d) {
  const info = d.run_info || {};
  const kws = d.keywords || [];
  const notions = d.notions || [];
  const names = new Map(notions.map((n) => [n.notion_id, n.libelle_notion]));
  const inScope = kws.filter((r) => r.in_scope);
  const total = inScope.reduce((a, r) => a + (r.search_volume || 0), 0);
  const silent = notions.filter((n) => !n.search_volume_strong);
  const trend = d.trend || [];
  const last = trend.at(-1);
  const yearAgo = trend.length >= 13 ? trend.at(-13) : null;
  const yoy = last && yearAgo && yearAgo.volume ? (last.volume / yearAgo.volume - 1) * 100 : null;
  return [
    kpiList([
      ["Notions", num(notions.length || info.notions_count)],
      ["Mots-clés de l'univers", num(info.keywords_count ?? kws.length)],
      ["Retenus", num(info.keywords_in_scope ?? inScope.length), `volume ≥ ${num(info.min_volume ?? 0)}`],
      ["Recherches/mois", num(total), "mots-clés retenus"],
      ["Sur un an", yoy === null ? "–" : `${yoy > 0 ? "+" : ""}${new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 }).format(yoy)} %`,
        last ? `${monthLabel(last.ym)} vs ${yearAgo ? monthLabel(yearAgo.ym) : "–"}` : "historique A5 absent"],
      ["Collecte", day(info.collected_at), `coût ${money(info.cost_total)}`],
    ]),
    el("div", { class: "panels" },
      panel("Notions les plus recherchées", hbars(notions.filter((n) => n.search_volume_strong).slice(0, 15), {
        label: (r) => r.libelle_notion, value: (r) => r.search_volume_strong, sub: (r) => `${num(r.keywords_strong)} mots-clés directs`,
        tipLines: (r) => [r.libelle_notion, `${num(r.search_volume_strong)} recherches/mois`, `${num(r.keywords_strong)} mots-clés contenant la notion`, `${num(r.keywords_found)} mots-clés rattachés au total`],
        empty: "Aucune notion avec une demande mesurée.",
      })),
      panel("Intentions (mots-clés retenus)", hbars(d.intents || [], {
        label: (r) => r.intent, value: (r) => r.volume, sub: (r) => `${num(r.keywords)} mots-clés · ${pct(r.volume, total)} du volume`,
        tipLines: (r) => [r.intent, `${num(r.volume)} recherches/mois (${pct(r.volume, total)})`, `${num(r.keywords)} mots-clés`],
      })),
      panel("Évolution mensuelle de la demande", trend.length ? el("div", {},
        el("p", { class: "result-note", text: `Somme des volumes mensuels des mots-clés retenus (historique A5).` }),
        lineChart(trend, { value: (p) => p.volume, label: (p) => p.ym,
          tipLines: (p) => [monthLabel(p.ym, true), `${num(p.volume)} recherches`, `${num(p.keywords)} mots-clés mesurés`] }))
        : el("p", { class: "empty", text: "Historique A5 non collecté pour cette collecte." }), true),
      panel("Origine des mots-clés", hbars(d.sources || [], {
        label: (r) => ({ suggestions: "Suggestions Labs", related: "Recherches associées", ideas: "Idées de mots-clés", autocomplete: "Autocomplete Google" }[r.source] || r.source),
        value: (r) => r.keywords, sub: (r) => `${pct(r.keywords, kws.length)} de l'univers`,
      })),
      panel(`Notions sans demande mesurée (${num(silent.length)})`, silent.length ? el("div", {},
        el("p", { class: "result-note", text: "Aucun mot-clé contenant la notion n'a de volume : formulation trop technique ou sujet peu recherché." }),
        el("ul", { class: "plain-list" }, silent.slice(0, 20).map((n) => el("li", { text: n.libelle_notion }))),
        silent.length > 20 ? el("p", { class: "result-note", text: `et ${num(silent.length - 20)} autre(s).` }) : null)
        : el("p", { class: "empty", text: "Toutes les notions ont une demande mesurée." })),
      panel("Tous les mots-clés", keywordExplorer(kws, {
        columns: [
          { label: "Mot-clé", get: (r) => r.keyword, sort: "keyword" },
          { label: "Recherches/mois", get: (r) => num(r.search_volume), num: true, sort: "search_volume" },
          { label: "CPC", get: (r) => (r.cpc ? usd(r.cpc) : "–"), num: true, sort: "cpc" },
          { label: "Difficulté", get: (r) => (r.keyword_difficulty ?? "–").toString(), num: true, sort: "keyword_difficulty" },
          { label: "Intention", get: (r) => r.intent || "–" },
          { label: "Notions", get: (r) => (r.notion_ids || []).map((id) => names.get(id) || id).join(", ") },
        ],
        filters: [
          { id: "notion", label: "Toutes les notions", options: notions.map((n) => [n.notion_id, n.libelle_notion]).sort((a, b) => a[1].localeCompare(b[1])),
            test: (r, v) => (r.notion_ids || []).includes(v) },
          { id: "intent", label: "Toutes les intentions", options: (d.intents || []).map((i) => [i.intent, i.intent]), test: (r, v) => (r.intent || "inconnue") === v },
          { id: "scope", type: "check", label: "Retenus uniquement", test: (r) => r.in_scope },
        ],
      }), true),
    ),
  ];
}

/* Vue Territoires et juridictions -------------------------------------------------------- */
const TERRITORY_TYPES = [
  ["departement", "Départements"], ["tj", "Tribunaux judiciaires"], ["cph", "Prud'hommes"],
  ["ca", "Cours d'appel"], ["ta", "Tribunaux administratifs"], ["caa", "Cours administratives d'appel"],
  ["ville", "Grandes villes"],
];
const terrState = { type: "departement", metric: "volume", code: null, run: null };
const dec1 = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 });

function renderTerritoires(d) {
  if (terrState.run !== d.run) Object.assign(terrState, { run: d.run, code: null });
  const all = d.territories || [];
  const tops = new Map();
  for (const r of d.top || []) {
    const k = `${r.type_territoire}|${r.code_territoire}`;
    if (!tops.has(k)) tops.set(k, []);
    tops.get(k).push(r);
  }
  const per1000 = (r) => (r.population ? (r.volume / r.population) * 1000 : 0);
  const root = el("div");

  function draw() {
    const list = all.filter((r) => r.type_territoire === terrState.type);
    const value = terrState.metric === "volume" ? (r) => r.volume : per1000;
    const fmt = terrState.metric === "volume" ? (n) => num(Math.round(n)) : (n) => dec1.format(n);
    const sorted = [...list].sort((a, b) => value(b) - value(a));
    if (!sorted.some((r) => r.code_territoire === terrState.code)) terrState.code = sorted[0]?.code_territoire || null;
    const cur = sorted.find((r) => r.code_territoire === terrState.code);
    const total = list.reduce((a, r) => a + r.volume, 0);
    const pop = list.reduce((a, r) => a + (r.population || 0), 0);
    const isCity = terrState.type === "ville";

    const typeSel = el("div", { class: "segmented wrap", role: "group", "aria-label": "Découpage" },
      TERRITORY_TYPES.map(([id, label]) => {
        const n = all.filter((r) => r.type_territoire === id).length;
        const b = el("button", { type: "button", "aria-selected": String(id === terrState.type), text: `${label} (${n})`, disabled: !n });
        b.addEventListener("click", () => { terrState.type = id; terrState.code = null; draw(); });
        return b;
      }));
    const metricSel = el("div", { class: "segmented", role: "group", "aria-label": "Mesure" },
      [["volume", "Recherches/mois"], ["per1000", "Pour 1 000 habitants"]].map(([id, label]) => {
        const b = el("button", { type: "button", "aria-selected": String(id === terrState.metric), text: label });
        b.addEventListener("click", () => { terrState.metric = id; draw(); });
        return b;
      }));

    const top = cur ? tops.get(`${cur.type_territoire}|${cur.code_territoire}`) || [] : [];
    const detail = cur ? el("div", {},
      kpiList([
        ["Recherches/mois", num(Math.round(cur.volume)), isCity ? "mesure Google Ads de la ville" : "estimation"],
        ["Pour 1 000 habitants", cur.population ? dec1.format(per1000(cur)) : "–",
          total && pop ? `moyenne du découpage : ${dec1.format((total / pop) * 1000)}` : ""],
        ["Population", num(cur.population)],
        ...(isCity ? [] : [["Part du total", pct(cur.volume, total)]]),
      ]),
      top.length ? table([
        ["Mot-clé", (r) => r.keyword],
        ["Recherches/mois", (r) => num(Math.round(r.volume)), true],
        ["Spécificité", (r) => (r.indice === null ? "–" : `${num(r.indice)}`), true],
      ], top, "") : el("p", { class: "empty", text: "Aucun mot-clé avec un volume mesuré." }),
      el("p", { class: "result-note", text: "Spécificité : poids du mot-clé dans ce territoire rapporté à son poids en France (100 = comme la moyenne nationale, 150 = une fois et demie plus recherché ici, en proportion)." }))
      : el("p", { class: "empty", text: "Aucun territoire." });

    root.replaceChildren(
      el("div", { class: "terr-bar" }, typeSel, metricSel),
      el("p", { class: "result-note", text: isCity
        ? "Grandes villes (plus de 100 000 habitants) : volumes mesurés directement par Google Ads pour la ville. Ils sont déjà inclus dans le département et ne doivent pas lui être ajoutés."
        : "Volumes Google Ads mesurés par département (A6). Pour les juridictions, le volume de chaque département est réparti entre les ressorts au prorata de leur population (communes rattachées selon les ressorts officiels : ministère de la Justice pour TJ, prud'hommes et cours d'appel ; code de justice administrative pour TA et CAA)." }),
      el("div", { class: "panels" },
        panel(`${TERRITORY_TYPES.find(([id]) => id === terrState.type)[1]} : classement`, hbars(sorted, {
          label: (r) => r.territoire, value, fmt,
          sub: (r) => `${num(r.population)} hab. · ${num(r.keywords)} mots-clés`,
          tipLines: (r) => [r.territoire, `${num(Math.round(r.volume))} recherches/mois`,
            r.population ? `${dec1.format(per1000(r))} pour 1 000 habitants` : "", isCity ? "" : `${pct(r.volume, total)} du total`].filter(Boolean),
          onPick: (r) => { terrState.code = r.code_territoire; draw(); },
          picked: (r) => r.code_territoire === terrState.code,
          empty: "Aucun territoire de ce type dans cette collecte.",
        })),
        panel(cur ? cur.territoire : "Détail", detail)));
  }
  draw();
  const info = d.run_info || {};
  return [
    kpiList([
      ["Collecte", day(info.collected_at), `coût ${money(info.cost_total)}`],
      ["Départements mesurés", num(all.filter((r) => r.type_territoire === "departement").length)],
      ["Grandes villes mesurées", num(all.filter((r) => r.type_territoire === "ville").length)],
      ["Mots-clés mesurés par zone", num(Math.max(0, ...all.map((r) => r.keywords || 0)))],
    ]),
    root,
  ];
}

/* Chargement et navigation --------------------------------------------------------------- */
const DATA_VIEWS = {
  keyword_360: { render: renderKeyword360, runLabel: (r) => `${r.label} · ${contexte(r)}${day(r.collected_at)}`,
    empty: "Aucune analyse mot-clé chargée dans BigQuery. Lancez « Analyser un mot-clé » dans l'onglet « Lancer et suivre »." },
  famille_a: { render: renderFamilleA, runLabel: (r) => `${r.label} · ${contexte(r)}${num(r.notions_count)} notions · ${day(r.collected_at)}`,
    empty: "Aucune collecte famille A chargée dans BigQuery. Lancez une collecte, ou chargez une collecte existante depuis « Contenu des données » du tableau de bord." },
  territoires: { render: renderTerritoires, runLabel: (r) => `${r.label} · ${num(r.zones)} zones · ${day(r.collected_at)}`,
    empty: "Aucune collecte avec l'étape A6 (volumes par département et grande ville). Lancez « Lancer / reprendre la collecte » avec les étapes a6, ou une nouvelle collecte complète." },
};

async function loadData(view = dataState.view, run = "", refresh = false) {
  dataState.view = view;
  for (const v of Object.keys(DATA_VIEWS)) $(`data-tab-${v}`).setAttribute("aria-selected", String(v === view));
  const box = $("data-content");
  const select = $("data-run");
  const status = $("data-status");
  status.textContent = "Lecture de BigQuery…";
  select.disabled = true;
  try {
    const params = new URLSearchParams({ view });
    if (run) params.set("run", run);
    if (refresh) params.set("refresh", "1");
    const d = await api(`/api/data?${params}`);
    const cfg = DATA_VIEWS[view];
    select.replaceChildren(...d.runs.map((r) => el("option", { value: r.id, text: cfg.runLabel(r), selected: r.id === d.run })));
    select.hidden = !d.runs.length;
    if (!d.run) {
      box.replaceChildren(el("p", { class: "empty", text: cfg.empty }));
    } else {
      box.replaceChildren(...cfg.render(d));
    }
    status.textContent = `Lu à ${new Date(d.generated_at).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}`;
    dataState.loadedAt[view] = Date.now();
  } catch (err) {
    if (err.message === "Session expirée") return;
    status.textContent = "";
    box.replaceChildren(el("p", { class: "banner", text: err.message }));
  } finally {
    select.disabled = false;
  }
}

for (const v of Object.keys(DATA_VIEWS)) $(`data-tab-${v}`).addEventListener("click", () => loadData(v));
$("data-run").addEventListener("change", (e) => loadData(dataState.view, e.target.value));
$("data-refresh").addEventListener("click", () => loadData(dataState.view, $("data-run").value, true));
window.loadDataView = () => { if (!dataState.loadedAt[dataState.view]) loadData(); };
