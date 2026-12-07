import { isAuthenticated } from "../lib/auth.js";
import { ACTIONS } from "../lib/actions.js";

export default function handler(req, res) {
  res.setHeader("Cache-Control", "no-store");
  let authenticated = false;
  try {
    authenticated = isAuthenticated(req);
  } catch (err) {
    return res.status(500).json({ error: `Console mal configurée : ${err.message}` });
  }
  if (!authenticated) return res.status(200).json({ authenticated: false });
  return res.status(200).json({
    authenticated: true,
    repo: process.env.GITHUB_REPO || null,
    ref: process.env.GITHUB_REF || "main",
    actions: ACTIONS,
  });
}
