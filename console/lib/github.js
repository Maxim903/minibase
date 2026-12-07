// Accès à l'API GitHub Actions : lancement du workflow « console » et lecture des exécutions.
const API = () => (process.env.GITHUB_API || "https://api.github.com").replace(/\/$/, "");
const WORKFLOW = () => process.env.GITHUB_WORKFLOW || "console.yml";

function repo() {
  const r = process.env.GITHUB_REPO;
  if (!r || !/^[\w.-]+\/[\w.-]+$/.test(r)) throw new Error("GITHUB_REPO manquant (format propriétaire/dépôt)");
  return r;
}

async function gh(path, init = {}) {
  const token = process.env.GITHUB_TOKEN;
  if (!token) throw new Error("GITHUB_TOKEN manquant");
  const res = await fetch(`${API()}/repos/${repo()}${path}`, {
    ...init,
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${token}`,
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "barometre-console",
      ...(init.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    const hint = {
      401: "jeton GitHub refusé (GITHUB_TOKEN)",
      403: "jeton GitHub sans droit Actions en écriture",
      404: `workflow ${WORKFLOW()} introuvable : il doit être présent sur la branche par défaut du dépôt`,
      422: "GitHub a refusé les paramètres (branche GITHUB_REF inexistante ?)",
    }[res.status];
    throw new Error(`GitHub ${res.status}${hint ? ` : ${hint}` : ""}${detail ? ` — ${detail.slice(0, 200)}` : ""}`);
  }
  return res.status === 204 ? null : res.json();
}

export async function dispatch(action, params, label) {
  await gh(`/actions/workflows/${WORKFLOW()}/dispatches`, {
    method: "POST",
    body: JSON.stringify({
      ref: process.env.GITHUB_REF || "main",
      inputs: { action, params: JSON.stringify(params), label },
    }),
  });
}

export async function listRuns() {
  const data = await gh(`/actions/workflows/${WORKFLOW()}/runs?per_page=30`);
  return data.workflow_runs.map((r) => ({
    id: r.id,
    title: r.display_title,
    status: r.status,
    conclusion: r.conclusion,
    created_at: r.created_at,
    started_at: r.run_started_at,
    updated_at: r.updated_at,
    url: r.html_url,
    actor: r.triggering_actor?.login || r.actor?.login || null,
  }));
}

export async function runDetail(id) {
  const data = await gh(`/actions/runs/${id}/jobs`);
  const job = data.jobs[0];
  if (!job) return { steps: [] };
  return {
    url: job.html_url,
    steps: (job.steps || []).map((s) => ({
      name: s.name, status: s.status, conclusion: s.conclusion,
      started_at: s.started_at, completed_at: s.completed_at,
    })),
  };
}
