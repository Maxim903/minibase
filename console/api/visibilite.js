// Onglet « Visibilité » : études Vantedge (dataset vantedge_etudes, UE), relevées par releves_visibilite.py.
//   GET  /api/visibilite[?etude=<id>]              synthèse d'une étude (sans identifiant : la plus récente)
//   GET  /api/visibilite?etude=<id>&requete=<id>   une recherche : réponses de l'IA, sites cités, résultats Google
//   POST /api/visibilite {op: "classer", site, famille}   famille d'un site, vérifiée ce jour
//   POST /api/visibilite {op: "annuler", site, famille}   retour à la famille d'avant (ou vide), non vérifiée
// Seuls les relevés valables comptent. Toutes les valeurs passent en paramètres de requête BigQuery.
import { guard } from "../lib/auth.js";
import { configured, execute, project, query } from "../lib/bigquery.js";

const DATASET = () => process.env.VANTEDGE_DATASET || "vantedge_etudes";
const LOCATION = () => process.env.VANTEDGE_LOCATION || "EU";
export const FAMILLES = ["cabinet", "professionnel", "annuaire", "site public", "média", "autre"];
const ETUDE = /^[a-z0-9][a-z0-9-]{1,59}$/;
const REQUETE = /^[0-9a-f]{12}$/;
const SITE = /^[^\s/'"`<>]{1,253}$/;

const synthese = (t) => ({
  passages: [`SELECT passage_id, ANY_VALUE(phase) AS phase, MIN(releve_le) AS debut, COUNT(*) AS releves,
      COUNTIF(valable) AS valables, SUM(cout) AS cout
      FROM ${t("releves")} WHERE etude_id = @etude GROUP BY passage_id ORDER BY debut`],
  recherches: [`SELECT q.requete_id, q.ordre, q.texte, q.theme, q.validee_le,
      COUNTIF(v.valable AND v.type_releve = 'google') AS google_releves,
      COUNTIF(v.ia_presente AND v.type_releve = 'google') AS google_ia,
      COUNTIF(v.valable AND v.type_releve = 'mode_ia') AS mode_releves,
      COUNTIF(v.ia_presente AND v.type_releve = 'mode_ia') AS mode_ia
      FROM ${t("requetes")} q
      LEFT JOIN ${t("releves")} v ON v.etude_id = q.etude_id AND v.requete_id = q.requete_id
      WHERE q.etude_id = @etude GROUP BY 1, 2, 3, 4, 5 ORDER BY q.ordre`, 1000],
  // Une ligne par site : recherches où il est dans les dix premiers résultats, recherches où l'IA le cite.
  sites: [`WITH v AS (SELECT releve_id, requete_id FROM ${t("releves")} WHERE etude_id = @etude AND valable),
      g AS (SELECT r.site, COUNT(*) AS places, COUNT(DISTINCT v.requete_id) AS recherches_google, MIN(r.rank_group) AS meilleur_rang
            FROM ${t("resultats")} r JOIN v USING (releve_id)
            WHERE r.type = 'organic' AND r.rank_group <= 10 AND r.site IS NOT NULL GROUP BY r.site),
      c AS (SELECT s.site, COUNT(*) AS citations, COUNT(DISTINCT v.requete_id) AS recherches_ia
            FROM ${t("sources_ia")} s JOIN v USING (releve_id) GROUP BY s.site)
      SELECT site, f.famille, f.verifie_le, IFNULL(g.places, 0) AS places, IFNULL(g.recherches_google, 0) AS recherches_google,
        g.meilleur_rang, IFNULL(c.citations, 0) AS citations, IFNULL(c.recherches_ia, 0) AS recherches_ia
      FROM g FULL OUTER JOIN c USING (site) LEFT JOIN ${t("sites")} f USING (site)
      ORDER BY recherches_ia DESC, recherches_google DESC, site`, 5000],
});

const recherche = (t) => ({
  reponses: [`SELECT v.passage_id, v.releve_le, v.type_releve, v.appareil, v.ia_presente, a.texte, a.nb_sources
      FROM ${t("releves")} v LEFT JOIN ${t("reponses_ia")} a USING (releve_id)
      WHERE v.etude_id = @etude AND v.requete_id = @requete AND v.valable
      ORDER BY v.passage_id DESC, v.type_releve, v.appareil DESC`],
  citations: [`SELECT origine, appareil, site, famille, cite_dans, releves, meilleur_ordre, phase
      FROM ${t("citations")} WHERE etude_id = @etude AND requete_id = @requete
      ORDER BY cite_dans / releves DESC, meilleur_ordre, site`, 1000],
  resultats: [`SELECT v.passage_id, v.appareil, r.type, r.rank_group, r.rank_absolute, r.site, r.url, r.titre, r.question, f.famille
      FROM ${t("resultats")} r JOIN ${t("releves")} v USING (releve_id) LEFT JOIN ${t("sites")} f ON f.site = r.site
      WHERE v.etude_id = @etude AND v.requete_id = @requete AND v.valable
      ORDER BY v.passage_id DESC, v.appareil DESC, r.rank_absolute, r.rank_group`, 2000],
});

async function all(queries, params) {
  const names = Object.keys(queries);
  const rows = await Promise.all(names.map((n) =>
    query(queries[n][0], params, { maxResults: queries[n][1] || 500, location: LOCATION() })));
  return Object.fromEntries(names.map((n, i) => [n, rows[i]]));
}

export default async function handler(req, res) {
  if (!guard(req, res, { method: req.method === "POST" ? "POST" : "GET" })) return;
  res.setHeader("Cache-Control", "no-store");
  if (!configured()) return res.status(503).json({ error: "Onglet non configuré : ajoutez GCP_SA_KEY dans Vercel." });
  const p = project();
  if (!/^[a-z][a-z0-9-]{4,62}$/.test(p) || !/^\w+$/.test(DATASET())) return res.status(500).json({ error: "Configuration invalide" });
  const t = (table) => `\`${p}.${DATASET()}.${table}\``;

  try {
    if (req.method === "POST") return await classer(req, res, t);
    const etude = String(req.query?.etude || "");
    const requete = String(req.query?.requete || "");
    if ((etude && !ETUDE.test(etude)) || (requete && (!etude || !REQUETE.test(requete)))) {
      return res.status(400).json({ error: "Identifiant invalide" });
    }
    if (requete) return res.status(200).json(await all(recherche(t), { etude, requete }));
    const etudes = await query(`SELECT e.etude_id, IFNULL(e.secteur, 'Droit') AS secteur, e.langue, e.domaine, e.offre, e.location_code, e.appareils, e.nb_requetes, e.creee_le
        FROM ${t("etudes")} e ORDER BY e.creee_le DESC`, {}, { maxResults: 500, location: LOCATION() });
    const id = etude || etudes[0]?.etude_id || null;
    const data = { etudes, etude: id, familles: FAMILLES, generated_at: new Date().toISOString() };
    if (id) Object.assign(data, await all(synthese(t), { etude: id }));
    return res.status(200).json(data);
  } catch (err) {
    return res.status(502).json({ error: err.message });
  }
}

async function classer(req, res, t) {
  const { op, site, famille } = req.body || {};
  if (op !== "classer" && op !== "annuler") return res.status(400).json({ error: "Opération inconnue" });
  if (typeof site !== "string" || !SITE.test(site)) return res.status(400).json({ error: "Site invalide" });
  if (!FAMILLES.includes(famille) && !(op === "annuler" && famille === "")) return res.status(400).json({ error: "Famille inconnue" });
  const changed = await execute(`UPDATE ${t("sites")} SET famille = NULLIF(@famille, ''),
      verifie_le = IF(@verifie, CURRENT_DATE('Europe/Paris'), NULL)
      WHERE site = @site`, { site, famille, verifie: op === "classer" }, { location: LOCATION() });
  if (!changed) return res.status(404).json({ error: `Site introuvable : ${site}` });
  return res.status(200).json({ ok: true, message: `${site} : ${famille || "à classer"}` });
}
