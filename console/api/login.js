import { openSession, passwordMatches } from "../lib/auth.js";

export default async function handler(req, res) {
  if (req.method !== "POST") return res.status(405).json({ error: "POST attendu" });
  const password = typeof req.body?.password === "string" ? req.body.password : "";
  try {
    if (!passwordMatches(password)) {
      await new Promise((r) => setTimeout(r, 800)); // ralentit les essais en série
      return res.status(401).json({ error: "Mot de passe incorrect." });
    }
    openSession(res);
    return res.status(200).json({ ok: true });
  } catch (err) {
    return res.status(500).json({ error: `Console mal configurée : ${err.message}` });
  }
}
