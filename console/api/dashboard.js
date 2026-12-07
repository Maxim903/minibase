// Tableau de bord : quelques chiffres lus dans BigQuery (datasets keyword_360 et univers_mots_cles).
import { guard } from "../lib/auth.js";
import { configured, project, query } from "../lib/bigquery.js";

const CACHE_MS = 60_000;
let cache = { at: 0, data: null };

function sql(p) {
  if (!/^[a-z][a-z0-9-]{4,62}$/.test(p)) throw new Error("GCP_PROJECT invalide");
  const kw = `\`${p}.keyword_360`;
  const um = `\`${p}.univers_mots_cles`;
  return {
    totals: `SELECT
      (SELECT COUNT(*) FROM ${kw}.runs\`) AS kw_runs,
      (SELECT COUNT(DISTINCT keyword_norm) FROM ${kw}.keywords\`) AS kw_keywords,
      (SELECT IFNULL(SUM(api_cost_usd), 0) FROM ${kw}.runs\`) AS kw_cost,
      (SELECT COUNT(*) FROM ${um}.runs\`) AS a_runs,
      (SELECT COUNT(DISTINCT notion_id) FROM ${um}.notions\`) AS a_notions,
      (SELECT COUNT(DISTINCT keyword_norm) FROM ${um}.keywords\`) AS a_keywords,
      (SELECT IFNULL(SUM(cost_total), 0) FROM ${um}.runs\`) AS a_cost,
      (SELECT MAX(loaded_at) FROM (SELECT loaded_at FROM ${kw}.runs\` UNION ALL SELECT loaded_at FROM ${um}.runs\`)) AS last_load`,
    spend: `SELECT month, ROUND(SUM(IF(src = 'kw', c, 0)), 4) AS kw, ROUND(SUM(IF(src = 'a', c, 0)), 4) AS a
      FROM (SELECT FORMAT_TIMESTAMP('%Y-%m', collected_at) AS month, 'kw' AS src, api_cost_usd AS c FROM ${kw}.runs\`
            UNION ALL SELECT FORMAT_TIMESTAMP('%Y-%m', collected_at), 'a', cost_total FROM ${um}.runs\`)
      GROUP BY month ORDER BY month DESC LIMIT 6`,
    kw_runs: `SELECT run_key, seed, collected_at, total_keywords, total_search_volume, facet_count, api_cost_usd
      FROM ${kw}.runs\` ORDER BY collected_at DESC LIMIT 8`,
    a_runs: `SELECT run_id, collected_at, notions_count, keywords_count, keywords_in_scope, cost_total
      FROM ${um}.runs\` ORDER BY collected_at DESC LIMIT 8`,
    top_notions: `SELECT libelle_notion, keywords_strong, search_volume_strong FROM ${um}.notions\`
      WHERE run_id = (SELECT run_id FROM ${um}.runs\` ORDER BY collected_at DESC LIMIT 1)
      ORDER BY search_volume_strong DESC LIMIT 10`,
    top_keywords: `SELECT keyword, MAX(search_volume) AS search_volume, ANY_VALUE(seed) AS seed, ANY_VALUE(intent) AS intent
      FROM ${kw}.keywords\` WHERE search_volume IS NOT NULL
      GROUP BY keyword ORDER BY search_volume DESC LIMIT 10`,
  };
}

export default async function handler(req, res) {
  if (!guard(req, res)) return;
  res.setHeader("Cache-Control", "no-store");
  if (!configured()) {
    return res.status(503).json({
      error: "Tableau de bord non configuré : ajoutez la variable GCP_SA_KEY dans Vercel (voir console/README.md).",
    });
  }
  const fresh = req.query?.refresh === "1";
  if (!fresh && cache.data && Date.now() - cache.at < CACHE_MS) return res.status(200).json(cache.data);
  try {
    const queries = sql(project());
    const names = Object.keys(queries);
    const results = await Promise.all(names.map((n) => query(queries[n])));
    const data = Object.fromEntries(names.map((n, i) => [n, results[i]]));
    data.totals = data.totals[0] || {};
    data.generated_at = new Date().toISOString();
    data.project = project();
    cache = { at: Date.now(), data };
    return res.status(200).json(data);
  } catch (err) {
    return res.status(502).json({ error: err.message });
  }
}
