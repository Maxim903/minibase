#!/usr/bin/env python3
"""
releves_visibilite.py — Relevés de visibilité Vantedge : qui apparaît sur Google, et qui l'IA cite.

Vocabulaire :
  étude    une liste figée de recherches, un lieu, des appareils ; identifiée par --etude (ex. travail-lyon)
  passage  une vague de collecte datée de toute l'étude ; une étude en compte plusieurs (trois au minimum)
  relevé   un appel à l'API : une recherche × un appareil × un type (Google ou Mode IA)

Collectes (DataForSEO, file standard) :
  google   serp/google/organic (advanced) : résultats, cabinets locaux, questions associées et,
           avec load_async_ai_overview, l'aperçu IA et ses sources
  mode_ia  serp/google/ai_mode : réponse complète du Mode IA et ses sources

Règles appliquées :
  - L'étude est figée à sa création (etude.json) : tous les passages portent sur les mêmes recherches,
    le même lieu et les mêmes appareils, condition d'une comparaison avant/après.
  - Un passage n'en écrase jamais un autre : chaque passage a son dossier
      gs://<bucket>/vantedge_etudes/<etude>/<passage>/{google,mode_ia}/…json
  - Reprise : --passage <passage> termine un passage interrompu sans repayer.
  - Budget : --max-cost bloque le passage avant toute dépense si l'estimation dépasse le plafond.

Usage :
  # 1. Estimer (aucun appel payant, rien n'est enregistré)
  python3 releves_visibilite.py --etude travail-lyon --location 1006410 --requetes-csv requetes.csv --dry-run
  # 2. Créer l'étude et faire le premier passage
  python3 releves_visibilite.py --etude travail-lyon --location 1006410 --requetes-csv requetes.csv
  # 3. Passages suivants, à d'autres dates : l'étude suffit
  python3 releves_visibilite.py --etude travail-lyon

Le chargement dans BigQuery est fait par releves_visibilite_bq.py.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from keyword_360 import DEFAULT_GCP_PROJECT, gcs_client
from lieux import langue_google, langue_ia
from progress import track
from univers_mots_cles import ApiFatal, BudgetExceeded, DataForSEO, Store, log, now_iso, run_queue

DEFAULT_PREFIX = "vantedge_etudes"
DEFAULT_OUT = "resultats/vantedge_etudes"
# Bucket distinct de « minibase » : les données d'étude sont dans l'UE, et BigQuery ne charge un
# fichier que depuis un bucket situé au même endroit que le jeu de données.
DEFAULT_BUCKET = "minibase-eu"
DEFAULT_LOCATION = "EU"

# Prix unitaires (déc. 2026, file standard, 10 résultats), pour l'estimation seulement : le coût réel est
# celui que renvoie l'API. Le supplément aperçu IA est remboursé par DataForSEO quand aucun aperçu ne s'affiche.
# Constaté le 23/12/2026 : 0,0018 $ débités par relevé Google à l'envoi, ramenés à 0,0012 $ dans 23 cas sur 30.
# Le manifeste cumule les débits à l'envoi ; la colonne cout de la table releves donne le coût après remboursement.
PRICE = {"google": 0.0012, "apercu_ia": 0.0006, "mode_ia": 0.0012}

# Opérateurs de recherche : DataForSEO multiplie par 5 le prix du relevé Google qui en contient un.
OPERATEURS = re.compile(r"\b(allinanchor|allintext|allintitle|allinurl|cache|define|filetype|id|inanchor|info|intext|"
                        r"intitle|inurl|link|site):", re.I)
PRIX_OPERATEUR = 5

TYPES = ("google", "mode_ia")
ENDPOINTS = {"google": "serp/google/organic", "mode_ia": "serp/google/ai_mode"}
LABELS = {"google": "Résultats Google et aperçus IA", "mode_ia": "Mode IA"}
APPAREILS = {"ordinateur": "desktop", "mobile": "mobile"}
OFFRES = ("synthese", "etude", "diagnostic", "suivi")
PHASES = ("aucune", "avant", "apres")
ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{1,59}")
MAX_REQUETES = 1000

OK, NO_RESULTS = 20000, 40102  # 40102 : la page existe mais n'affiche aucun résultat, relevé valable


# --------------------------------------------------------------------------- #
# Recherches de l'étude
# --------------------------------------------------------------------------- #
def requete_id(texte: str) -> str:
    """Identifiant stable d'une étude à l'autre. Les accents comptent : Google distingue les deux saisies."""
    return hashlib.sha256(texte.lower().encode("utf-8")).hexdigest()[:12]


def make_requetes(rows: list[dict]) -> list[dict]:
    out: dict[str, dict] = {}
    for r in rows:
        texte = re.sub(r"\s+", " ", (r.get("texte") or "").replace("’", "'")).strip()
        if not texte:
            continue
        if len(texte) > 700:
            sys.exit(f"Recherche trop longue (700 caractères au plus) : {texte[:80]}…")
        out.setdefault(requete_id(texte), {
            "requete_id": requete_id(texte), "texte": texte,
            **{k: (r.get(k) or "").strip() or None for k in ("domaine", "theme", "sous_theme", "validee_le")}})
    for r in out.values():
        if r["validee_le"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["validee_le"]):
            sys.exit(f"validee_le attendu au format AAAA-MM-JJ : {r['validee_le']} ({r['texte']})")
    return [{**r, "ordre": i} for i, r in enumerate(out.values(), 1)]


def requetes_from_csv(path: str) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        header = f.readline()
        f.seek(0)
        delimiter = max(",;\t", key=header.count)
        reader = csv.DictReader(f, delimiter=delimiter)
        if "texte" not in (reader.fieldnames or []):
            sys.exit(f"{path} : colonne « texte » absente (colonnes lues : {reader.fieldnames})")
        return list(reader)


def requetes_from_collecte(a) -> list[dict]:
    """Recherches les plus demandées d'une collecte famille A, limitées aux liens forts avec une notion."""
    from google.cloud import bigquery
    P = bigquery.ScalarQueryParameter
    ds = f"{a.project}.univers_mots_cles"
    sql = f"""
      SELECT k.keyword AS texte,
             ARRAY_AGG(n.libelle_notion ORDER BY n.search_volume_strong DESC, n.libelle_notion LIMIT 1)[OFFSET(0)] AS theme
      FROM `{ds}.keywords` k
      JOIN `{ds}.keyword_notions` l ON l.run_id = k.run_id AND l.keyword_norm = k.keyword_norm AND l.contains_seed
      JOIN `{ds}.notions` n ON n.run_id = l.run_id AND n.notion_id = l.notion_id
      WHERE k.run_id = @run_id AND k.in_scope
        AND (@filtre = '' OR REGEXP_CONTAINS(LOWER(n.libelle_notion), LOWER(@filtre)))
      GROUP BY k.keyword, k.search_volume
      ORDER BY k.search_volume DESC, texte
      LIMIT @top"""
    # Pas d'emplacement imposé : BigQuery le déduit du jeu de données (US), distinct de celui des études.
    job = bigquery.Client(project=a.project).query(sql, job_config=bigquery.QueryJobConfig(query_parameters=[
        P("run_id", "STRING", a.collecte), P("filtre", "STRING", a.filtre or ""), P("top", "INT64", a.top)]))
    return [{"texte": r["texte"], "theme": r["theme"]} for r in job.result()]


def load_requetes(a) -> list[dict]:
    if a.requetes_csv:
        rows = requetes_from_csv(a.requetes_csv)
    elif a.requetes:
        rows = [dict(zip(("texte", "theme"), t.split("|", 1))) for t in a.requetes.split(";")]
    elif a.collecte:
        rows = requetes_from_collecte(a)
    else:
        sys.exit(f"L'étude « {a.etude} » n'existe pas encore : indiquez ses recherches avec --requetes-csv, "
                 "--requetes ou --collecte.")
    out = make_requetes([{**r, "domaine": r.get("domaine") or a.domaine} for r in rows])
    if not out:
        sys.exit("Aucune recherche trouvée.")
    if len(out) > MAX_REQUETES:
        sys.exit(f"{len(out)} recherches : {MAX_REQUETES} au plus par étude.")
    return out


# --------------------------------------------------------------------------- #
# Lecture des réponses de l'API (utilisée aussi par releves_visibilite_bq.py)
# --------------------------------------------------------------------------- #
def site_of(domain: str | None, url: str | None = None) -> str | None:
    """« www.Exemple.fr » -> « exemple.fr ». Les autres sous-domaines sont conservés."""
    d = domain or (re.sub(r"^[a-z]+://", "", url, flags=re.I).split("/")[0].split("?")[0] if url else "")
    return re.sub(r"^www\.", "", d.strip().lower().split(":")[0]) or None


def items_of(doc: dict) -> list[dict]:
    return [it for res in doc.get("result") or [] for it in res.get("items") or [] if it]


def releve_ok(doc: dict | None) -> bool:
    return bool(doc) and doc.get("status_code") in (OK, NO_RESULTS)


def releve_le(doc: dict) -> str:
    """Heure de consultation de Google donnée par DataForSEO, sinon heure de réception."""
    for res in doc.get("result") or []:
        m = re.fullmatch(r"(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) ([+-]\d\d:\d\d)", res.get("datetime") or "")
        if m:
            return f"{m[1]}T{m[2]}{m[3]}"
    return doc["collected_at"]


# Balises ajoutées par DataForSEO autour des passages surlignés, dans la langue de la page.
SURLIGNAGE = re.compile(r"`?[ \t]*\[(?:Highlight (?:start|end)|(?:Début|Fin) de la mise en surbrillance)\][ \t]*`?")


def ai_text(item: dict) -> str | None:
    """Texte complet de la réponse : le markdown global, sinon les blocs mis bout à bout."""
    text = item.get("markdown")
    if not text:
        parts = [b.get("markdown") or "\n".join(x for x in (b.get("title"), b.get("text")) if x)
                 for b in item.get("items") or [] if b]
        text = "\n\n".join(p for p in parts if p) or item.get("text")
    return re.sub(r"[ \t]{2,}", " ", SURLIGNAGE.sub(" ", text)) if text else None


def ai_sources(item: dict) -> list[dict]:
    """Sources citées, une fois chacune, dans l'ordre : liste globale, puis celles des blocs."""
    out: dict[str, dict] = {}

    def add(refs) -> None:
        for r in refs or []:
            site = site_of(r.get("domain"), r.get("url"))
            if site:
                out.setdefault(r.get("url") or site, {"site": site, "url": r.get("url"),
                                                      "titre": r.get("title") or r.get("source")})

    def walk(node: dict) -> None:
        add(node.get("references"))
        for child in node.get("items") or []:
            if isinstance(child, dict):
                walk(child)
    walk(item)
    return [{"ordre": i, **s} for i, s in enumerate(out.values(), 1)]


def ai_answer(doc: dict) -> dict | None:
    """Réponse de l'IA d'un relevé (aperçu ou Mode IA), ou None si aucune ne s'affiche."""
    for it in items_of(doc):
        if it.get("type") == "ai_overview":
            return {"texte": ai_text(it), "sources": ai_sources(it)}
    return None


def serp_rows(doc: dict) -> list[dict]:
    """Sites affichés : résultats naturels, extrait optimisé, cabinets locaux, questions associées."""
    rows = []
    for it in items_of(doc):
        typ = it.get("type")
        base = {"type": typ, "rank_group": it.get("rank_group"), "rank_absolute": it.get("rank_absolute")}
        if typ in ("organic", "featured_snippet", "local_pack"):
            rows.append({**base, "site": site_of(it.get("domain"), it.get("url")), "url": it.get("url"),
                         "titre": it.get("title"), "question": None})
        elif typ == "people_also_ask":
            for q in it.get("items") or []:
                # Réponse rédigée par l'IA : pas de site unique, seule la question est gardée.
                ans = next((e for e in q.get("expanded_element") or [] if e and e.get("url")), {})
                rows.append({**base, "site": site_of(ans.get("domain"), ans.get("url")), "url": ans.get("url"),
                             "titre": ans.get("title"), "question": q.get("title")})
    return rows


# --------------------------------------------------------------------------- #
# Passage
# --------------------------------------------------------------------------- #
def build_jobs(etude: dict) -> dict[str, dict[str, dict]]:
    """{type: {nom_fichier: tâche DataForSEO}} ; le nom est « <requete_id>_<appareil> »."""
    base = {"location_code": etude["location_code"], "language_code": langue_google(etude["langue"])}
    ia = {**base, "language_code": langue_ia(etude["langue"], etude["location_code"])}
    jobs: dict[str, dict[str, dict]] = {t: {} for t in TYPES}
    for r in etude["requetes"]:
        for app in etude["appareils"]:
            jobs["google"][f"{r['requete_id']}_{app}"] = {
                **base, "keyword": api_keyword(r["texte"]), "device": APPAREILS[app], "depth": etude["profondeur"],
                "load_async_ai_overview": True}
    # Mode IA : un seul appareil (ordinateur, valeur par défaut de l'API), sur les premières recherches.
    for r in etude["requetes"][:etude["mode_ia_max"]]:
        jobs["mode_ia"][f"{r['requete_id']}_ordinateur"] = {**ia, "keyword": api_keyword(r["texte"])}
    return jobs


def api_keyword(texte: str) -> str:
    """DataForSEO décode le champ keyword : « % » et « + » doivent être encodés pour rester tels quels."""
    return texte.replace("%", "%25").replace("+", "%2B")


def job_price(typ: str, task: dict) -> float:
    if typ == "mode_ia":
        return PRICE["mode_ia"]
    base = PRICE["google"] * -(-task["depth"] // 10) + PRICE["apercu_ia"]
    return base * (PRIX_OPERATEUR if OPERATEURS.search(task["keyword"]) else 1)


def synthese(store: Store, etude: dict, jobs: dict[str, dict]) -> dict:
    """Premiers constats du passage, pour la console. Les calculs de référence sont les vues BigQuery."""
    out = {"etude": etude["etude_id"], "passage": store.local.name, "recherches": len(etude["requetes"]),
           "types": {}, "top_google": [], "top_cites": []}
    vus: dict[str, set] = {}
    cites: dict[str, set] = {}
    for typ in TYPES:
        s = {"releves": len(jobs[typ]), "valables": 0, "avec_ia": 0}
        for name in track(jobs[typ], f"Synthèse : {LABELS[typ]}"):
            doc = store.read(f"{typ}/{name}.json")
            if not releve_ok(doc):
                continue
            s["valables"] += 1
            rid = name.split("_")[0]
            ia = ai_answer(doc)
            if ia:
                s["avec_ia"] += 1
                for src in ia["sources"]:
                    cites.setdefault(src["site"], set()).add(rid)
            if typ == "google":
                for r in serp_rows(doc):
                    if r["type"] == "organic" and r["site"] and (r["rank_group"] or 99) <= 10:
                        vus.setdefault(r["site"], set()).add(rid)
        out["types"][typ] = s
    for key, d in (("top_google", vus), ("top_cites", cites)):
        out[key] = [[site, len(ids)] for site, ids in sorted(d.items(), key=lambda x: (-len(x[1]), x[0]))[:15]]
    return out


def check_bucket(bucket, location: str) -> None:
    """Avant toute dépense : le bucket doit exister, au même endroit que le jeu de données."""
    from google.api_core.exceptions import Forbidden, NotFound
    try:
        bucket.reload()
    except NotFound:
        sys.exit(f"Le bucket gs://{bucket.name} n'existe pas. Créez-le une fois pour toutes :\n"
                 f"  gcloud storage buckets create gs://{bucket.name} --location={location.lower()} "
                 f"--uniform-bucket-level-access")
    except Forbidden:
        return  # droit storage.buckets.get absent : l'écriture d'etude.json, avant toute dépense, tranchera
    if (bucket.location or "").upper() != location.upper():
        sys.exit(f"gs://{bucket.name} est situé en {bucket.location}, les études en {location} : BigQuery ne pourrait "
                 "pas charger les relevés. Changez --bucket ou --bq-location.")


def new_etude(a) -> dict:
    if not a.location:
        sys.exit("Nouvelle étude : indiquez son lieu avec --location (code DataForSEO, ex. 1006410 pour Lyon).")
    requetes = load_requetes(a)
    if a.mode_ia_max and not langue_ia(a.lang, a.location):
        log(f"Le Mode IA de Google n'existe pas dans cette langue ({a.lang}) : il ne sera pas relevé.")
        a.mode_ia_max = 0
    appareils = list(dict.fromkeys(a.appareils.split(",")))
    return {"etude_id": a.etude, "creee_le": now_iso(), "client_no": a.client_no or None, "offre": a.offre,
            "secteur": a.secteur, "domaine": a.domaine or None, "location_code": a.location, "langue": a.lang, "appareils": appareils,
            "profondeur": a.profondeur, "mode_ia_max": min(a.mode_ia_max, len(requetes)), "requetes": requetes}


def cmd_collect(a) -> None:
    bucket = None
    if not a.no_gcs:
        bucket = gcs_client(a.project).bucket(a.bucket.removeprefix("gs://").strip("/"))
        check_bucket(bucket, a.bq_location)
    prefix = a.prefix.strip("/")
    root = Store(Path(a.out), a.etude, bucket, prefix)
    etude = root.read("etude.json")
    creation = etude is None
    if creation:
        if a.passage:
            sys.exit(f"--passage reprend un passage existant, mais l'étude « {a.etude} » est introuvable dans {root.uri}")
        etude = new_etude(a)
    else:
        log(f"Étude « {a.etude} » : figée le {etude['creee_le'][:10]}, {len(etude['requetes'])} recherches ; "
            "les réglages d'étude donnés ici (recherches, lieu, appareils…) sont ignorés")

    passage = a.passage or a.nouveau_passage or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    store = Store(Path(a.out) / a.etude, passage, bucket, f"{prefix}/{a.etude}")
    manifest = store.read("manifest.json")
    if a.passage and not manifest:
        sys.exit(f"Passage {a.passage} introuvable dans {root.uri}")
    manifest = manifest or {"etude_id": a.etude, "passage": passage, "phase": a.phase, "started_at": now_iso(),
                            "finished_at": None, "total_cost": 0.0, "couts": {}}

    jobs = build_jobs(etude)
    # Reprise : les relevés en erreur sont refaits, les relevés valables conservés.
    redo = {t: {k for k in jobs[t] if a.passage and store.exists(f"{t}/{k}.json")
                and not releve_ok(store.read(f"{t}/{k}.json"))} for t in TYPES}
    # Une tâche en file est déjà payée : elle est seulement récupérée.
    queued = {t: (store.read(f"{t}/_tasks.json", {}) if a.passage else {}) for t in TYPES}
    todo = {t: [k for k in jobs[t] if k in redo[t]
                or not (a.passage and (k in queued[t] or store.exists(f"{t}/{k}.json")))] for t in TYPES}
    couts = {t: sum(job_price(t, jobs[t][k]) for k in todo[t]) for t in TYPES}
    total, spent = sum(couts.values()), manifest["total_cost"]

    log(f"\nPassage {passage} · lieu {etude['location_code']} · {', '.join(etude['appareils'])} · {store.uri}")
    for t in TYPES:
        log(f"  {LABELS[t]:<34}{len(todo[t]):>6} relevé(s)  ≤ {couts[t]:.2f} $")
    log(f"  {'Total du passage (au plus)':<34}{'':>6}            ≤ {total:.2f} $  (plafond {a.max_cost:.2f} $)")
    if etude["offre"] != "synthese" and creation:
        log(f"  Pour trois passages : ≤ {3 * total:.2f} $")
    log("")
    store.local.mkdir(parents=True, exist_ok=True)
    (store.local / "estimate.json").write_text(json.dumps({
        "etude": a.etude, "creation": creation, "recherches": len(etude["requetes"]), "total": round(total, 4),
        "spent": spent, "rows": [[LABELS[t], len(todo[t]), round(couts[t], 4)] for t in TYPES],
        "sample": [r["texte"] for r in etude["requetes"][:12]]}, ensure_ascii=False), encoding="utf-8")
    if a.dry_run:
        return
    login, pwd = os.getenv("DATAFORSEO_LOGIN"), os.getenv("DATAFORSEO_PASSWORD")
    if not (login and pwd):
        sys.exit("Définissez DATAFORSEO_LOGIN et DATAFORSEO_PASSWORD.")

    api = DataForSEO(login, pwd, a.max_cost, spent=spent)
    resume = f"--etude {a.etude} --passage {passage}"
    try:
        api.guard(total)  # tout ou rien : un passage partiel ne serait pas comparable
        if creation:
            root.write("etude.json", etude)
        store.write("manifest.json", manifest)
        for t in TYPES:
            before = api.spent
            try:
                run_queue(api, store, t, f"{ENDPOINTS[t]}/task_post", f"{ENDPOINTS[t]}/task_get/advanced",
                          f"{ENDPOINTS[t]}/live/advanced", jobs[t], a, redo=redo[t], phase=LABELS[t], step=t)
            finally:
                manifest["couts"][t] = round(manifest["couts"].get(t, 0) + api.spent - before, 5)
                manifest["total_cost"] = round(api.spent, 5)
                store.write("manifest.json", manifest)
    except BudgetExceeded as exc:
        log(f"\n⛔ {exc}\n   Augmentez --max-cost" + (f", puis reprenez avec {resume}." if spent else "."))
        sys.exit(2)
    except ApiFatal as exc:
        log(f"\n⛔ DataForSEO a refusé la suite : {exc}.\n   Une fois le problème réglé, reprenez avec {resume} : "
            "ce qui est déjà collecté ne sera pas repayé.")
        sys.exit(3)
    except RuntimeError as exc:
        log(f"\n⛔ {exc}\n   Reprenez avec {resume}.")
        sys.exit(4)

    res = synthese(store, etude, jobs)
    rates = sum(s["releves"] - s["valables"] for s in res["types"].values())
    manifest.update(finished_at=now_iso(), releves_en_erreur=rates)
    store.write("manifest.json", manifest)
    (store.local / "synthese.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    for t, s in res["types"].items():
        log(f"  {LABELS[t]:<34}{s['valables']}/{s['releves']} relevés valables, réponse de l'IA dans {s['avec_ia']}")
    if rates:
        log(f"  ⚠ {rates} relevé(s) en erreur : pour les refaire, {resume}")
    log(f"\n✔ Passage {passage} terminé · coût {api.spent:.4f} $ · {store.uri}")
    log(f"  Chargement BigQuery : python3 releves_visibilite_bq.py {a.etude}/{passage}")


# --------------------------------------------------------------------------- #
def main() -> None:
    p = argparse.ArgumentParser(description="Relevés de visibilité : résultats Google, aperçus IA, Mode IA")
    p.add_argument("--etude", required=True, help="identifiant de l'étude, ex. travail-lyon")
    p.add_argument("--passage", help="reprendre un passage interrompu (AAAAMMJJ-HHMMSS)")
    p.add_argument("--nouveau-passage", help=argparse.SUPPRESS)  # identifiant choisi par run_action.py
    p.add_argument("--phase", choices=PHASES, default="aucune", help="diagnostic : passage avant ou après le changement")

    g = p.add_argument_group("création de l'étude (ignoré si elle existe déjà)")
    src = g.add_mutually_exclusive_group()
    src.add_argument("--requetes-csv", help="CSV : texte, et au choix domaine, theme, sous_theme, validee_le")
    src.add_argument("--requetes", help="« recherche » ou « recherche | thème », séparées par des points-virgules")
    src.add_argument("--collecte", help="run_id d'une collecte famille A : prend ses recherches les plus demandées")
    g.add_argument("--filtre", help="avec --collecte : expression régulière sur le libellé des notions")
    g.add_argument("--top", type=int, default=100, help="avec --collecte : nombre de recherches")
    g.add_argument("--secteur", default="Droit", help="secteur d'activité")
    g.add_argument("--domaine", help="domaine au sein du secteur, ex. droit du travail")
    g.add_argument("--location", type=int, help="location_code DataForSEO (1006410 = Lyon, 2250 = France)")
    g.add_argument("--lang", default="fr")
    g.add_argument("--appareils", default="ordinateur,mobile")
    g.add_argument("--profondeur", type=int, default=10, help="nombre de résultats Google (10 à 100)")
    g.add_argument("--mode-ia-max", type=int, default=MAX_REQUETES,
                   help="Mode IA sur les N premières recherches seulement (0 = aucun)")
    g.add_argument("--offre", choices=OFFRES, default="etude")
    g.add_argument("--client-no", help="numéro de client, jamais un nom")

    p.add_argument("--max-cost", type=float, default=5.0, help="plafond de dépense du passage, en dollars")
    p.add_argument("--dry-run", action="store_true", help="afficher l'estimation et s'arrêter")
    p.add_argument("--live", action="store_true", help="réponse immédiate, plus chère que l'estimation affichée")
    p.add_argument("--queue-timeout", type=int, default=5400, help="attente max de la file standard, par type (s)")
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT", DEFAULT_GCP_PROJECT))
    p.add_argument("--bucket", default=os.getenv("VANTEDGE_BUCKET") or DEFAULT_BUCKET)
    p.add_argument("--bq-location", default=os.getenv("VANTEDGE_LOCATION") or DEFAULT_LOCATION,
                   help="emplacement du bucket et du jeu de données (EU, ou europe-west9 pour Paris)")
    p.add_argument("--prefix", default=DEFAULT_PREFIX)
    p.add_argument("--out", default=DEFAULT_OUT, help="copie locale")
    p.add_argument("--no-gcs", action="store_true", help="stockage local uniquement")
    a = p.parse_args()
    if not ID_RE.fullmatch(a.etude):
        p.error("--etude : minuscules sans accent, chiffres et tirets (2 à 60 caractères)")
    if any(x and not re.fullmatch(r"\d{8}-\d{6}", x) for x in (a.passage, a.nouveau_passage)):
        p.error("--passage : format AAAAMMJJ-HHMMSS")
    if set(a.appareils.split(",")) - set(APPAREILS):
        p.error("--appareils : ordinateur, mobile ou les deux séparés par une virgule")
    if not 10 <= a.profondeur <= 100:
        p.error("--profondeur : de 10 à 100")
    if a.mode_ia_max < 0 or a.top < 1:
        p.error("--mode-ia-max et --top : valeurs positives")
    if a.client_no and not re.fullmatch(r"[A-Za-z0-9-]*\d[A-Za-z0-9-]*", a.client_no):
        p.error("--client-no : un numéro, pas un nom (aucune donnée personnelle dans les études)")
    cmd_collect(a)


if __name__ == "__main__":
    main()
