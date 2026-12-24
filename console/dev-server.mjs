// Serveur local qui imite Vercel : fichiers de public/ et fonctions de api/.
//   ADMIN_PASSWORD=… SESSION_SECRET=… GITHUB_TOKEN=… GITHUB_REPO=propriétaire/dépôt node dev-server.mjs
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));
const TYPES = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml" };
const port = Number(process.env.PORT || 3000);

createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host}`);
  res.status = (code) => { res.statusCode = code; return res; };
  res.json = (obj) => { res.setHeader("Content-Type", "application/json"); res.end(JSON.stringify(obj)); return res; };

  if (url.pathname.startsWith("/api/")) {
    const name = url.pathname.slice(5).replace(/[^a-z]/g, "");
    let chunks = "";
    for await (const c of req) chunks += c;
    req.query = Object.fromEntries(url.searchParams);
    try { req.body = chunks ? JSON.parse(chunks) : undefined; } catch { req.body = undefined; }
    try {
      const mod = await import(pathToFileURL(join(root, "api", `${name}.js`)).href);
      return await mod.default(req, res);
    } catch (err) {
      if (err.code === "ERR_MODULE_NOT_FOUND") return res.status(404).json({ error: "introuvable" });
      console.error(err);
      return res.status(500).json({ error: err.message });
    }
  }
  const file = normalize(join(root, "public", url.pathname === "/" ? "index.html" : url.pathname));
  if (!file.startsWith(join(root, "public"))) return res.status(403).end();
  try {
    res.setHeader("Content-Type", TYPES[extname(file)] || "application/octet-stream");
    res.end(await readFile(file));
  } catch {
    res.status(404).end("introuvable");
  }
}).listen(port, () => console.log(`Console : http://localhost:${port}`));
