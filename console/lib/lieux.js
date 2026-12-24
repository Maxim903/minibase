// Pays et villes référencés par DataForSEO (fichiers écrits par lieux.py dans le bucket).
// Servi par api/rapports.js : l'offre gratuite de Vercel n'accepte que 12 fonctions, il n'y en a pas une de plus ici.
//   GET /api/rapports?lieux=pays    tous les pays : code, services, langues, nombre de villes
//   GET /api/rapports?lieux=FR      tous les lieux d'un pays, avec leurs codes
import { readBytes } from "./storage.js";

/** À appeler après le contrôle de la session. */
export async function envoyerLieux(res, choix) {
  if (choix !== "pays" && !/^[A-Z]{2}$/.test(String(choix))) return res.status(400).json({ error: "Code de pays invalide" });
  const octets = await readBytes(`referentiels/lieux/${choix}.json`);
  if (!octets) {
    return res.status(404).json({ error: choix !== "pays" ? "Pays absent de la liste DataForSEO"
      : "La liste n'est pas encore chargée : lancez « Pays et villes DataForSEO » dans « Lancer et suivre »." });
  }
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "private, max-age=3600"); // la liste change une ou deux fois par an
  res.statusCode = 200;
  return res.end(octets);
}
