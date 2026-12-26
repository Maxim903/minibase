// Écran « Données » : contenu d'une analyse mot-clé 360° ou d'une collecte famille A, lu dans BigQuery.
//   GET /api/data?view=keyword_360[&run=<run_key>]
//   GET /api/data?view=famille_a[&run=<run_id>]
//   GET /api/data?view=territoires[&run=<run_id>]   (collecte famille A avec étape A6)
//   GET /api/data?view=radar                        (marchés où des annonceurs paient déjà)
//   GET /api/data?view=opportunites                 (toutes les collectes ; ici et non dans un nouveau fichier,
//                                                     car l'offre Vercel limite le nombre de fonctions)
// Sans run : la plus récente. L'identifiant passe en paramètre de requête BigQuery (@run).
import { guard } from "../lib/auth.js";
import { configured, project, query } from "../lib/bigquery.js";
import { radar, SEUILS, sql as sqlRadar } from "../lib/radar.js";
import { etudes, sqlMots, sqlOffres, sqlPrix } from "../lib/offres.js";
import { sitesParMarche, sqlRuns, sqlSites } from "../lib/sites.js";
import { motsThemes, opportunites, sql as sqlOpportunites } from "../lib/opportunites.js";

const CACHE_MS = 2 * 60_000;
const cache = new Map();

const VIEWS = {
  keyword_360: {
    dataset: "keyword_360", key: "run_key", runPattern: /^[A-Za-z0-9._-]+\/[A-Za-z0-9_-]+$/,
    runs: (t) => `SELECT run_key AS id, seed AS label, IFNULL(secteur, 'Droit') AS secteur, location_code, collected_at, total_keywords, total_search_volume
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
    runs: (t) => `SELECT run_id AS id, run_id AS label, IFNULL(secteur, 'Droit') AS secteur, location_code, collected_at, notions_count, keywords_count, keywords_in_scope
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
  territoires: {
    dataset: "univers_mots_cles", key: "run_id", runPattern: /^[A-Za-z0-9_-]+$/,
    runs: (t) => `SELECT r.run_id AS id, r.run_id AS label, r.collected_at, r.notions_count, g.zones
      FROM ${t("runs")} r
      JOIN (SELECT a.run_id, COUNT(DISTINCT a.location_code) AS zones FROM ${t("ads_volumes")} a
            JOIN ${t("zones_dataforseo", "referentiel")} z USING (location_code)
            WHERE z.zone_type IN ('departement', 'ville') GROUP BY a.run_id) g USING (run_id)
      ORDER BY r.collected_at DESC LIMIT 100`,
    detail: (t) => ({
      run: [`SELECT run_id, collected_at, notions_count, keywords_in_scope, cost_total FROM ${t("runs")} WHERE run_id = @run`],
      territories: [`SELECT type_territoire, code_territoire, ANY_VALUE(territoire) AS territoire,
               SUM(volume_estime) AS volume, ANY_VALUE(population) AS population,
               COUNTIF(volume_estime > 0) AS keywords
               FROM ${t("volumes_territoires")} WHERE run_id = @run
               GROUP BY type_territoire, code_territoire ORDER BY volume DESC`, 2000],
      // 10 mots-clés les plus recherchés par territoire, avec leur indice de spécificité :
      // part du mot-clé dans le territoire / part du mot-clé en France (100 = comme la moyenne).
      top: [`WITH v AS (SELECT * FROM ${t("volumes_territoires")} WHERE run_id = @run),
               nat AS (SELECT keyword_norm, SUM(volume_estime) AS vn FROM v WHERE type_territoire = 'departement' GROUP BY 1),
               nat_total AS (SELECT SUM(vn) AS tn FROM nat),
               terr AS (SELECT type_territoire, code_territoire, SUM(volume_estime) AS tt FROM v GROUP BY 1, 2)
             SELECT v.type_territoire, v.code_territoire, v.keyword, v.volume_estime AS volume,
               ROUND(100 * SAFE_DIVIDE(SAFE_DIVIDE(v.volume_estime, terr.tt), SAFE_DIVIDE(nat.vn, nat_total.tn))) AS indice
             FROM v JOIN terr USING (type_territoire, code_territoire) LEFT JOIN nat USING (keyword_norm) CROSS JOIN nat_total
             WHERE v.volume_estime > 0
             QUALIFY ROW_NUMBER() OVER (PARTITION BY v.type_territoire, v.code_territoire ORDER BY v.volume_estime DESC) <= 10`, 10000],
    }),
  },
};

const LIGNES_MAX = 15000;
let opp = { at: 0, data: null };
async function vueOpportunites(req, res) {
  if (req.query?.refresh !== "1" && opp.data && Date.now() - opp.at < 10 * 60_000) return res.status(200).json(opp.data);
  const p = project();
  if (!/^[a-z][a-z0-9-]{4,62}$/.test(p)) return res.status(500).json({ error: "GCP_PROJECT invalide" });
  const t = (table, dataset = "univers_mots_cles") => `\`${p}.${dataset}.${table}\``;
  try {
    const [lignes, [totaux]] = await Promise.all([
      query(sqlOpportunites(t), { themes: motsThemes() }, { maxResults: LIGNES_MAX }),
      query(`SELECT COUNT(DISTINCT keyword_norm) AS mots, COUNT(DISTINCT id) AS collectes, MAX(d) AS derniere FROM (
        SELECT keyword_norm, run_id AS id, collected_at AS d FROM ${t("keywords")}
        UNION ALL SELECT keyword_norm, run_key, collected_at FROM ${t("keywords", "keyword_360")})`),
    ]);
    const data = { ...opportunites(lignes), totaux, lus: lignes.length, tronque: lignes.length >= LIGNES_MAX, generated_at: new Date().toISOString() };
    opp = { at: Date.now(), data };
    return res.status(200).json(data);
  } catch (err) {
    return res.status(502).json({ error: err.message });
  }
}

/** Radar des marchés : ses deux tables n'existent qu'après la première recherche payante ; sans elles, seules les collectes sont lues. */
let rad = { at: 0, data: null };
const absente = (err) => /not found: table[^]*\bradar(_sites|_offres)?(_runs|_mots|_prix)?\b/i.test(err.message);
async function vueRadar(req, res) {
  if (req.query?.refresh !== "1" && rad.data && Date.now() - rad.at < 10 * 60_000) return res.status(200).json(rad.data);
  const p = project();
  if (!/^[a-z][a-z0-9-]{4,62}$/.test(p)) return res.status(500).json({ error: "GCP_PROJECT invalide" });
  const t = (table, dataset = "univers_mots_cles") => `\`${p}.${dataset}.${table}\``;
  const lire = (avecRadar) => query(sqlRadar(t, avecRadar), SEUILS, { maxResults: LIGNES_MAX });
  try {
    const vide = (err) => { if (absente(err)) return []; throw err; };
    const [lignes, dernieres, sites, runsSites, offres, mots, prix] = await Promise.all([
      lire(true).catch((err) => { if (absente(err)) return lire(false); throw err; }),
      query(`SELECT run_key, collected_at, location_code, gardees, disponibles, cout FROM ${t("radar_runs")}
        QUALIFY ROW_NUMBER() OVER (PARTITION BY location_code ORDER BY collected_at DESC) = 1`)
        .catch(vide),
      query(sqlSites(t), {}, { maxResults: LIGNES_MAX }).catch(vide),
      query(sqlRuns(t), {}, { maxResults: 500 }).catch(vide),
      query(sqlOffres(t), {}, { maxResults: 1000 }).catch(vide),
      query(sqlMots(t), {}, { maxResults: LIGNES_MAX }).catch(vide),
      query(sqlPrix(t), {}, { maxResults: LIGNES_MAX }).catch(vide),
    ]);
    const data = { ...radar(lignes), tronque: lignes.length >= LIGNES_MAX, dernieres, sites: sitesParMarche(sites, runsSites), offres: etudes(offres, mots, prix), generated_at: new Date().toISOString() };
    rad = { at: Date.now(), data };
    return res.status(200).json(data);
  } catch (err) {
    return res.status(502).json({ error: err.message });
  }
}

export default async function handler(req, res) {
  if (!guard(req, res)) return;
  res.setHeader("Cache-Control", "no-store");
  if (!configured()) return res.status(503).json({ error: "Écran non configuré : ajoutez GCP_SA_KEY dans Vercel." });
  if (req.query?.view === "opportunites") return vueOpportunites(req, res);
  if (req.query?.view === "radar") return vueRadar(req, res);
  const view = VIEWS[String(req.query?.view || "")];
  if (!view) return res.status(400).json({ error: "Vue inconnue" });
  const wanted = String(req.query?.run || "");
  if (wanted && (wanted.length > 200 || !view.runPattern.test(wanted))) {
    return res.status(400).json({ error: "Identifiant d'exécution invalide" });
  }
  const p = project();
  if (!/^[a-z][a-z0-9-]{4,62}$/.test(p)) return res.status(500).json({ error: "GCP_PROJECT invalide" });
  const t = (table, dataset = view.dataset) => `\`${p}.${dataset}.${table}\``;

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
