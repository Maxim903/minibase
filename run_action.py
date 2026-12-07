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
import sys
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ACTIONS = json.loads((ROOT / "console" / "actions.json").read_text(encoding="utf-8"))
PY = sys.executable
BUCKET = os.getenv("GCS_BUCKET", "minibase")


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
        from keyword_360 import normalize
        run_id, slug = new_run_id(), normalize(p["keyword"]).replace(" ", "-") or "seed"
        ctx.update(report=ROOT / "resultats" / slug / run_id / "report.md",
                   gcs=f"gs://{BUCKET}/keyword_360/{slug}/{run_id}/")
        cmds = [[PY, "keyword_360.py", "--depth", str(p["depth"]), "--limit", str(p["limit"]),
                 "--expand", str(p["expand"]), "--run-id", run_id, "--", p["keyword"]]]
        if p.get("load_bq"):
            cmds.append([PY, "keyword_360_bq.py", ctx["gcs"]])
        return cmds, ctx
    if action == "keyword_360_bq":
        return [[PY, "keyword_360_bq.py", *(["--all"] if p["target"] == "all" else [p["target"]])]], ctx
    if action == "famille_a_estimation":
        return [[PY, "univers_mots_cles.py", "--dry-run", *selection_args(p), "--limit", str(p["limit"]),
                 "--min-volume", str(p["min_volume"])]], ctx
    if action == "famille_a_collecte":
        run_id = p.get("run_id") or new_run_id()
        ctx.update(manifest=ROOT / "resultats" / "univers_mots_cles" / run_id / "manifest.json",
                   gcs=f"gs://{BUCKET}/univers_mots_cles/{run_id}/", run_id=run_id)
        cmds = [[PY, "univers_mots_cles.py", "--run-id", run_id, *selection_args(p),
                 "--limit", str(p["limit"]), "--min-volume", str(p["min_volume"]),
                 "--ads-locations", p["ads_locations"], "--steps", p["steps"],
                 "--max-cost", str(p["max_cost"])]]
        if p.get("load_bq"):
            cmds.append([PY, "univers_mots_cles_bq.py", run_id])
        return cmds, ctx
    if action == "famille_a_bq":
        return [[PY, "univers_mots_cles_bq.py", *(["--all"] if p["target"] == "all" else [p["target"]])]], ctx
    raise InvalidParams(f"action sans plan : {action}")


def run(cmd: list[str]) -> tuple[int, list[str]]:
    print(f"\n$ {' '.join(cmd[1:])}", flush=True)
    tail: deque[str] = deque(maxlen=60)
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            bufsize=1)
    for line in proc.stdout:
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
        lines += [f"### Collecte `{m['run_id']}` — coût total {m['total_cost']:.4f} $", "",
                  "| Étape | Coût ($) |", "|---|---:|",
                  *(f"| {s} | {v.get('cost', 0):.4f} |" for s, v in sorted(m.get("steps", {}).items())), ""]
    if ctx.get("report") and Path(ctx["report"]).exists():
        lines += ["---", "", Path(ctx["report"]).read_text(encoding="utf-8")]
    return "\n".join(lines)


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
        return 2

    if os.getenv("RUNNER_PRINT_ONLY"):
        print(json.dumps({"action": action, "params": params, "commands": [c[1:] for c in cmds]},
                         ensure_ascii=False, indent=1))
        return 0

    for cmd in cmds:
        code, tail = run(cmd)
        steps.append((cmd, code, tail))
        if code != 0:
            break
    write_summary(summary(action, params, steps, ctx))
    return 0 if all(code == 0 for _, code, _ in steps) else 1


def write_summary(text: str) -> None:
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    sys.exit(main())
