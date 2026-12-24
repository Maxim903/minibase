// Pays et villes référencés par DataForSEO (fichiers écrits par lieux.py dans le bucket).
//   GET /api/lieux            tous les pays : code, services, langues, nombre de villes
//   GET /api/lieux?pays=FR    tous les lieux d'un pays, avec leurs codes
import { guard } from "../lib/auth.js";
import { configured } from "../lib/bigquery.js";
import { readBytes } from "../lib/storage.js";

export default async function handler(req, res) {
  if (!guard(req, res)) return;
  res.setHeader("Cache-Control", "no-store");
  if (!configured()) return res.status(503).json({ error: "La lecture de Google Cloud n'est pas configurée (GCP_SA_KEY)." });
  const pays = req.query?.pays;
  if (pays !== undefined && !/^[A-Z]{2}$/.test(String(pays))) return res.status(400).json({ error: "Code de pays invalide" });
  try {
    const octets = await readBytes(`referentiels/lieux/${pays ?? "pays"}.json`);
    if (!octets) {
      return res.status(404).json({ error: pays ? "Pays absent de la liste DataForSEO"
        : "La liste n'est pas encore chargée : lancez « Pays et villes DataForSEO » dans « Lancer et suivre »." });
    }
    res.setHeader("Content-Type", "application/json; charset=utf-8");
    res.setHeader("Cache-Control", "private, max-age=3600"); // la liste change une ou deux fois par an
    res.statusCode = 200;
    return res.end(octets);
  } catch (err) {
    return res.status(502).json({ error: err.message });
  }
}
