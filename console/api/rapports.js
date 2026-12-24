// Rapports fabriqués par rapport_theme.py : liste, et téléchargement d'un fichier Word ou PDF.
// Le bucket reste privé : le fichier passe par cette fonction, après contrôle de la session.
import { guard } from "../lib/auth.js";
import { configured } from "../lib/bigquery.js";
import { envoyerLieux } from "../lib/lieux.js";
import { list, readBytes, readJson } from "../lib/storage.js";

const FICHE = /^rapports\/([a-z0-9-]{1,60})\/(\d{8}-\d{6})\/rapport\.json$/;
const FICHIER = /^([a-z0-9-]{1,60})\/(\d{8}-\d{6})\/(Vantedge-[A-Za-z0-9-]{1,90}\.(docx|pdf))$/;
const TYPES = { docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", pdf: "application/pdf" };
const MAX = 40;
const VERCEL_MAX = 4.4e6; // une fonction Vercel ne peut pas renvoyer plus de 4,5 Mo

async function lister() {
  const { items, truncated } = await list("rapports/");
  const fiches = items.map((i) => [i.name, i.name.match(FICHE)]).filter(([, m]) => m)
    .sort((a, b) => b[1][2].localeCompare(a[1][2]));
  const rapports = await Promise.all(fiches.slice(0, MAX).map(async ([nom, m]) => {
    const r = await readJson(nom);
    if (!r) return null;
    const dossier = `${m[1]}/${m[2]}`;
    const fichiers = (Array.isArray(r.fichiers) ? r.fichiers : []).map((f) => `${dossier}/${f}`).filter((f) => FICHIER.test(f))
      .map((f) => ({ chemin: f, type: f.split(".").pop(), taille: items.find((i) => i.name === `rapports/${f}`)?.size ?? null }));
    return { ...r, id: m[2], theme: m[1], fichiers };
  }));
  return { rapports: rapports.filter(Boolean), total: fiches.length, truncated };
}

export default async function handler(req, res) {
  if (!guard(req, res)) return;
  res.setHeader("Cache-Control", "no-store");
  if (!configured()) return res.status(503).json({ error: "La lecture de Google Cloud n'est pas configurée (GCP_SA_KEY)." });
  const chemin = req.query?.fichier;
  try {
    if (req.query?.lieux !== undefined) return await envoyerLieux(res, req.query.lieux);
    if (chemin === undefined) return res.status(200).json(await lister());
    const m = typeof chemin === "string" && chemin.match(FICHIER);
    if (!m) return res.status(400).json({ error: "Fichier invalide" });
    const octets = await readBytes(`rapports/${chemin}`);
    if (!octets) return res.status(404).json({ error: "Ce rapport n'existe plus" });
    if (octets.length > VERCEL_MAX) return res.status(413).json({ error: "Fichier trop lourd : ouvrez-le depuis le bucket." });
    res.setHeader("Content-Type", TYPES[m[4]]);
    res.setHeader("Content-Disposition", `attachment; filename="${m[3].replace(/\.(\w+)$/, `-${m[2].slice(0, 8)}.$1`)}"`);
    res.statusCode = 200;
    return res.end(octets);
  } catch (err) {
    return res.status(502).json({ error: err.message });
  }
}
