// Lecture du bucket Cloud Storage (API JSON), avec le même jeton que BigQuery.
// Rôle requis sur le bucket : Storage Object Viewer (roles/storage.objectViewer).
import { accessToken } from "./bigquery.js";

const API = () => (process.env.STORAGE_API || "https://storage.googleapis.com").replace(/\/$/, ""); // surcharge : tests

export function bucketName() {
  const b = (process.env.GCS_BUCKET || "minibase").replace(/^gs:\/\//, "").replace(/\/+$/, "");
  if (!/^[a-z0-9][a-z0-9._-]{1,220}$/.test(b)) throw new Error("GCS_BUCKET invalide");
  return b;
}

/**
 * Liste les objets sous un préfixe.
 * Avec delimiter « / » : renvoie aussi les sous-dossiers directs (prefixes).
 * maxPages borne la durée (1 000 objets par page) ; truncated signale une liste incomplète.
 */
export async function list(prefix = "", { delimiter, maxPages = 10 } = {}) {
  const items = [];
  const prefixes = new Set();
  let pageToken;
  let pages = 0;
  do {
    const params = new URLSearchParams({
      prefix, maxResults: "1000",
      fields: "items(name,size,updated),prefixes,nextPageToken",
    });
    if (delimiter) params.set("delimiter", delimiter);
    if (pageToken) params.set("pageToken", pageToken);
    const res = await fetch(`${API()}/storage/v1/b/${encodeURIComponent(bucketName())}/o?${params}`, {
      headers: { Authorization: `Bearer ${await accessToken()}` },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const hint = res.status === 403 ? " (rôle Storage Object Viewer requis sur le bucket)" : "";
      throw new Error(`Cloud Storage : ${data.error?.message || `erreur ${res.status}`}${hint}`);
    }
    for (const it of data.items || []) items.push({ name: it.name, size: Number(it.size || 0), updated: it.updated });
    for (const p of data.prefixes || []) prefixes.add(p);
    pageToken = data.nextPageToken;
    pages += 1;
  } while (pageToken && pages < maxPages);
  return { items, prefixes: [...prefixes], truncated: Boolean(pageToken) };
}

/** Contenu brut d'un objet du bucket ; null s'il n'existe pas. */
export async function readBytes(name) {
  const url = `${API()}/storage/v1/b/${encodeURIComponent(bucketName())}/o/${encodeURIComponent(name)}?alt=media`;
  const res = await fetch(url, { headers: { Authorization: `Bearer ${await accessToken()}` } });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`Cloud Storage : erreur ${res.status}`);
  return Buffer.from(await res.arrayBuffer());
}

/** Lit un objet JSON du bucket ; null s'il n'existe pas (ou plus). */
export async function readJson(name) {
  const url = `${API()}/storage/v1/b/${encodeURIComponent(bucketName())}/o/${encodeURIComponent(name)}?alt=media`;
  const res = await fetch(url, { headers: { Authorization: `Bearer ${await accessToken()}` } });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`Cloud Storage : erreur ${res.status}`);
  return res.json().catch(() => null);
}
