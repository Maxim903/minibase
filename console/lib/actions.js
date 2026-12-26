// console/actions.json est la source unique : formulaires de la console et validation de run_action.py.
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
export const ACTIONS = require("../actions.json");

// Mêmes règles que validate() dans run_action.py.
export function validate(action, raw) {
  const spec = ACTIONS[action];
  if (!spec) throw new Error(`Action inconnue : ${action}`);
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Paramètres invalides");
  const names = new Set(spec.params.map((p) => p.name));
  const unknown = Object.keys(raw).filter((k) => !names.has(k));
  if (unknown.length) throw new Error(`Paramètre(s) inconnu(s) : ${unknown.join(", ")}`);

  const out = {};
  for (const p of spec.params) {
    let v = raw[p.name] ?? p.default;
    if (v === undefined || v === null || v === "") {
      if (p.required) throw new Error(`${p.label} : obligatoire`);
      continue;
    }
    if (p.type === "bool") {
      v = typeof v === "string" ? ["1", "true", "oui", "yes", "on"].includes(v.toLowerCase()) : Boolean(v);
    } else if (p.type === "int" || p.type === "float") {
      const n = Number(v);
      if (typeof v === "boolean" || !Number.isFinite(n) || (p.type === "int" && !Number.isInteger(n)))
        throw new Error(`${p.label} : nombre invalide`);
      if ((p.min !== undefined && n < p.min) || (p.max !== undefined && n > p.max))
        throw new Error(`${p.label} : doit être entre ${p.min} et ${p.max}`);
      v = n;
    } else {
      v = String(v).trim();
      if (!v) {
        if (p.required) throw new Error(`${p.label} : obligatoire`);
        continue;
      }
      if (v.length > (p.max_length ?? 200)) throw new Error(`${p.label} : trop long`);
      if (/[\x00-\x1f]/.test(v)) throw new Error(`${p.label} : caractères de contrôle interdits`);
      if (p.pattern && !new RegExp(p.pattern).test(v)) throw new Error(`${p.label} : format invalide`);
    }
    out[p.name] = v;
  }
  return out;
}

// Libellé lisible de l'exécution, affiché dans le registre (run-name du workflow).
export function describe(action, p) {
  const base = libelle(action, p);
  // Une étude déjà créée garde ses réglages : le secteur et le lieu du formulaire n'y changent rien.
  if (/^releves/.test(action) || p.run_id) return base;
  const contexte = [p.secteur && p.secteur !== "Droit" && p.secteur, p.location && p.location !== 2250 && `pays ${p.location}`].filter(Boolean);
  return [base, ...contexte].filter(Boolean).join(", ");
}

function libelle(action, p) {
  switch (action) {
    case "keyword_360":
      return `« ${p.keyword} », profondeur ${p.depth}`;
    case "keyword_360_bq":
    case "famille_a_bq":
      return p.target === "all" ? "toutes les exécutions" : p.target;
    case "famille_a_estimation":
    case "famille_a_collecte": {
      if (p.run_id) {
        const only = p.keep_collected ? ", notions déjà collectées seulement" : "";
        return action === "famille_a_collecte" ? `reprise de ${p.run_id}${only}, plafond ${p.max_cost} $`
          : `reprise de ${p.run_id}${only}`;
      }
      const scope = [p.max_notions ? `${p.max_notions} notions` : "toutes les notions", p.match && `filtre ${p.match}`]
        .filter(Boolean).join(", ");
      return action === "famille_a_collecte" ? `${scope}, plafond ${p.max_cost} $` : scope;
    }
    case "radar":
      return [p.run_id ? `reprise de ${p.run_id}` : `${p.nombre} recherches`, p.contient && `avec ${p.contient}`, `plafond ${p.max_cost} $`].filter(Boolean).join(", ");
    case "radar_sites":
      return [p.marche, p.run_id && `reprise de ${p.run_id}`, `plafond ${p.max_cost} $`].filter(Boolean).join(", ");
    case "radar_offres":
      return [p.sites, p.run_id && `reprise de ${p.run_id}`, `plafond ${p.max_cost} $`].filter(Boolean).join(", ");
    case "mots_client_estimation":
    case "mots_client":
      return [p.theme, p.run_id && `reprise de ${p.run_id}`, p.max_cost && `plafond ${p.max_cost} $`].filter(Boolean).join(", ");
    case "releves_estimation":
    case "releves_collecte":
      return [p.etude, p.passage && `reprise de ${p.passage}`, p.phase && p.phase !== "aucune" && p.phase,
        p.max_cost && `plafond ${p.max_cost} $`].filter(Boolean).join(", ");
    case "releves_bq":
      return p.target === "all" ? "toutes les études" : p.target;
    case "rapport":
      return [p.theme, p.mots && `mots ${p.mots}`, p.etude && `étude ${p.etude}`].filter(Boolean).join(", ");
    default:
      return "";
  }
}
