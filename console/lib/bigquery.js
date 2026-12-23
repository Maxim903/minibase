// Requêtes BigQuery en lecture pour le tableau de bord, sans dépendance :
// jeton OAuth obtenu en signant un JWT avec la clé du compte de service (RS256), puis API REST jobs.query.
//
// Variables d'environnement (Vercel) :
//   GCP_SA_KEY    clé JSON du compte de service, brute ou encodée en base64 (recommandé : base64)
//   GCP_PROJECT   projet facturé pour les requêtes (défaut : celui de la clé)
//   BQ_LOCATION   région des datasets (défaut : US)
import { createSign } from "node:crypto";

let cachedKey = null;
let cachedToken = { value: null, exp: 0 };

export function configured() {
  return Boolean(process.env.GCP_SA_KEY);
}

function serviceAccount() {
  if (cachedKey) return cachedKey;
  const raw = (process.env.GCP_SA_KEY || "").trim();
  if (!raw) throw new Error("GCP_SA_KEY manquant dans les variables Vercel");
  let key;
  try {
    key = JSON.parse(raw.startsWith("{") ? raw : Buffer.from(raw, "base64").toString("utf8"));
  } catch {
    throw new Error("GCP_SA_KEY illisible : collez la clé encodée en base64, sur une seule ligne");
  }
  if (!key.client_email || !key.private_key) throw new Error("GCP_SA_KEY : ce n'est pas une clé de compte de service");
  cachedKey = key;
  return key;
}

export function project() {
  return process.env.GCP_PROJECT || serviceAccount().project_id;
}

const b64url = (obj) => Buffer.from(JSON.stringify(obj)).toString("base64url");

// Un seul jeton pour BigQuery et la lecture du bucket ; les droits réels viennent des rôles IAM.
const SCOPES = "https://www.googleapis.com/auth/bigquery https://www.googleapis.com/auth/devstorage.read_only";

let pendingToken = null;
export function accessToken() {
  const now = Math.floor(Date.now() / 1000);
  if (cachedToken.value && cachedToken.exp - 60 > now) return Promise.resolve(cachedToken.value);
  // Requêtes parallèles : un seul échange de jeton.
  pendingToken ??= fetchToken(now).finally(() => { pendingToken = null; });
  return pendingToken;
}

async function fetchToken(now) {
  const key = serviceAccount();
  const aud = key.token_uri || "https://oauth2.googleapis.com/token";
  const unsigned = `${b64url({ alg: "RS256", typ: "JWT" })}.${b64url({
    iss: key.client_email, scope: SCOPES, aud, iat: now, exp: now + 3600,
  })}`;
  const signature = createSign("RSA-SHA256").update(unsigned).sign(key.private_key, "base64url");
  const res = await fetch(aud, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer", assertion: `${unsigned}.${signature}`,
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(`Google a refusé la clé GCP_SA_KEY (${data.error_description || data.error || res.status})`);
  cachedToken = { value: data.access_token, exp: now + (data.expires_in || 3600) };
  return cachedToken.value;
}

function convert(value, field) {
  if (value === null || value === undefined) return null;
  if (field.mode === "REPEATED") return value.map((v) => convert(v.v, { ...field, mode: "NULLABLE" }));
  switch (field.type) {
    case "INTEGER": case "INT64": case "FLOAT": case "FLOAT64": case "NUMERIC": return Number(value);
    case "BOOLEAN": case "BOOL": return value === "true";
    case "TIMESTAMP": return new Date(Number(value) * 1000).toISOString();
    default: return value;
  }
}

async function rest(path) {
  const api = (process.env.BIGQUERY_API || "https://bigquery.googleapis.com").replace(/\/$/, "");
  const res = await fetch(`${api}/bigquery/v2/projects/${project()}${path}`, {
    headers: { Authorization: `Bearer ${await accessToken()}` },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(`BigQuery : ${data.error?.message || `erreur ${res.status}`}`);
  return data;
}

export function dataset(name) {
  return rest(`/datasets/${encodeURIComponent(name)}`);
}

// Paramètres nommés @nom, jamais concaténés au SQL. Types déduits de la valeur JavaScript :
// texte → STRING, booléen → BOOL, entier → INT64, tableau de textes → ARRAY<STRING>.
function queryParameter(name, value) {
  if (Array.isArray(value)) {
    return { name, parameterType: { type: "ARRAY", arrayType: { type: "STRING" } },
      parameterValue: { arrayValues: value.map((v) => ({ value: v === null || v === undefined ? null : String(v) })) } };
  }
  const type = typeof value === "boolean" ? "BOOL" : Number.isInteger(value) ? "INT64" : "STRING";
  return { name, parameterType: { type },
    parameterValue: { value: value === null || value === undefined ? null : String(value) } };
}

async function run(sql, params, maxResults, location) {
  const api = (process.env.BIGQUERY_API || "https://bigquery.googleapis.com").replace(/\/$/, ""); // surcharge : tests
  const res = await fetch(`${api}/bigquery/v2/projects/${project()}/queries`, {
    method: "POST",
    headers: { Authorization: `Bearer ${await accessToken()}`, "Content-Type": "application/json" },
    body: JSON.stringify({
      query: sql, useLegacySql: false, location: location || process.env.BQ_LOCATION || "US",
      timeoutMs: 15000, maxResults, labels: { source: "console" },
      ...(Object.keys(params).length ? {
        parameterMode: "NAMED",
        queryParameters: Object.entries(params).map(([name, value]) => queryParameter(name, value)),
      } : {}),
    }),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = data.error?.message || `erreur ${res.status}`;
    const hint = res.status === 403 ? " (droits BigQuery insuffisants pour le compte de la console)" : "";
    throw new Error(`BigQuery : ${msg}${hint}`);
  }
  if (!data.jobComplete) throw new Error("BigQuery : requête trop longue");
  return data;
}

// location : région du dataset, si elle diffère de BQ_LOCATION (études Vantedge : UE).
export async function query(sql, params = {}, { maxResults = 500, location } = {}) {
  const data = await run(sql, params, maxResults, location);
  const fields = data.schema?.fields || [];
  return (data.rows || []).map((row) =>
    Object.fromEntries(fields.map((f, i) => [f.name, convert(row.f[i].v, f)])));
}

// INSERT / UPDATE / DELETE : renvoie le nombre de lignes touchées.
export async function execute(sql, params = {}, { location } = {}) {
  const data = await run(sql, params, 0, location);
  return Number(data.numDmlAffectedRows || 0);
}
