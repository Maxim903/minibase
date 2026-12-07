import { guard } from "../lib/auth.js";
import { listRuns } from "../lib/github.js";

export default async function handler(req, res) {
  if (!guard(req, res)) return;
  res.setHeader("Cache-Control", "no-store");
  try {
    return res.status(200).json({ runs: await listRuns() });
  } catch (err) {
    return res.status(502).json({ error: err.message });
  }
}
