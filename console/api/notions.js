// Référentiel des notions à collecter : table BigQuery referentiel.notions, saisie dans l'onglet « Notions ».
//   GET  /api/notions                         toutes les notions + dernière demande mesurée (famille A)
//   POST /api/notions {op: "create", notion}  ajout d'une notion
//   POST /api/notions {op: "bulk", lignes, secteur, categorie, actif}  ajout en lot (une notion par ligne)
//   POST /api/notions {op: "update", id, notion}
//   POST /api/notions {op: "set_actif", ids, actif}
//   POST /api/notions {op: "delete", ids}
// Toutes les valeurs passent en paramètres de requête BigQuery.
import { createHash } from "node:crypto";
import { guard } from "../lib/auth.js";
import { configured, execute, project, query } from "../lib/bigquery.js";

const DATASET = () => process.env.NOTIONS_DATASET || "referentiel";
const LIMITS = { libelle: 150, requete: 80, secteur: 60, categorie: 60, description: 1000, bulk: 300 };

class Invalid extends Error {}

function text(value, label, max, { required = false } = {}) {
  const v = String(value ?? "").replace(/\s+/g, " ").trim();
  if (required && !v) throw new Invalid(`${label} : obligatoire`);
  if (v.length > max) throw new Invalid(`${label} : ${max} caractères au plus`);
  if (/[\u0000-\u001f\u007f]/.test(v)) throw new Invalid(`${label} : caractères de contrôle interdits`);
  return v;
}

export function slug(label) {
  const latin = label.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase()
    .replace(/['’]/g, " ").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80).replace(/-+$/, "");
  // Autres alphabets (arabe, cyrillique, japonais…) : identifiant tiré du libellé lui-même.
  const texte = label.normalize("NFKC").toLowerCase().trim();
  if (/[^\p{Script=Latin}\p{Script=Common}\p{Script=Inherited}]/u.test(texte)) return `n-${createHash("sha1").update(texte).digest("hex").slice(0, 16)}`;
  return latin;
}

// Ce qui part chez DataForSEO : la requête, sinon le libellé sans parenthèses (même règle que univers_mots_cles.py).
export function seedOf(n) {
  return (n.requete || n.libelle.replace(/\([^)]*\)/g, " ")).replace(/\s+/g, " ").trim();
}

function notion(input) {
  const n = {
    libelle: text(input?.libelle, "Libellé", LIMITS.libelle, { required: true }),
    requete: text(input?.requete, "Requête DataForSEO", LIMITS.requete),
    secteur: text(input?.secteur, "Secteur", LIMITS.secteur) || "Droit",
    categorie: text(input?.categorie, "Catégorie", LIMITS.categorie),
    description: text(input?.description, "Description", LIMITS.description),
    actif: input?.actif !== false,
  };
  if (/[<>*_[\]·]/.test(n.secteur) || !/\p{L}{3}/u.test(n.secteur)) throw new Invalid("Secteur : au moins trois lettres, sans signe spécial");
  const seed = seedOf(n);
  if (seed.length > 80 || seed.split(" ").length > 10) {
    throw new Invalid(`« ${n.libelle} » : le texte envoyé à DataForSEO doit faire au plus 80 caractères et 10 mots. `
      + "Renseignez une requête plus courte, telle qu'un internaute la taperait.");
  }
  if (!slug(n.libelle)) throw new Invalid(`« ${n.libelle} » : le libellé doit contenir au moins une lettre ou un chiffre`);
  return n;
}

function ids(value) {
  if (!Array.isArray(value) || !value.length || value.length > 500) throw new Invalid("Sélection invalide");
  return value.map((id) => {
    const v = String(id);
    if (!/^[a-z0-9-]{1,80}$/.test(v)) throw new Invalid("Identifiant de notion invalide");
    return v;
  });
}

export default async function handler(req, res) {
  if (!guard(req, res, { method: req.method === "POST" ? "POST" : "GET" })) return;
  res.setHeader("Cache-Control", "no-store");
  if (!configured()) return res.status(503).json({ error: "Onglet non configuré : ajoutez GCP_SA_KEY dans Vercel." });
  const p = project();
  if (!/^[a-z][a-z0-9-]{4,62}$/.test(p) || !/^\w+$/.test(DATASET())) return res.status(500).json({ error: "Configuration invalide" });
  const T = `\`${p}.${DATASET()}.notions\``;

  try {
    if (req.method === "GET") return res.status(200).json(await list(p, T));
    const body = req.body || {};
    switch (body.op) {
      case "create": {
        const n = notion(body.notion);
        const added = await insert(T, [n]);
        if (!added) throw new Invalid(`« ${n.libelle} » existe déjà dans le référentiel`);
        return res.status(201).json({ ok: true, message: `Notion ajoutée : ${n.libelle}` });
      }
      case "bulk": {
        const lines = String(body.lignes || "").split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
        if (!lines.length) throw new Invalid("Aucune ligne à ajouter");
        if (lines.length > LIMITS.bulk) throw new Invalid(`${LIMITS.bulk} lignes au plus par envoi`);
        const seen = new Set();
        const list = [];
        for (const line of lines) {
          const [libelle, requete = ""] = line.split(/\s*;\s*/);
          const n = notion({ libelle, requete, secteur: body.secteur, categorie: body.categorie, actif: body.actif });
          if (seen.has(slug(n.libelle))) continue;
          seen.add(slug(n.libelle));
          list.push(n);
        }
        const added = await insert(T, list);
        const skipped = list.length - added + (lines.length - list.length);
        return res.status(201).json({ ok: true, message: `${added} notion(s) ajoutée(s)`
          + (skipped ? `, ${skipped} ignorée(s) car déjà présente(s) ou en double` : "") });
      }
      case "update": {
        const [id] = ids([body.id]);
        const n = notion(body.notion);
        const changed = await execute(`UPDATE ${T} SET libelle_notion = @libelle, requete = NULLIF(@requete, ''),
            secteur = @secteur, categorie = NULLIF(@categorie, ''), description = NULLIF(@description, ''), actif = @actif,
            updated_at = CURRENT_TIMESTAMP() WHERE id_notion = @id`, { ...n, id });
        if (!changed) throw new Invalid("Notion introuvable (supprimée entre-temps ?)");
        return res.status(200).json({ ok: true, message: `Notion modifiée : ${n.libelle}` });
      }
      case "set_actif": {
        const list = ids(body.ids);
        const changed = await execute(`UPDATE ${T} SET actif = @actif, updated_at = CURRENT_TIMESTAMP()
            WHERE id_notion IN UNNEST(@ids)`, { ids: list, actif: body.actif === true });
        return res.status(200).json({ ok: true, message: `${changed} notion(s) ${body.actif === true ? "activée(s)" : "désactivée(s)"}` });
      }
      case "delete": {
        const list = ids(body.ids);
        const removed = await execute(`DELETE FROM ${T} WHERE id_notion IN UNNEST(@ids)`, { ids: list });
        return res.status(200).json({ ok: true, message: `${removed} notion(s) supprimée(s)` });
      }
      default:
        throw new Invalid("Opération inconnue");
    }
  } catch (err) {
    return res.status(err instanceof Invalid ? 400 : 502).json({ error: err.message });
  }
}

// Ajout sans doublon (même identifiant) : renvoie le nombre de notions réellement ajoutées.
function insert(T, list) {
  return execute(`INSERT INTO ${T} (id_notion, libelle_notion, requete, secteur, categorie, description, actif, created_at, updated_at)
    SELECT id, @libelles[OFFSET(i)], NULLIF(@requetes[OFFSET(i)], ''), @secteurs[OFFSET(i)], NULLIF(@categories[OFFSET(i)], ''),
           NULLIF(@descriptions[OFFSET(i)], ''), @actifs[OFFSET(i)] = 'true', CURRENT_TIMESTAMP(), CURRENT_TIMESTAMP()
    FROM UNNEST(@ids) AS id WITH OFFSET i
    WHERE id NOT IN (SELECT id_notion FROM ${T})`, {
    ids: list.map((n) => slug(n.libelle)), libelles: list.map((n) => n.libelle), requetes: list.map((n) => n.requete),
    secteurs: list.map((n) => n.secteur), categories: list.map((n) => n.categorie), descriptions: list.map((n) => n.description),
    actifs: list.map((n) => String(n.actif)),
  });
}

async function list(p, T) {
  const rows = await query(`
    WITH derniere AS (
      SELECT notion_id, ARRAY_AGG(STRUCT(run_id, collected_at, keywords_strong, search_volume_strong)
                                  ORDER BY collected_at DESC LIMIT 1)[OFFSET(0)] AS d
      FROM \`${p}.univers_mots_cles.notions\` GROUP BY notion_id)
    SELECT n.id_notion, n.libelle_notion, n.requete, IFNULL(n.secteur, 'Droit') AS secteur, n.categorie, n.description, n.actif, n.created_at, n.updated_at,
           d.d.run_id AS last_run, d.d.collected_at AS last_collected_at,
           d.d.keywords_strong, d.d.search_volume_strong
    FROM ${T} n LEFT JOIN derniere d ON d.notion_id = n.id_notion
    ORDER BY LOWER(IFNULL(n.categorie, '~')), LOWER(n.libelle_notion)`, {}, { maxResults: 5000 });
  return {
    table: `${p}.${DATASET()}.notions`,
    generated_at: new Date().toISOString(),
    notions: rows.map((r) => ({ ...r, seed: seedOf({ requete: r.requete, libelle: r.libelle_notion }) })),
  };
}
