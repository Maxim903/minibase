#!/usr/bin/env python3
"""
run_action.py — Exécute une action de la console (console/actions.json) : valide les paramètres,
lance les scripts correspondants et écrit un résumé lisible (GitHub Actions : $GITHUB_STEP_SUMMARY).

  python3 run_action.py keyword_360 '{"keyword": "avocat droit du travail", "depth": 1}'
  RUNNER_PRINT_ONLY=1 python3 run_action.py famille_a_collecte '{"max_notions": 300}'   # affiche sans exécuter

Les commandes sont construites en listes d'arguments (jamais via un shell) : aucun paramètre ne
peut injecter de commande.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import sys
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ACTIONS = json.loads((ROOT / "console" / "actions.json").read_text(encoding="utf-8"))
PY = sys.executable
BUCKET = os.getenv("GCS_BUCKET", "minibase")
VANTEDGE_BUCKET = os.getenv("VANTEDGE_BUCKET") or "minibase-eu"


class InvalidParams(ValueError):
    pass


def validate(action: str, raw: dict) -> dict:
    """Mêmes règles que la console (console/lib/validate.js)."""
    if action not in ACTIONS:
        raise InvalidParams(f"action inconnue : {action}")
    if not isinstance(raw, dict):
        raise InvalidParams("les paramètres doivent être un objet JSON")
    spec = {p["name"]: p for p in ACTIONS[action]["params"]}
    unknown = set(raw) - set(spec)
    if unknown:
        raise InvalidParams(f"paramètre(s) inconnu(s) : {', '.join(sorted(unknown))}")
    out = {}
    for name, p in spec.items():
        v = raw.get(name, p.get("default"))
        if v in (None, ""):
            if p.get("required"):
                raise InvalidParams(f"{p['label']} : obligatoire")
            continue
        t = p["type"]
        try:
            if t == "bool":
                if isinstance(v, str):
                    v = v.lower() in ("1", "true", "oui", "yes", "on")
                v = bool(v)
            elif t == "int":
                if isinstance(v, bool) or float(v) != int(float(v)):
                    raise ValueError
                v = int(float(v))
            elif t == "float":
                if isinstance(v, bool):
                    raise ValueError
                v = float(v)
            else:
                v = str(v).strip()
        except (TypeError, ValueError):
            raise InvalidParams(f"{p['label']} : valeur invalide ({v!r})") from None
        if t in ("int", "float"):
            if "min" in p and v < p["min"] or "max" in p and v > p["max"]:
                raise InvalidParams(f"{p['label']} : doit être entre {p.get('min')} et {p.get('max')}")
        if t == "string":
            if not v and p.get("required"):
                raise InvalidParams(f"{p['label']} : obligatoire")
            if len(v) > p.get("max_length", 200):
                raise InvalidParams(f"{p['label']} : trop long")
            if re.search(r"[\x00-\x1f]", v):
                raise InvalidParams(f"{p['label']} : caractères de contrôle interdits")
            if p.get("pattern") and v and not re.fullmatch(p["pattern"], v):
                raise InvalidParams(f"{p['label']} : format invalide")
            if name == "match" and v:
                try:
                    re.compile(v)
                except re.error as exc:
                    raise InvalidParams(f"{p['label']} : expression régulière invalide ({exc})") from None
            if not v:
                continue
        out[name] = v
    return out


def new_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def geo_args(p: dict) -> list[str]:
    """A6 : découpage territorial (zones lues dans referentiel.zones_dataforseo)."""
    return ["--geo", p.get("geo") or "aucune", "--geo-top", str(p.get("geo_top") or 1000)]


def lieu_args(p: dict) -> list[str]:
    """Secteur, pays et langue : communs à toutes les collectes."""
    return [f"--{flag}={p[k]}" for k, flag in (("secteur", "secteur"), ("location", "location"), ("langue", "lang")) if k in p]


def selection_args(p: dict) -> list[str]:
    args = []
    if "max_notions" in p:
        args += ["--max-notions", str(p["max_notions"])]
    if "match" in p:
        args.append(f"--match={p['match']}")  # forme « = » : une valeur commençant par « - » reste une valeur
    return args


def plan(action: str, p: dict) -> tuple[list[list[str]], dict]:
    """Commandes à exécuter dans l'ordre (arrêt à la première en échec) + contexte du résumé."""
    ctx: dict = {}
    if action == "keyword_360":
        from keyword_360 import slug_of
        run_id, slug = new_run_id(), slug_of(p["keyword"])
        ctx.update(report=ROOT / "resultats" / slug / run_id / "report.md",
                   analysis=ROOT / "resultats" / slug / run_id / "analysis.json",
                   gcs=f"gs://{BUCKET}/keyword_360/{slug}/{run_id}/", run_key=f"{slug}/{run_id}")
        cmds = [[PY, "keyword_360.py", "--depth", str(p["depth"]), "--limit", str(p["limit"]),
                 "--expand", str(p["expand"]), *lieu_args(p),
                 *([f"--ville={p['ville']}"] if "ville" in p else []), "--run-id", run_id, "--", p["keyword"]]]
        if p.get("load_bq"):
            cmds.append([PY, "keyword_360_bq.py", ctx["gcs"]])
        return cmds, ctx
    if action == "keyword_360_bq":
        if p["target"] != "all":
            ctx["run_key"] = "/".join(p["target"].rstrip("/").split("/")[-2:])
        return [[PY, "keyword_360_bq.py", *(["--all"] if p["target"] == "all" else [p["target"]])]], ctx
    if action == "famille_a_estimation":
        # Avec run_id : coût restant d'une collecte existante (rien n'est écrit, --dry-run).
        run_id = p.get("run_id") or "estimation-" + new_run_id()
        ctx.update(estimate=ROOT / "resultats" / "univers_mots_cles" / run_id / "estimate.json")
        return [[PY, "univers_mots_cles.py", "--dry-run", "--run-id", run_id, *selection_args(p),
                 "--limit", str(p["limit"]), "--min-volume", str(p["min_volume"]), *lieu_args(p),
                 f"--ads-locations={p.get('ads_locations', '')}", "--steps", p["steps"], *geo_args(p),
                 *(["--keep-collected"] if p.get("keep_collected") else [])]], ctx
    if action == "famille_a_collecte":
        run_id = p.get("run_id") or new_run_id()
        ctx.update(manifest=ROOT / "resultats" / "univers_mots_cles" / run_id / "manifest.json",
                   gcs=f"gs://{BUCKET}/univers_mots_cles/{run_id}/", run_id=run_id)
        cmds = [[PY, "univers_mots_cles.py", "--run-id", run_id, *selection_args(p),
                 "--limit", str(p["limit"]), "--min-volume", str(p["min_volume"]),
                 *lieu_args(p), f"--ads-locations={p.get('ads_locations', '')}", "--steps", p["steps"], *geo_args(p),
                 "--max-cost", str(p["max_cost"]),
                 *(["--keep-collected"] if p.get("keep_collected") else [])]]
        if p.get("load_bq"):
            cmds.append([PY, "univers_mots_cles_bq.py", run_id])
        return cmds, ctx
    if action == "famille_a_bq":
        if p["target"] != "all":
            ctx["run_id"] = p["target"]
        return [[PY, "univers_mots_cles_bq.py", *(["--all"] if p["target"] == "all" else [p["target"]])]], ctx
    if action == "referentiels_territoires":
        flag = {"inspecter": "--inspect", "verifier": "--check", "charger": "--load"}[p["mode"]]
        return [[PY, "referentiels_territoires.py", flag]], ctx
    if action == "lieux":
        return [[PY, "lieux.py", "--load"]], ctx
    if action == "radar":
        run_id = p.get("run_id") or new_run_id()
        ctx.update(radar=ROOT / "resultats" / "radar" / run_id / "radar.json", run_key=run_id, run_id=run_id,
                   gcs=f"gs://{BUCKET}/radar/{run_id}/")
        flags = {"nombre": "nombre", "clic_min": "clic-min", "concurrence_min": "concurrence-min", "volume_min": "volume-min", "volume_max": "volume-max",
                 "contient": "contient", "max_cost": "max-cost"}
        return [[PY, "radar.py", f"--run-id={run_id}", *lieu_args(p), *(f"--{flag}={p[k]}" for k, flag in flags.items() if k in p),
                 *(["--load"] if p.get("load_bq") else [])]], ctx
    if action == "radar_sites":
        run_id = p.get("run_id") or new_run_id()
        ctx.update(sites=ROOT / "resultats" / "radar_sites" / run_id / "sites.json", run_key=run_id, run_id=run_id,
                   gcs=f"gs://{BUCKET}/radar_sites/{run_id}/")
        return [[PY, "radar_sites.py", f"--run-id={run_id}", *lieu_args(p), *(f"--{k}={p[k]}" for k in ("marche", "recherches", "pages")),
                 f"--max-cost={p['max_cost']}", *(["--load"] if p.get("load_bq") else [])]], ctx
    if action == "radar_offres":
        run_id = p.get("run_id") or new_run_id()
        ctx.update(offres=ROOT / "resultats" / "radar_offres" / run_id / "offres.json", run_key=run_id, run_id=run_id,
                   gcs=f"gs://{BUCKET}/radar_offres/{run_id}/")
        return [[PY, "radar_offres.py", f"--run-id={run_id}", *lieu_args(p), f"--sites={p['sites']}",
                 f"--max-cost={p['max_cost']}", *(["--load"] if p.get("load_bq") else [])]], ctx
    if action in ("mots_client_estimation", "mots_client"):
        from rapport_theme import Arret, definir_theme
        try:
            cle = definir_theme(p["theme"], p.get("mots"), p["secteur"])["cle"]
        except Arret as exc:
            raise InvalidParams(str(exc)) from None
        run_id = p.get("run_id") or new_run_id()
        local = ROOT / "resultats" / "mots_client" / cle / run_id
        cmd = [PY, "mots_client.py", f"--run-id={run_id}", *lieu_args(p),
               *(f"--{k}={p[k]}" for k in ("theme", "mots", "termes", "phrases", "pages", "verifications") if k in p),
               *([] if p["ia"] else ["--sans-ia"])]
        if action == "mots_client_estimation":
            ctx["estimate"] = local / "estimate.json"
            return [[*cmd, "--dry-run"]], ctx
        ctx.update(mots_client=local / "mots_client.json", run_key=f"{cle}/{run_id}", run_id=run_id,
                   gcs=f"gs://{BUCKET}/mots_client/{cle}/{run_id}/")
        return [[*cmd, f"--max-cost={p['max_cost']}", *(["--load"] if p.get("load_bq") else [])]], ctx
    if action in ("releves_estimation", "releves_collecte"):
        if p.get("requetes") and p.get("collecte"):
            raise InvalidParams("indiquez des recherches ou une collecte famille A, pas les deux")
        passage = p.get("passage") or new_run_id()
        local = ROOT / "resultats" / "vantedge_etudes" / p["etude"] / passage
        flags = {"requetes": "--requetes", "collecte": "--collecte", "match": "--filtre", "top": "--top",
                 "domaine": "--domaine", "appareils": "--appareils",
                 "mode_ia_max": "--mode-ia-max", "offre": "--offre", "client_no": "--client-no", "phase": "--phase"}
        cmd = [PY, "releves_visibilite.py", f"--etude={p['etude']}",
               *lieu_args(p), *(f"{flag}={p[k]}" for k, flag in flags.items() if k in p)]
        cmd.append(f"--passage={passage}" if p.get("passage") else f"--nouveau-passage={passage}")
        if action == "releves_estimation":
            ctx["estimate"] = local / "estimate.json"
            return [[*cmd, "--dry-run"]], ctx
        ctx.update(manifest=local / "manifest.json", synthese=local / "synthese.json",
                   passage_id=f"{p['etude']}/{passage}",
                   gcs=f"gs://{VANTEDGE_BUCKET}/vantedge_etudes/{p['etude']}/{passage}/")
        cmds = [[*cmd, f"--max-cost={p['max_cost']}"]]
        if p.get("load_bq"):
            cmds.append([PY, "releves_visibilite_bq.py", ctx["passage_id"]])
        return cmds, ctx
    if action == "releves_bq":
        if "/" in p["target"]:
            ctx["passage_id"] = p["target"]
        return [[PY, "releves_visibilite_bq.py", "--all" if p["target"] == "all" else p["target"]]], ctx
    if action in ("rapport", "rapport_modele"):
        run_id = new_run_id()
        cmd = [PY, "rapport_theme.py", f"--id={run_id}"]
        if action == "rapport_modele":
            cle, cmd = "modele", [*cmd, "--modele", *lieu_args(p)]
        else:
            from rapport_theme import Arret, definir_theme
            try:
                cle = definir_theme(p["theme"], p.get("mots"), p.get("secteur", "Droit"))["cle"]
            except Arret as exc:
                raise InvalidParams(str(exc)) from None
            cmd += [*lieu_args(p), *(f"--{k}={p[k]}" for k in ("theme", "mots", "etude") if k in p)]
        ctx.update(rapport=ROOT / "resultats" / "rapports" / cle / run_id / "rapport.json",
                   gcs=f"gs://{BUCKET}/rapports/{cle}/{run_id}/")
        return [cmd], ctx
    raise InvalidParams(f"action sans plan : {action}")


PROGRESS_PREFIX = "##progress "
COMMAND_LABELS = {
    "keyword_360.py": "Collecte DataForSEO", "univers_mots_cles.py": "Collecte DataForSEO",
    "keyword_360_bq.py": "Chargement dans BigQuery", "univers_mots_cles_bq.py": "Chargement dans BigQuery",
    "mots_client.py": "Mots des internautes", "radar.py": "Radar des marchés", "radar_sites.py": "Sites du marché", "radar_offres.py": "Étude des sites", "lieux.py": "Pays et villes DataForSEO", "rapport_theme.py": "Fabrication du rapport",
    "releves_visibilite.py": "Relevés DataForSEO", "releves_visibilite_bq.py": "Chargement dans BigQuery",
}


class ProgressReporter:
    """
    Dépose l'avancement dans gs://<bucket>/_console/progress/<GITHUB_RUN_ID>.json toutes les 4 s
    (fil séparé : le traitement n'attend jamais le bucket). La console le lit pendant l'exécution ;
    le fichier est supprimé à la fin. Sans GITHUB_RUN_ID (exécution locale) : rien n'est écrit.
    """

    def __init__(self, commands: list[list[str]]):
        self.commands = commands
        self.state: dict = {"started_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        self.dirty = False
        self.blob = None
        self.lock = threading.Lock()
        self.stop = threading.Event()
        run_id = os.getenv("GITHUB_RUN_ID")
        if not run_id or not run_id.isdigit():
            return
        try:
            from google.cloud import storage
            bucket = storage.Client(project=os.getenv("GOOGLE_CLOUD_PROJECT")).bucket(BUCKET)
            self.blob = bucket.blob(f"_console/progress/{run_id}.json")
            self.blob.cache_control = "no-store"
        except Exception as exc:  # l'avancement n'est jamais bloquant
            print(f"(avancement indisponible : {exc})", flush=True)
            return
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def command(self, index: int, cmd: list[str]) -> None:
        with self.lock:
            self.state.update(command=COMMAND_LABELS.get(cmd[1], cmd[1]), command_index=index + 1,
                              commands=len(self.commands), phase=None, done=None, total=None,
                              part=None, parts=None, cost=None)
            self.dirty = True

    def update(self, line: str) -> None:
        try:
            data = json.loads(line[len(PROGRESS_PREFIX):])
        except json.JSONDecodeError:
            return
        with self.lock:
            if data.get("part") is None:
                data.update(part=None, parts=None)
            self.state.update({k: data.get(k) for k in ("phase", "done", "total", "part", "parts")})
            if data.get("cost") is not None:
                self.state["cost"] = data["cost"]
            self.dirty = True

    def _write(self) -> None:
        with self.lock:
            if not self.dirty:
                return
            self.dirty = False
            body = json.dumps({**self.state, "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
                              ensure_ascii=False)
        try:
            self.blob.upload_from_string(body, content_type="application/json")
        except Exception as exc:
            print(f"(avancement non déposé : {exc})", flush=True)

    def _loop(self) -> None:
        while not self.stop.wait(4):
            self._write()

    def close(self) -> None:
        if not self.blob:
            return
        self.stop.set()
        self.thread.join(timeout=10)
        try:
            self.blob.delete()
        except Exception:
            pass


def run(cmd: list[str], reporter: ProgressReporter | None = None) -> tuple[int, list[str]]:
    print(f"\n$ {' '.join(cmd[1:])}", flush=True)
    tail: deque[str] = deque(maxlen=60)
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            bufsize=1)
    for line in proc.stdout:
        if line.startswith(PROGRESS_PREFIX):  # avancement : pour la console, pas pour le journal
            if reporter:
                reporter.update(line.strip())
            continue
        print(line, end="", flush=True)
        tail.append(line.rstrip("\n"))
    return proc.wait(), list(tail)


def summary(action: str, params: dict, steps: list[tuple[list[str], int, list[str]]], ctx: dict,
            error: str | None = None) -> str:
    spec = ACTIONS.get(action, {})
    ok = not error and all(code == 0 for _, code, _ in steps)
    lines = [f"## {'✅' if ok else '❌'} {spec.get('group', '')} · {spec.get('label', action)}", ""]
    if params:
        lines += ["| Paramètre | Valeur |", "|---|---|",
                  *(f"| {k} | `{v}` |" for k, v in params.items()), ""]
    if error:
        lines += [f"**Erreur :** {error}", ""]
    for cmd, code, tail in steps:
        lines += [f"### `{' '.join(cmd[1:])}` → code {code}", "", "```", *tail[-40:], "```", ""]
    if ctx.get("gcs"):
        lines += [f"Fichiers : `{ctx['gcs']}`", ""]
    if ctx.get("manifest") and Path(ctx["manifest"]).exists():
        m = json.loads(Path(ctx["manifest"]).read_text())
        steps_cost = m.get("steps") or {t: {"cost": c} for t, c in m.get("couts", {}).items()}
        lines += [f"### Collecte `{m.get('run_id') or ctx.get('passage_id')}` — coût total {m['total_cost']:.4f} $", "",
                  "| Étape | Coût ($) |", "|---|---:|",
                  *(f"| {s} | {v.get('cost', 0):.4f} |" for s, v in sorted(steps_cost.items())), ""]
    if ctx.get("report") and Path(ctx["report"]).exists():
        lines += ["---", "", Path(ctx["report"]).read_text(encoding="utf-8")]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Résultat structuré pour la console : une ligne « CONSOLE_RESULT {json} » en fin de journal,
# lue par console/lib/github.js. Gardé court (quelques Ko).
# --------------------------------------------------------------------------- #
PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "test-barometre-juridique")
RESULT_MARKER = "CONSOLE_RESULT "
ROWS_RE = re.compile(r"^\s*([a-z_]+)\s+(\d+) lignes$")


def gcs_link(uri: str) -> dict:
    path = uri.removeprefix("gs://").rstrip("/")
    return {"uri": uri, "url": f"https://console.cloud.google.com/storage/browser/{path}?project={PROJECT}"}


def bq_link(dataset: str, table: str | None = None) -> str:
    ws = (f"!1m5!1m4!4m3!1s{PROJECT}!2s{dataset}!3s{table}" if table
          else f"!1m4!1m3!3m2!1s{PROJECT}!2s{dataset}")
    return f"https://console.cloud.google.com/bigquery?project={PROJECT}&ws={ws}"


def loaded_tables(tail: list[str]) -> list[dict]:
    return [{"table": m[1], "rows": int(m[2])} for m in map(ROWS_RE.match, tail) if m]


def fmt_int(n) -> str:
    return f"{int(n or 0):,}".replace(",", "\u202f")


def money(x, digits: int = 2) -> str:
    return f"{x or 0:.{digits}f}".replace(".", ",") + " $"


def intent_fr(intent: str | None) -> str:
    from keyword_360_bq import INTENT_FR
    base = (intent or "").replace(" (règle)", "")
    return INTENT_FR.get(base, base)


def bq_block(dataset: str, tail: list[str], queries: list[tuple[str, str]]) -> dict:
    tables = loaded_tables(tail)
    for t in tables:
        t["url"] = bq_link(dataset, t["table"])
    return {"dataset": f"{PROJECT}.{dataset}", "url": bq_link(dataset), "tables": tables,
            "queries": [{"title": t, "sql": q} for t, q in queries]}


def kw360_queries(run_key: str | None) -> list[tuple[str, str]]:
    ds = f"`{PROJECT}.keyword_360"
    if not run_key:
        return [("Analyses chargées",
                 f"SELECT run_key, seed, total_keywords, total_search_volume, api_cost_usd\n"
                 f"FROM {ds}.runs`\nORDER BY collected_at DESC")]
    k = run_key.replace("'", "")
    return [
        ("Mots-clés les plus recherchés",
         f"SELECT keyword, search_volume, intent, facet\nFROM {ds}.keywords`\n"
         f"WHERE run_key = '{k}'\nORDER BY search_volume DESC\nLIMIT 50"),
        ("Facettes", f"SELECT facet_rank, facet, keyword_count, total_search_volume, top_keyword\n"
                     f"FROM {ds}.facets`\nWHERE run_key = '{k}'\nORDER BY facet_rank"),
        ("Résultats Google", f"SELECT item_type, rank_group, domain, title\nFROM {ds}.serp_results`\n"
                             f"WHERE run_key = '{k}'\nORDER BY rank_absolute"),
    ]


def famille_a_queries(run_id: str | None) -> list[tuple[str, str]]:
    ds = f"`{PROJECT}.univers_mots_cles"
    if not run_id:
        return [("Collectes chargées",
                 f"SELECT run_id, notions_count, keywords_count, keywords_in_scope, cost_total\n"
                 f"FROM {ds}.runs`\nORDER BY collected_at DESC")]
    r = run_id.replace("'", "")
    return [
        ("Notions par demande", f"SELECT libelle_notion, keywords_strong, search_volume_strong\n"
                                f"FROM {ds}.notions`\nWHERE run_id = '{r}'\n"
                                f"ORDER BY search_volume_strong DESC\nLIMIT 50"),
        ("Mots-clés les plus recherchés", f"SELECT keyword, search_volume, intent, notion_ids\n"
                                          f"FROM {ds}.keywords`\nWHERE run_id = '{r}'\n"
                                          f"ORDER BY search_volume DESC\nLIMIT 50"),
    ]


def radar_queries(run_key: str) -> list[tuple[str, str]]:
    return [("Recherches du radar", f"SELECT keyword, volume, cpc, concurrence, intent\n"
                                    f"FROM `{PROJECT}.univers_mots_cles.radar`\nWHERE run_key = '{run_key}'\n"
                                    f"ORDER BY volume * cpc DESC")]


def radar_sites_queries(run_key: str) -> list[tuple[str, str]]:
    return [("Sites du marché", f"SELECT site, titre, publicite, boutique, trafic, recherches\n"
                                f"FROM `{PROJECT}.univers_mots_cles.radar_sites`\nWHERE run_key = '{run_key}'\n"
                                f"ORDER BY publicite DESC, trafic DESC")]


def radar_offres_queries(run_key: str) -> list[tuple[str, str]]:
    return [("Prix relevés", f"SELECT site, offre, prix, devise, periode, phrase, page\n"
                             f"FROM `{PROJECT}.univers_mots_cles.radar_offres_prix`\nWHERE run_key = '{run_key}'\nORDER BY site, prix"),
            ("Mots-clés des sites", f"SELECT site, mot, rang, volume, visites\n"
                                    f"FROM `{PROJECT}.univers_mots_cles.radar_offres_mots`\nWHERE run_key = '{run_key}'\nORDER BY site, visites DESC")]


def mots_client_queries(run_key: str) -> list[tuple[str, str]]:
    return [("Mots des internautes", f"SELECT expression, volume, registre, terme_pro, pages_theme, sources\n"
                               f"FROM `{PROJECT}.univers_mots_cles.mots_client`\nWHERE run_key = '{run_key}'\n"
                               f"ORDER BY volume DESC")]


def releves_queries(passage_id: str | None) -> list[tuple[str, str]]:
    ds = f"`{PROJECT}.vantedge_etudes"
    if not passage_id:
        return [("Passages chargés", f"SELECT passage_id, MIN(releve_le) AS debut, COUNT(*) AS releves, "
                                     f"COUNTIF(ia_presente) AS avec_ia, SUM(cout) AS cout\n"
                                     f"FROM {ds}.releves`\nGROUP BY passage_id\nORDER BY debut DESC")]
    etude = passage_id.split("/")[0]
    return [
        ("Visibilité par famille de sites", f"SELECT appareil, famille, part, sites\nFROM {ds}.visibilite_familles`\n"
                                            f"WHERE passage_id = '{passage_id}'\nORDER BY appareil, part DESC"),
        ("Sites cités par l'IA, tous passages", f"SELECT texte, origine, appareil, site, famille, libelle\n"
                                                f"FROM {ds}.citations`\nWHERE etude_id = '{etude}'\n"
                                                f"ORDER BY cite_dans DESC\nLIMIT 100"),
        ("Classés mais non cités", f"SELECT appareil, site, famille, classe_non_cite, cite_non_classe, rang_moyen\n"
                                   f"FROM {ds}.ecart_citation`\nWHERE etude_id = '{etude}'\n"
                                   f"ORDER BY classe_non_cite DESC\nLIMIT 50"),
        ("Sites à classer", f"SELECT site, famille\nFROM {ds}.sites`\nWHERE verifie_le IS NULL\nORDER BY site"),
    ]


def read_json(path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None


def build_result(action: str, params: dict, steps: list, ctx: dict, error: str | None = None) -> dict:
    ok = not error and bool(steps) and all(code == 0 for _, code, _ in steps)
    res: dict = {"v": 1, "action": action, "ok": ok, "figures": [], "tables": [], "gcs": [], "bigquery": None}
    fig = lambda label, value: res["figures"].append({"label": label, "value": value})  # noqa: E731
    tails = {cmd[1]: tail for cmd, _, tail in steps}

    if error:
        res["error"] = error
    elif not ok:
        cmd, code, tail = next(s for s in steps if s[1] != 0)
        res["error"] = f"{cmd[1]} s'est arrêté (code {code})"
        res["log_tail"] = [l for l in tail if l.strip()][-8:]

    if action == "keyword_360":
        a = read_json(ctx.get("analysis", ""))
        if a:
            kws = a.get("keywords", [])
            vol = sum(k.get("search_volume") or 0 for k in kws)
            fig("Mots-clés uniques", fmt_int(a.get("total_keywords")))
            fig("Recherches/mois (cumul)", fmt_int(vol))
            fig("Facettes", fmt_int(len(a.get("facets", {}))))
            fig("Coût DataForSEO", money(a.get("api_cost_usd"), 4))
            top = sorted(kws, key=lambda k: -(k.get("search_volume") or 0))[:10]
            res["tables"].append({"title": "10 mots-clés les plus recherchés",
                                  "columns": ["Mot-clé", "Volume", "Intention"],
                                  "rows": [[k["keyword"], fmt_int(k.get("search_volume")),
                                            intent_fr(k.get("main_intent"))] for k in top]})
        if ctx.get("gcs") and a:
            res["gcs"].append(gcs_link(ctx["gcs"]))
        if "keyword_360_bq.py" in tails:
            res["bigquery"] = bq_block("keyword_360", tails["keyword_360_bq.py"], kw360_queries(ctx.get("run_key")))
    elif action == "keyword_360_bq":
        res["bigquery"] = bq_block("keyword_360", tails.get("keyword_360_bq.py", []), kw360_queries(ctx.get("run_key")))
        if ctx.get("run_key"):
            res["gcs"].append(gcs_link(params["target"]))
    elif action == "famille_a_estimation":
        e = read_json(ctx.get("estimate", ""))
        if e:
            fig("Notions sélectionnées", fmt_int(e["notions"]))
            fig("Coût maximal estimé", money(e["total"]))
            if e.get("spent"):
                fig("Déjà dépensé (collecte existante)", money(e["spent"]))
                fig("Plafond de dépense à saisir", f"au moins {e['needed_cap']} $")
            res["tables"].append({"title": "Estimation par étape (plafonds)",
                                  "columns": ["Étape", "Volume", "Coût max", "Hypothèse"],
                                  "rows": [[r["step"], fmt_int(r["volume"]), money(r["cost"]), r["note"]]
                                           for r in e["rows"]]})
            notes = []
            if e.get("a1_redo") and not e.get("keep_collected"):
                notes.append(f"Attention : {fmt_int(e['a1_redo'])} notion(s) de cette collecte n'ont aucun résultat A1 "
                             "(crédit épuisé) et seraient recollectées, ce qui est compté ci-dessus. Pour ne garder que "
                             "les notions déjà collectées, relancez l'estimation en cochant « seulement les notions "
                             "déjà collectées ».")
            if e.get("sample"):
                more = e["notions"] - len(e["sample"])
                notes.append("Notions retenues : " + ", ".join(e["sample"])
                             + (f" et {more} autre(s)." if more > 0 else "."))
            if notes:
                res["notes"] = notes
    elif action in ("famille_a_collecte", "famille_a_bq"):
        run_id = ctx.get("run_id")
        local = ROOT / "resultats" / "univers_mots_cles" / (run_id or "")
        m = read_json(local / "manifest.json") if run_id else None
        if m:
            u = read_json(local / "universe.json") or {}
            notions = read_json(local / "notions.json") or []
            fig("Collecte", m["run_id"])
            fig("Notions", fmt_int(len(notions)))
            if u.get("keywords"):
                fig("Mots-clés uniques", fmt_int(len(u["keywords"])))
            scope = m.get("steps", {}).get("a3", {}).get("keywords")
            if scope is not None:
                fig("Retenus (volume)", fmt_int(scope))
            fig("Coût total", money(m.get("total_cost")))
            res["tables"].append({"title": "Coût par étape", "columns": ["Étape", "Coût"],
                                  "rows": [[k.upper(), money(v.get("cost"), 4)]
                                           for k, v in sorted(m.get("steps", {}).items())]})
        if run_id and action == "famille_a_collecte":
            res["gcs"].append(gcs_link(ctx["gcs"]))
        elif run_id:
            res["gcs"].append(gcs_link(f"gs://{BUCKET}/univers_mots_cles/{run_id}/"))
        if "univers_mots_cles_bq.py" in tails:
            res["bigquery"] = bq_block("univers_mots_cles", tails["univers_mots_cles_bq.py"],
                                       famille_a_queries(run_id))
    elif action in ("rapport", "rapport_modele"):
        r = read_json(ctx.get("rapport", ""))
        if r and ok:
            fig("Pages", fmt_int(r["pages"]))
            if action == "rapport":
                fig("Recherches/mois", fmt_int(r["recherches"]))
                fig("Formulations comparées", fmt_int(r["formulations"]))
            notes = ["Rapport prêt : téléchargez-le en Word ou en PDF dans l'onglet « Rapports »."]
            if action == "rapport" and not r["droit"]:
                notes.append("Brouillon : la partie juridique est à rédiger et à valider par un juriste.")
            res["notes"] = notes
            res["gcs"].append(gcs_link(ctx["gcs"]))
    elif action == "radar":
        r = read_json(ctx.get("radar", ""))
        if r:
            fig("Recherche", ctx["run_id"])
            fig("Recherches enregistrées", fmt_int(len(r["lignes"])))
            fig("Disponibles avec ces filtres", fmt_int(r["disponibles"]))
            fig("Coût", money(r["cout"], 3))
            top = sorted(r["lignes"], key=lambda x: -x["volume"] * x["cpc"])[:20]
            res["tables"].append({"title": "Là où les annonceurs dépensent le plus", "columns": ["Recherche", "Recherches/mois", "Prix du clic", "Concurrence /100"],
                                  "rows": [[x["keyword"], fmt_int(x["volume"]), money(x["cpc"]), fmt_int(x["concurrence"])] for x in top]})
            res["notes"] = ["Ouvrez l'onglet « Radar » et cliquez sur « Actualiser » : les recherches y sont classées par marché."
                            if params.get("load_bq") and ok else "Non chargé dans BigQuery : l'onglet « Radar » ne montre pas encore ces recherches."]
            res["notes"] += [e[0].upper() + e[1:] + "." for e in r["erreurs"]]
            res["gcs"].append(gcs_link(ctx["gcs"]))
            if params.get("load_bq") and ok:
                res["bigquery"] = bq_block("univers_mots_cles", tails["radar.py"], radar_queries(ctx["run_key"]))
    elif action == "radar_sites":
        r = read_json(ctx.get("sites", ""))
        if r:
            fig("Collecte", ctx["run_id"])
            fig("Sites trouvés", fmt_int(len(r["sites"])))
            fig("Avec une annonce", fmt_int(sum(s["publicite"] for s in r["sites"])))
            fig("Coût", money(r["cout"], 3))
            res["tables"].append({"title": f"Sites du marché « {params['marche'].strip()} »", "columns": ["Site", "Recherches où il apparaît", "Annonce", "Trafic estimé/mois"],
                                  "rows": [[s["site"], fmt_int(len(s["recherches"])), "oui" if s["publicite"] else "non",
                                            "inconnu" if s["trafic"] is None else fmt_int(round(s["trafic"]))] for s in r["sites"][:25]]})
            res["notes"] = ["Ouvrez l'onglet « Radar », cliquez sur « Actualiser », puis sur ce marché : la liste complète y est triée par type de site."
                            if params.get("load_bq") and ok else "Non chargé dans BigQuery : l'onglet « Radar » ne montre pas encore ces sites."]
            if r["erreurs"]:
                res["notes"].append(f"{len(r['erreurs'])} appel(s) sans réponse : {r['erreurs'][0]}")
            res["gcs"].append(gcs_link(ctx["gcs"]))
            if params.get("load_bq") and ok:
                res["bigquery"] = bq_block("univers_mots_cles", tails["radar_sites.py"], radar_sites_queries(ctx["run_key"]))
    elif action == "radar_offres":
        r = read_json(ctx.get("offres", ""))
        if r:
            fig("Étude", ctx["run_id"])
            fig("Sites étudiés", fmt_int(len(r["sites"])))
            fig("Avec un prix affiché", fmt_int(sum(bool(s["prix"]) for s in r["sites"])))
            fig("Coût", money(r["cout"], 3))
            res["tables"].append({"title": "Sites étudiés", "columns": ["Site", "Visites estimées/mois", "Mots-clés", "Prix relevés", "Pages lues"],
                                  "rows": [[s["site"], "inconnu" if s["visites"] is None else fmt_int(round(s["visites"])),
                                            "inconnu" if s["mots_total"] is None else fmt_int(s["mots_total"]), fmt_int(len(s["prix"])), fmt_int(len(s["pages"]))] for s in r["sites"]]})
            res["notes"] = ["Ouvrez l'onglet « Radar », cliquez sur « Actualiser », puis sur le marché et sur « Voir » à côté du site."
                            if params.get("load_bq") and ok else "Non chargé dans BigQuery : l'onglet « Radar » ne montre pas encore cette étude."]
            if r["muets"]:
                res["notes"].append(f"Pages impossibles à lire, le site refuse sans doute les robots : {', '.join(r['muets'])}. Ses mots-clés restent disponibles.")
            if r["erreurs"]:
                res["notes"].append(f"{len(r['erreurs'])} appel(s) sans réponse : {r['erreurs'][0]}")
            res["gcs"].append(gcs_link(ctx["gcs"]))
            if params.get("load_bq") and ok:
                res["bigquery"] = bq_block("univers_mots_cles", tails["radar_offres.py"], radar_offres_queries(ctx["run_key"]))
    elif action == "mots_client_estimation":
        e = read_json(ctx.get("estimate", ""))
        if e:
            fig("Coût maximal", money(e["total"]))
            res["tables"].append({"title": "Estimation (plafonds)", "columns": ["Étape", "Nombre", "Coût max"],
                                  "rows": [[label, fmt_int(n), money(c, 3)] for label, n, c in e["rows"]]})
            res["notes"] = ["Termes professionnels : " + (", ".join(e["termes"]) or "proposés par l'IA au lancement, ou le thème seul sans IA") + "."]
    elif action == "mots_client":
        r = read_json(ctx.get("mots_client", ""))
        if r:
            fig("Collecte", ctx["run_id"])
            fig("Expressions gardées", fmt_int(len(r["gardees"])))
            fig("Vérifiées dans Google", fmt_int(r["verifiees"]))
            fig("Coût", money(r["cout"], 3))
            ou = "en France" if params.get("location", 2250) == 2250 else f"(pays {params['location']})"
            titre = f"Les mots des internautes {ou}, thème « {params['theme'].strip()} »"
            res["tables"].append({"title": titre, "columns": ["Expression", "Recherches/mois", "Terme professionnel le plus proche", "Preuve dans Google"],
                                  "rows": [[x["expression"], "non publié" if x["volume"] is None else fmt_int(x["volume"]), x["terme_pro"] or "à préciser",
                                            f"{x['page_url'].split('/')[2]}, rang {x['page_rang']}" if x["page_url"] else f"{x['pages_theme']} pages sur {x['pages_vues']}"] for x in r["gardees"][:40]]})
            res["notes"] = ["Le terme professionnel est un rapprochement automatique, à valider par un spécialiste. "
                            "Générez de nouveau le rapport du thème pour y faire apparaître ces mots."]
            if r["erreurs"]:
                res["notes"].append(f"{len(r['erreurs'])} appel(s) sans réponse : reprenez la collecte {ctx['run_id']} avec les mêmes réglages pour les refaire.")
            res["gcs"].append(gcs_link(ctx["gcs"]))
            if params.get("load_bq") and ok:
                res["bigquery"] = bq_block("univers_mots_cles", tails["mots_client.py"], mots_client_queries(ctx["run_key"]))
    elif action == "releves_estimation":
        e = read_json(ctx.get("estimate", ""))
        if e:
            fig("Recherches", fmt_int(e["recherches"]))
            fig("Coût maximal du passage", money(e["total"]))
            res["tables"].append({"title": "Estimation (plafonds)", "columns": ["Relevé", "Nombre", "Coût max"],
                                  "rows": [[label, fmt_int(n), money(c)] for label, n, c in e["rows"]]})
            res["notes"] = [("Nouvelle étude. " if e["creation"] else "Étude existante, liste figée. ")
                            + "Recherches : " + ", ".join(e["sample"])
                            + (f" et {e['recherches'] - len(e['sample'])} autre(s)."
                               if e["recherches"] > len(e["sample"]) else ".")]
    elif action in ("releves_collecte", "releves_bq"):
        s, m = read_json(ctx.get("synthese", "")), read_json(ctx.get("manifest", ""))
        if m:
            fig("Passage", ctx["passage_id"])
            fig("Coût", money(m.get("total_cost"), 4))
            res["gcs"].append(gcs_link(ctx["gcs"]))
        if s:
            for typ, label in (("google", "Aperçu IA affiché"), ("mode_ia", "Réponse du Mode IA")):
                t = s["types"][typ]
                if t["releves"]:
                    fig(label, f"{t['avec_ia']} relevé(s) sur {t['valables']}")
            for key, title in (("top_google", "Sites les plus présents dans les dix premiers résultats"),
                               ("top_cites", "Sites les plus cités par l'IA")):
                res["tables"].append({"title": title, "columns": ["Site", "Recherches"],
                                      "rows": [[site, fmt_int(n)] for site, n in s[key]]})
            erreurs = sum(t["releves"] - t["valables"] for t in s["types"].values())
            if erreurs:
                res["notes"] = [f"{erreurs} relevé(s) en erreur : relancez avec le passage "
                                f"{ctx['passage_id'].split('/')[1]} pour les refaire."]
        if "releves_visibilite_bq.py" in tails:
            res["bigquery"] = bq_block("vantedge_etudes", tails["releves_visibilite_bq.py"],
                                       releves_queries(ctx.get("passage_id")))
    return res


def emit_result(result: dict) -> None:
    line = json.dumps(result, ensure_ascii=True, separators=(",", ":"))
    print("\n" + RESULT_MARKER + line, flush=True)
    out = ROOT / "resultats"
    out.mkdir(exist_ok=True)
    (out / "console_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")


def main() -> int:
    if len(sys.argv) != 3:
        print("usage : run_action.py <action> '<paramètres JSON>'", file=sys.stderr)
        return 64
    action = sys.argv[1]
    steps: list = []
    params: dict = {}
    ctx: dict = {}
    try:
        params = validate(action, json.loads(sys.argv[2] or "{}"))
        cmds, ctx = plan(action, params)
    except (InvalidParams, json.JSONDecodeError) as exc:
        text = summary(action, params, steps, ctx, error=str(exc))
        print(text, file=sys.stderr)
        write_summary(text)
        emit_result(build_result(action, params, steps, ctx, error=str(exc)))
        return 2

    if os.getenv("RUNNER_PRINT_ONLY"):
        print(json.dumps({"action": action, "params": params, "commands": [c[1:] for c in cmds]},
                         ensure_ascii=False, indent=1))
        return 0

    reporter = ProgressReporter(cmds)
    try:
        for i, cmd in enumerate(cmds):
            reporter.command(i, cmd)
            code, tail = run(cmd, reporter)
            steps.append((cmd, code, tail))
            if code != 0:
                break
    finally:
        reporter.close()
    write_summary(summary(action, params, steps, ctx))
    emit_result(build_result(action, params, steps, ctx))
    return 0 if all(code == 0 for _, code, _ in steps) else 1


def write_summary(text: str) -> None:
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
