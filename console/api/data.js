// Écran « Données » : contenu d'une analyse mot-clé 360° ou d'une collecte famille A, lu dans BigQuery.
//   GET /api/data?view=keyword_360[&run=<run_key>]
//   GET /api/data?view=famille_a[&run=<run_id>]
// Sans run : la plus récente. L'identifiant passe en paramètre de requête BigQuery (@run).
import { guard } from "../lib/auth.js";
import { configured, project, query } from "../lib/bigquery.js";

const CACHE_MS = 2 * 60_000;
const cache = new Map();

const VIEWS = {
  keyword_360: {
    dataset: "keyword_360", key: "run_key", runPattern: /^[A-Za-z0-9._-]+\/[A-Za-z0-9_-]+$/,
    runs: (t) => `SELECT run_key AS id, seed AS label, collected_at, total_keywords, total_search_volume
      FROM ${t("runs")} ORDER BY collected_at DESC LIMIT 100`,
    detail: (t) => ({
      run: [`SELECT run_key, seed, collected_at, depth, limit_per_endpoint, expand, total_keywords,
               total_search_volume, facet_count, api_cost_usd, gcs_uri FROM ${t("runs")} WHERE run_key = @run`],
      intents: [`SELECT IFNULL(intent, 'inconnue') AS intent, COUNT(*) AS keywords, SUM(IFNULL(search_volume, 0)) AS volume
               FROM ${t("keywords")} WHERE run_key = @run GROUP BY intent ORDER BY volume DESC`],
      facets: [`SELECT facet, facet_rank, keyword_count, total_search_volume, top_keyword
               FROM ${t("facets")} WHERE run_key = @run ORDER BY facet_rank LIMIT 15`],
      lexical: [`SELECT term_type, term, term_rank, weight FROM ${t("lexical_terms")}
               WHERE run_key = @run AND term_rank <= 30 ORDER BY term_type, term_rank`],
      serp: [`SELECT item_type, rank_group, rank_absolute, domain, title, url, rating_value, rating_votes
               FROM ${t("serp_results")} WHERE run_key = @run ORDER BY rank_absolute LIMIT 30`],
      keywords: [`SELECT keyword, search_volume, cpc, competition, keyword_difficulty, intent, facet, is_question
               FROM ${t("keywords")} WHERE run_key = @run
               ORDER BY search_volume DESC NULLS LAST, keyword LIMIT 3000`, 3000],
    }),
  },
  famille_a: {
    dataset: "univers_mots_cles", key: "run_id", runPattern: /^[A-Za-z0-9_-]+$/,
    runs: (t) => `SELECT run_id AS id, run_id AS label, collected_at, notions_count, keywords_count, keywords_in_scope
      FROM ${t("runs")} ORDER BY collected_at DESC LIMIT 100`,
    detail: (t) => ({
      run: [`SELECT run_id, collected_at, notions_count, keywords_count, keywords_in_scope, min_volume,
               ads_locations, cost_total, gcs_uri FROM ${t("runs")} WHERE run_id = @run`],
      notions: [`SELECT notion_id, libelle_notion, keywords_found, keywords_strong, search_volume_strong
               FROM ${t("notions")} WHERE run_id = @run ORDER BY search_volume_strong DESC NULLS LAST LIMIT 3000`, 3000],
      intents: [`SELECT IFNULL(intent, 'inconnue') AS intent, COUNT(*) AS keywords, SUM(IFNULL(search_volume, 0)) AS volume
               FROM ${t("keywords")} WHERE run_id = @run AND in_scope GROUP BY intent ORDER BY volume DESC`],
      sources: [`SELECT source, COUNT(*) AS keywords FROM ${t("keywords")}, UNNEST(sources) AS source
               WHERE run_id = @run GROUP BY source ORDER BY keywords DESC`],
      trend: [`SELECT FORMAT_DATE('%Y-%m', month) AS ym, SUM(search_volume) AS volume,
               COUNT(DISTINCT keyword_norm) AS keywords
               FROM ${t("historical_volumes")} WHERE run_id = @run GROUP BY ym ORDER BY ym`, 1000],
      keywords: [`SELECT keyword, search_volume, cpc, keyword_difficulty, intent, in_scope, notion_ids, sources
               FROM ${t("keywords")} WHERE run_id = @run
               ORDER BY search_volume DESC NULLS LAST, keyword LIMIT 3000`, 3000],
    }),
  },
};

export default async function handler(req, res) {
  if (!guard(req, res)) return;
  res.setHeader("Cache-Control", "no-store");
  if (!configured()) return res.status(503).json({ error: "Écran non configuré : ajoutez GCP_SA_KEY dans Vercel." });
  const view = VIEWS[String(req.query?.view || "")];
  if (!view) return res.status(400).json({ error: "Vue inconnue" });
  const wanted = String(req.query?.run || "");
  if (wanted && (wanted.length > 200 || !view.runPattern.test(wanted))) {
    return res.status(400).json({ error: "Identifiant d'exécution invalide" });
  }
  const p = project();
  if (!/^[a-z][a-z0-9-]{4,62}$/.test(p)) return res.status(500).json({ error: "GCP_PROJECT invalide" });
  const t = (table) => `\`${p}.${view.dataset}.${table}\``;

  const cacheKey = `${req.query.view}|${wanted}`;
  const hit = cache.get(cacheKey);
  if (req.query?.refresh !== "1" && hit && Date.now() - hit.at < CACHE_MS) return res.status(200).json(hit.data);

  try {
    const runs = await query(view.runs(t), {}, { maxResults: 100 });
    const run = wanted || runs[0]?.id || null;
    const data = { view: req.query.view, runs, run, generated_at: new Date().toISOString() };
    if (run) {
      const queries = view.detail(t);
      const names = Object.keys(queries);
      const results = await Promise.all(names.map((n) => query(queries[n][0], { run }, { maxResults: queries[n][1] || 500 })));
      names.forEach((n, i) => { data[n] = results[i]; });
      data.run_info = data.run[0] || null;
      delete data.run;
      data.run = run;
    }
    cache.set(cacheKey, { at: Date.now(), data });
    if (cache.size > 50) cache.delete(cache.keys().next().value);
    return res.status(200).json(data);
  } catch (err) {
    return res.status(502).json({ error: err.message });
  }
}
