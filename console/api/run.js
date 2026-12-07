import { guard } from "../lib/auth.js";
import { runDetail } from "../lib/github.js";

export default async function handler(req, res) {
  if (!guard(req, res)) return;
  const id = String(req.query?.id || "");
  if (!/^\d{1,20}$/.test(id)) return res.status(400).json({ error: "Identifiant d'exécution invalide" });
  res.setHeader("Cache-Control", "no-store");
  try {
    return res.status(200).json(await runDetail(id));
  } catch (err) {
    return res.status(502).json({ error: err.message });
  }
}
