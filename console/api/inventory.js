// Inventaire : contenu des datasets BigQuery, contenu du bucket et comparaison exécution par exécution.
import { guard } from "../lib/auth.js";
import { configured, dataset, project, query } from "../lib/bigquery.js";
import { bucketName, list } from "../lib/storage.js";

const CACHE_MS = 5 * 60_000;
let cache = { at: 0, data: null };

// Familles de collecte : où sont leurs fichiers, où elles sont chargées, comment on les reconnaît.
const FAMILIES = [
  { id: "keyword_360", label: "Mot-clé 360°", dataset: "keyword_360", prefix: "keyword_360/", key: "run_key",
    depth: 2, required: ["analysis.json"], reload: "keyword_360_bq" },
  { id: "univers_mots_cles", label: "Famille A : univers de mots-clés", dataset: "univers_mots_cles",
    prefix: "univers_mots_cles/", key: "run_id", depth: 1, required: ["universe.json"], reload: "famille_a_bq" },
];
const IDENT = /^[A-Za-z0-9_]+$/;

async function mapLimit(items, limit, fn) {
  const out = new Array(items.length);
  let next = 0;
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, async () => {
    while (next < items.length) {
      const i = next++;
      out[i] = await fn(items[i]);
    }
  }));
  return out;
}

const descr = (v) => {
  try { return typeof v === "string" ? JSON.parse(v) : v; } catch { return v; }
};

/* BigQuery ------------------------------------------------------------------------ */
async function datasetInventory(p, family) {
  const ds = family.dataset;
  const path = `\`${p}.${ds}`;
  const [meta, tables, columns, options] = await Promise.all([
    dataset(ds),
    query(`SELECT table_id, type, row_count, size_bytes, TIMESTAMP_MILLIS(last_modified_time) AS modified,
             TIMESTAMP_MILLIS(creation_time) AS created FROM ${path}.__TABLES__\` ORDER BY table_id`),
    query(`SELECT c.table_name, c.column_name, c.data_type, c.is_partitioning_column, c.clustering_ordinal_position,
             f.description
           FROM ${path}.INFORMATION_SCHEMA.COLUMNS\` c
           LEFT JOIN ${path}.INFORMATION_SCHEMA.COLUMN_FIELD_PATHS\` f
             ON f.table_name = c.table_name AND f.field_path = c.column_name
           ORDER BY c.table_name, c.ordinal_position`),
    query(`SELECT table_name, option_value FROM ${path}.INFORMATION_SCHEMA.TABLE_OPTIONS\`
           WHERE option_name = 'description'`),
  ]);
  const tdesc = Object.fromEntries(options.map((o) => [o.table_name, descr(o.option_value)]));
  const cols = {};
  for (const c of columns) {
    (cols[c.table_name] ||= []).push({
      name: c.column_name, type: c.data_type, description: c.description || "",
      partition: c.is_partitioning_column === "YES", cluster: c.clustering_ordinal_position || null,
    });
  }
  const list = tables.map((t) => ({
    name: t.table_id, kind: t.type === 2 ? "vue" : "table", rows: t.row_count, bytes: t.size_bytes,
    modified: t.modified, created: t.created, description: tdesc[t.table_id] || "", columns: cols[t.table_id] || [],
  }));

  // Lignes par exécution, pour chaque table qui porte la clé d'exécution.
  const keyed = list.filter((t) => IDENT.test(t.name) && t.columns.some((c) => c.name === family.key));
  const perRun = {};
  if (keyed.length) {
    const sql = keyed.map((t) => `SELECT '${t.name}' AS t, CAST(${family.key} AS STRING) AS run, COUNT(*) AS n
      FROM ${path}.${t.name}\` GROUP BY run`).join("\nUNION ALL\n");
    for (const r of await query(sql)) (perRun[r.run] ||= {})[r.t] = r.n;
  }
  return {
    name: ds, family: family.id, label: family.label, project: p,
    description: meta.description || "", location: meta.location, created: meta.creationTime ? new Date(Number(meta.creationTime)).toISOString() : null,
    tables: list, perRun,
  };
}

/* Bucket -------------------------------------------------------------------------- */
function summarize(items) {
  return items.reduce((a, it) => ({
    objects: a.objects + 1, bytes: a.bytes + it.size, updated: !a.updated || it.updated > a.updated ? it.updated : a.updated,
  }), { objects: 0, bytes: 0, updated: null });
}

function groupRuns(family, items) {
  const runs = new Map();
  for (const it of items) {
    const parts = it.name.slice(family.prefix.length).split("/");
    if (parts.length <= family.depth) continue; // fichier hors dossier d'exécution
    const run = parts.slice(0, family.depth).join("/");
    const rest = parts.slice(family.depth);
    const r = runs.get(run) || { run, objects: 0, bytes: 0, updated: null, folders: {}, files: new Set(), ndjson: [] };
    r.objects += 1;
    r.bytes += it.size;
    if (!r.updated || it.updated > r.updated) r.updated = it.updated;
    const folder = rest.length > 1 ? rest[0] : "(racine)";
    r.folders[folder] = (r.folders[folder] || 0) + 1;
    if (rest.length === 1) r.files.add(rest[0]);
    if (rest[0] === "bq" && rest[1]?.endsWith(".ndjson")) r.ndjson.push(rest[1].replace(/\.ndjson$/, ""));
    runs.set(run, r);
  }
  return [...runs.values()].map((r) => ({
    ...r, files: [...r.files], complete: family.required.every((f) => r.files.has(f)),
  }));
}

async function bucketInventory() {
  const root = await list("", { delimiter: "/", maxPages: 2 });
  const prefixes = [];
  const runs = {};
  let truncated = root.truncated;
  await mapLimit(root.prefixes, 4, async (prefix) => {
    const family = FAMILIES.find((f) => f.prefix === prefix);
    let items = [];
    let cut = false;
    if (family?.depth === 1) {
      // Famille A : beaucoup de fichiers par collecte, liste parallèle dossier par dossier.
      const top = await list(prefix, { delimiter: "/", maxPages: 2 });
      const parts = await mapLimit(top.prefixes, 6, (p) => list(p, { maxPages: 8 }));
      items = [...top.items, ...parts.flatMap((x) => x.items)];
      cut = top.truncated || parts.some((x) => x.truncated);
    } else {
      const all = await list(prefix, { maxPages: family ? 20 : 5 });
      items = all.items;
      cut = all.truncated;
    }
    truncated ||= cut;
    prefixes.push({ prefix, family: family?.id || null, ...summarize(items), truncated: cut });
    if (family) runs[family.id] = groupRuns(family, items);
  });
  if (root.items.length) prefixes.push({ prefix: "(racine)", family: null, ...summarize(root.items), truncated: false });
  prefixes.sort((a, b) => a.prefix.localeCompare(b.prefix));
  const total = prefixes.reduce((a, p) => ({ objects: a.objects + p.objects, bytes: a.bytes + p.bytes }), { objects: 0, bytes: 0 });
  return { name: bucketName(), ...total, prefixes, runs, truncated };
}

/* Comparaison --------------------------------------------------------------------- */
function compare(family, bucketRuns, ds) {
  const byRun = new Map();
  for (const r of bucketRuns || []) byRun.set(r.run, { run: r.run, bucket: r });
  for (const [run, tables] of Object.entries(ds?.perRun || {})) {
    byRun.set(run, { ...(byRun.get(run) || { run }), bq: tables });
  }
  const rows = [...byRun.values()].map((r) => {
    const loaded = r.bq && Object.values(r.bq).some((n) => n > 0);
    let status;
    if (r.bucket && !ds) status = "bq_inconnu";            // BigQuery illisible : pas de verdict
    else if (!r.bucket && bucketRuns === null) status = "bucket_inconnu"; // bucket illisible
    else if (r.bucket && loaded) status = "charge";
    else if (r.bucket && !r.bucket.complete) status = "incomplet";
    else if (r.bucket) status = "a_charger";
    else status = "absent_bucket";
    return {
      run: r.run, status,
      bucket: r.bucket ? { objects: r.bucket.objects, bytes: r.bucket.bytes, updated: r.bucket.updated,
        folders: r.bucket.folders, ndjson: r.bucket.ndjson.sort(), complete: r.bucket.complete } : null,
      bq: r.bq || null,
      bq_rows: r.bq ? Object.values(r.bq).reduce((a, n) => a + n, 0) : 0,
      reload: status === "a_charger" ? { action: family.reload,
        target: family.depth === 2 ? `gs://${bucketName()}/${family.prefix}${r.run}` : r.run } : null,
    };
  });
  const runId = (r) => r.run.split("/").pop();
  rows.sort((a, b) => runId(b).localeCompare(runId(a)));
  const count = (s) => rows.filter((r) => r.status === s).length;
  return {
    family: family.id, label: family.label, dataset: family.dataset, prefix: family.prefix,
    totals: { bucket: rows.filter((r) => r.bucket).length, bigquery: rows.filter((r) => r.bq).length,
      charge: count("charge"), a_charger: count("a_charger"), incomplet: count("incomplet"),
      absent_bucket: count("absent_bucket") },
    rows: rows.slice(0, 60),
    partial: !bucketRuns || !ds,
  };
}

export default async function handler(req, res) {
  if (!guard(req, res)) return;
  res.setHeader("Cache-Control", "no-store");
  if (!configured()) {
    return res.status(503).json({ error: "Inventaire non configuré : ajoutez la variable GCP_SA_KEY dans Vercel." });
  }
  if (req.query?.refresh !== "1" && cache.data && Date.now() - cache.at < CACHE_MS) {
    return res.status(200).json(cache.data);
  }
  const p = project();
  if (!/^[a-z][a-z0-9-]{4,62}$/.test(p)) return res.status(500).json({ error: "GCP_PROJECT invalide" });

  const [bq, bucket] = await Promise.allSettled([
    Promise.all(FAMILIES.map((f) => datasetInventory(p, f))),
    bucketInventory(),
  ]);
  const datasets = bq.status === "fulfilled" ? bq.value : null;
  const store = bucket.status === "fulfilled" ? bucket.value : null;
  const data = {
    generated_at: new Date().toISOString(),
    project: p,
    datasets: datasets?.map(({ perRun, ...d }) => d) || null,
    bigquery_error: bq.status === "rejected" ? bq.reason.message : null,
    bucket: store && { ...store, runs: undefined },
    bucket_error: bucket.status === "rejected" ? bucket.reason.message : null,
    comparison: FAMILIES.map((f) => compare(f, store ? store.runs[f.id] || [] : null,
      datasets?.find((d) => d.family === f.id))),
  };
  if (datasets && store) cache = { at: Date.now(), data };
  return res.status(200).json(data);
}
