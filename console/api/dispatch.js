import { guard } from "../lib/auth.js";
import { describe, validate } from "../lib/actions.js";
import { dispatch } from "../lib/github.js";

export default async function handler(req, res) {
  if (!guard(req, res, { method: "POST" })) return;
  const { action, params } = req.body || {};
  let clean;
  try {
    clean = validate(action, params || {});
  } catch (err) {
    return res.status(400).json({ error: err.message });
  }
  const label = describe(action, clean);
  try {
    await dispatch(action, clean, label);
  } catch (err) {
    return res.status(502).json({ error: err.message });
  }
  return res.status(202).json({ ok: true, action, label });
}
