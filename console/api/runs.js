import { guard } from "../lib/auth.js";
import { configured } from "../lib/bigquery.js";
import { listRuns } from "../lib/github.js";
import { readJson } from "../lib/storage.js";

// Avancement déposé par run_action.py dans le bucket pendant l'exécution (absent sinon).
async function withProgress(runs) {
  if (!configured()) return runs;
  await Promise.all(runs.filter((r) => r.status === "in_progress" && /^\d+$/.test(String(r.id))).map(async (r) => {
    try {
      r.progress = await readJson(`_console/progress/${r.id}.json`);
    } catch {
      r.progress = null; // l'avancement n'empêche jamais d'afficher le registre
    }
  }));
  return runs;
}

export default async function handler(req, res) {
  if (!guard(req, res)) return;
  res.setHeader("Cache-Control", "no-store");
  try {
    return res.status(200).json({ runs: await withProgress(await listRuns()) });
  } catch (err) {
    return res.status(502).json({ error: err.message });
  }
}
