// Session par cookie signé (HMAC) : pas de base de données, pas de dépendance.
import { createHash, createHmac, timingSafeEqual } from "node:crypto";

const COOKIE = "console_session";
const TTL_SECONDS = 12 * 3600;

function secret() {
  const s = process.env.SESSION_SECRET;
  if (!s || s.length < 32) throw new Error("SESSION_SECRET manquant ou trop court (32 caractères minimum)");
  return s;
}

const sign = (value) => createHmac("sha256", secret()).update(value).digest("base64url");
const digest = (value) => createHash("sha256").update(String(value)).digest();

export function passwordMatches(candidate) {
  const expected = process.env.ADMIN_PASSWORD;
  if (!expected) throw new Error("ADMIN_PASSWORD manquant");
  return timingSafeEqual(digest(candidate), digest(expected));
}

function cookies(req) {
  return Object.fromEntries(
    (req.headers.cookie || "").split(";").map((c) => c.trim().split("=")).filter((kv) => kv.length === 2)
  );
}

export function isAuthenticated(req) {
  const raw = cookies(req)[COOKIE];
  if (!raw) return false;
  const [expires, mac] = raw.split(".");
  if (!expires || !mac || Number(expires) < Date.now() / 1000) return false;
  const good = Buffer.from(sign(expires));
  const given = Buffer.from(mac);
  return good.length === given.length && timingSafeEqual(good, given);
}

export function openSession(res) {
  const expires = String(Math.floor(Date.now() / 1000) + TTL_SECONDS);
  res.setHeader("Set-Cookie",
    `${COOKIE}=${expires}.${sign(expires)}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=${TTL_SECONDS}`);
}

export function closeSession(res) {
  res.setHeader("Set-Cookie", `${COOKIE}=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0`);
}

// Garde commune des routes protégées. Les requêtes qui modifient quelque chose doivent être en JSON :
// avec SameSite=Strict, cela ferme la porte aux formulaires d'un autre site.
export function guard(req, res, { method = "GET" } = {}) {
  if (req.method !== method) {
    res.status(405).json({ error: `Méthode ${req.method} non autorisée` });
    return false;
  }
  if (method !== "GET" && !(req.headers["content-type"] || "").startsWith("application/json")) {
    res.status(415).json({ error: "Requête JSON attendue" });
    return false;
  }
  if (!isAuthenticated(req)) {
    res.status(401).json({ error: "Session expirée : reconnectez-vous." });
    return false;
  }
  return true;
}
