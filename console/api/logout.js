import { closeSession } from "../lib/auth.js";

export default function handler(req, res) {
  if (req.method !== "POST") return res.status(405).json({ error: "POST attendu" });
  closeSession(res);
  return res.status(200).json({ ok: true });
}
