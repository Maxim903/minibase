#!/usr/bin/env python3
"""
univers_mots_cles.py — Famille A : construire l'univers de mots-clés à partir des notions juridiques.

Collectes (document « Données DataForSEO à collecter », famille A) :
  A1  Formulations d'une notion   Labs : Keyword Suggestions, Related Keywords, Keyword Ideas (live)
  A2  Suggestions de recherche    SERP : Google Autocomplete (file standard)
  A4  Volumes et CPC officiels    Keywords Data : Google Ads Search Volume (file standard, 1 000 mots-clés/tâche)
  A3  Intention de recherche      Labs : Search Intent (live, 1 000 mots-clés/tâche)
  A5  Historique des volumes      Labs : Historical Keyword Data (live, 700 mots-clés/tâche)

Ordre réel : A1 + A2 (une tâche par notion) -> univers dédoublonné -> A4 sur tout l'univers (le moins
cher par mot-clé) -> filtre de volume (--min-volume) -> A3 et A5 seulement sur les mots-clés retenus.

Règles appliquées :
  - Tout est daté et conservé : chaque réponse brute est écrite dans
      gs://minibase/univers_mots_cles/<run_id>/{a1,a2,a3,a4,a5}/…json  (+ copie locale)
  - Reprise : relancer avec --run-id <run_id> reprend là où l'exécution s'est arrêtée, sans repayer
    ce qui est déjà collecté (tâches en file comprises).
  - Budget : --max-cost (défaut 25 $) bloque toute étape dont le coût estimé ferait dépasser le
    plafond ; --dry-run affiche l'estimation sans rien appeler.

Usage :
  # 1. Estimer
  python3 univers_mots_cles.py --max-notions 300 --dry-run
  # 2. Collecter (notions lues dans BigQuery, ou --notions-csv fichier.csv)
  python3 univers_mots_cles.py --max-notions 300 --max-cost 25
  # 3. Reprendre une exécution interrompue
  python3 univers_mots_cles.py --run-id 20261206-101500 --max-cost 40
  # 4. Charger dans BigQuery : script séparé
  python3 univers_mots_cles_bq.py gs://minibase/univers_mots_cles/20261206-101500

Variables : DATAFORSEO_LOGIN, DATAFORSEO_PASSWORD ; identifiants Google par défaut pour GCS/BigQuery.
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import math
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from keyword_360 import DEFAULT_GCP_PROJECT, DEFAULT_GCS_BUCKET, gcs_client, normalize
from lieux import FRANCE, langue_ads, langue_google, verifier_labs
from progress import Counter, progress, track

API_BASE = os.getenv("DATAFORSEO_API", "https://api.dataforseo.com/v3")  # surcharge : tests
DEFAULT_PREFIX = "univers_mots_cles"
DEFAULT_OUT = "resultats/univers_mots_cles"
# Référentiel saisi par l'équipe dans la console (onglet « Notions ») : la source des collectes.
# L'ancienne taxonomie reste utilisable : --notions-bq test-barometre-juridique.taximonie_juridique.notions_juridiques
DEFAULT_NOTIONS_TABLE = "test-barometre-juridique.referentiel.notions"

# Prix unitaires (DataForSEO, déc. 2026, file standard) : servent aux estimations.
# Le coût réel est celui renvoyé par l'API et cumulé dans manifest.json.
PRICE = {
    "labs_task": 0.012, "labs_item": 0.00012,   # A1, A3, A5
    "autocomplete_task": 0.0006,                # A2 (file standard)
    "ads_task": 0.06,                           # A4 (file standard, jusqu'à 1 000 mots-clés)
}
ADS_BATCH, INTENT_BATCH, HISTORY_BATCH, POST_CHUNK = 1000, 1000, 700, 100

INTENT_FR = {"informational": "informationnel", "commercial": "commercial",
             "transactional": "transactionnel", "navigational": "navigationnel"}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# --------------------------------------------------------------------------- #
# Client DataForSEO : live, file standard, suivi du coût et plafond
# --------------------------------------------------------------------------- #
class BudgetExceeded(RuntimeError):
    pass


class ApiFatal(RuntimeError):
    """Refus qui vaudra pour tous les appels suivants (crédit épuisé, identifiants refusés) : on arrête tout."""


FATAL_HTTP = {401: "identifiants DataForSEO refusés", 402: "crédit DataForSEO épuisé",
              403: "accès DataForSEO refusé"}


# Codes 401xx et 402xx qui ne sont pas des refus d'accès ou de crédit (docs.dataforseo.com/v3/appendix/errors).
PASSAGERS = {40101, 40103, 40202, 40209}            # panne du moteur, échec d'exécution, trop de requêtes : à réessayer
SANS_REFUS = PASSAGERS | {40102, 40105, 40106, 40107}  # aucun résultat, tâche effacée, résultat partiel, délai dépassé


def fatal_status(code) -> bool:
    """Refus d'accès (401xx) ou de crédit (402xx) qui vaudra pour tous les appels suivants."""
    return isinstance(code, int) and 40100 <= code < 40300 and code not in SANS_REFUS


class DataForSEO:
    def __init__(self, login: str, password: str, max_cost: float, spent: float = 0.0):
        token = base64.b64encode(f"{login}:{password}".encode()).decode()
        self.headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}
        self.max_cost = max_cost
        self.spent = spent
        self.engage = 0.0  # coût prévu des appels en cours : des appels simultanés ne dépassent pas le plafond
        self._lock = threading.Lock()

    def _request(self, endpoint: str, body=None, retries: int = 4) -> dict:
        url = f"{API_BASE}/{endpoint}"
        data = None if body is None else json.dumps(body).encode()
        for attempt in range(1, retries + 1):
            try:
                req = urllib.request.Request(url, data=data, headers=self.headers,
                                             method="GET" if body is None else "POST")
                with urllib.request.urlopen(req, timeout=300) as resp:
                    payload = json.loads(resp.read().decode())
                break
            except urllib.error.HTTPError as exc:
                if exc.code in FATAL_HTTP:
                    raise ApiFatal(f"{FATAL_HTTP[exc.code]} (HTTP {exc.code} sur {endpoint})") from exc
                if exc.code < 500 and exc.code != 429 or attempt == retries:
                    raise RuntimeError(f"{endpoint}: HTTP {exc.code}") from exc
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                if attempt == retries:
                    raise RuntimeError(f"{endpoint}: échec réseau ({exc})") from exc
            time.sleep(2 ** attempt)
        if body is not None:  # seuls les POST sont facturés
            with self._lock:
                self.spent += payload.get("cost") or 0
        if fatal_status(payload.get("status_code")):
            raise ApiFatal(f"{payload.get('status_message')} ({payload.get('status_code')} sur {endpoint})")
        if payload.get("status_code") != 20000:
            raise RuntimeError(f"{endpoint}: {payload.get('status_code')} {payload.get('status_message')}")
        return payload

    def guard(self, upcoming: float = 0.0) -> None:
        if self.spent + self.engage + upcoming > self.max_cost:
            raise BudgetExceeded(f"plafond atteint : {self.spent:.2f} $ dépensés, "
                                 f"+{upcoming:.2f} $ prévus > --max-cost {self.max_cost:.2f} $")

    def live(self, endpoint: str, task: dict, prevu: float = 0.0) -> dict:
        """Une tâche live ; renvoie la tâche (status_code, cost, result…). Une panne passagère est réessayée deux fois.
        prevu : coût maximal de l'appel, réservé sur le plafond pendant qu'il est en cours."""
        for attente in (2, 5, None):
            with self._lock:
                self.guard(prevu)
                self.engage += prevu
            try:
                t = self._request(endpoint, [task])["tasks"][0]
            finally:
                with self._lock:
                    self.engage -= prevu
            if t.get("status_code") not in PASSAGERS or attente is None:
                return t
            time.sleep(attente)

    def post(self, endpoint: str, tasks: list[dict]) -> list[dict]:
        """File standard : poste les tâches (par 100) et renvoie les tâches créées."""
        out = []
        for i in range(0, len(tasks), POST_CHUNK):
            self.guard()
            out += self._request(endpoint, tasks[i:i + POST_CHUNK])["tasks"]
        return out

    def get(self, endpoint: str) -> dict:
        return self._request(endpoint)["tasks"][0]


# --------------------------------------------------------------------------- #
# Stockage : copie locale + GCS, lecture pour la reprise
# --------------------------------------------------------------------------- #
class Store:
    def __init__(self, local_root: Path, run_id: str, bucket=None, prefix: str = DEFAULT_PREFIX):
        self.local = local_root / run_id
        self.bucket = bucket
        self.base = f"{prefix.strip('/')}/{run_id}"
        self.uri = f"gs://{bucket.name}/{self.base}/" if bucket else str(self.local) + "/"

    def write(self, name: str, obj) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        path = self.local / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if self.bucket:
            self.bucket.blob(f"{self.base}/{name}").upload_from_string(
                data, content_type="application/json")

    def upload(self, name: str, data: bytes, content_type: str) -> str:
        if not self.bucket:
            raise SystemExit("Le chargement BigQuery passe par GCS : retirez --no-gcs.")
        self.bucket.blob(f"{self.base}/{name}").upload_from_string(data, content_type=content_type)
        return f"gs://{self.bucket.name}/{self.base}/{name}"

    def exists(self, name: str) -> bool:
        if (self.local / name).exists():
            return True
        return bool(self.bucket) and self.bucket.blob(f"{self.base}/{name}").exists()

    def read(self, name: str, default=None):
        path = self.local / name
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        if self.bucket:
            blob = self.bucket.blob(f"{self.base}/{name}")
            if blob.exists():
                data = blob.download_as_bytes()
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)  # cache local
                return json.loads(data)
        return default

    def list(self, folder: str) -> list[str]:
        names = {p.name for p in (self.local / folder).glob("*.json")} if (self.local / folder).exists() else set()
        if self.bucket:
            pre = f"{self.base}/{folder}/"
            names |= {b.name[len(pre):] for b in self.bucket.client.list_blobs(self.bucket, prefix=pre)
                      if b.name.endswith(".json") and "/" not in b.name[len(pre):]}
        return sorted(n for n in names if not n.startswith("_"))


# --------------------------------------------------------------------------- #
# Notions
# --------------------------------------------------------------------------- #
def clean_seed(label: str) -> str:
    """« Faute inexcusable de l'employeur (recours) » -> « faute inexcusable de l'employeur »."""
    s = re.sub(r"\([^)]*\)", " ", label).replace("’", "'")
    s = re.sub(r"[\"«»:;/]+", " ", s)
    return re.sub(r"\s+", " ", s).strip(" -,.").lower()


def load_notions(a) -> list[dict]:
    if a.notions_csv:
        with open(a.notions_csv, encoding="utf-8-sig", newline="") as f:
            sample = f.read(4096)
            f.seek(0)
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            rows = [{"notion_id": r["id_notion"], "libelle_notion": r["libelle_notion"]}
                    for r in csv.DictReader(f, dialect=dialect)]
    else:
        from google.cloud import bigquery
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", a.notions_bq):
            sys.exit("--notions-bq : nom de table invalide")
        client = bigquery.Client(project=a.project)
        # SELECT * : le référentiel a les colonnes requete et actif, l'ancienne taxonomie non.
        rows = []
        for r in client.query(f"SELECT * FROM `{a.notions_bq}`").result():
            if r.get("actif") is False:
                continue  # notion désactivée dans la console
            rows.append({"notion_id": r["id_notion"], "libelle_notion": r["libelle_notion"],
                         "requete": (r.get("requete") or "").strip(), "secteur": r.get("secteur") or "Droit"})
        rows = [r for r in rows if r["secteur"].strip().lower() == a.secteur.strip().lower()]
        if not rows:
            sys.exit(f"Aucune notion active du secteur « {a.secteur} » dans {a.notions_bq} : ajoutez-en dans la console, onglet « Notions ».")
    if a.notion_ids:
        wanted = set(a.notion_ids.split(","))
        rows = [r for r in rows if r["notion_id"] in wanted]
    if a.match:
        rx = re.compile(a.match, re.I)
        rows = [r for r in rows if rx.search(r["libelle_notion"])]
    rows.sort(key=lambda r: (r["libelle_notion"].lower(), r["notion_id"]))
    if a.max_notions:
        rows = rows[: a.max_notions]
    for r in rows:
        # La requête saisie dans le référentiel prime ; sinon le libellé nettoyé.
        r["seed"] = clean_seed(r.get("requete") or r["libelle_notion"])
    return [r for r in rows if r["seed"]]


# --------------------------------------------------------------------------- #
# Extraction des mots-clés
# --------------------------------------------------------------------------- #
def labs_record(kd: dict) -> dict:
    info = kd.get("keyword_info") or {}
    props = kd.get("keyword_properties") or {}
    intent = kd.get("search_intent_info") or {}
    return {"keyword": kd.get("keyword"), "search_volume": info.get("search_volume"),
            "cpc": info.get("cpc"), "competition": info.get("competition"),
            "keyword_difficulty": props.get("keyword_difficulty"),
            "main_intent": intent.get("main_intent")}


def a1_keywords(doc: dict):
    """(source, enregistrement) pour chaque mot-clé d'un fichier A1."""
    for res in doc.get("keyword_suggestions") or []:
        for it in res.get("items") or []:
            yield "suggestions", labs_record(it)
    for res in doc.get("related_keywords") or []:
        for it in res.get("items") or []:
            yield "related", labs_record(it.get("keyword_data") or {})
            for kw in it.get("related_keywords") or []:
                yield "related", {"keyword": kw}
    for res in doc.get("keyword_ideas") or []:
        for it in res.get("items") or []:
            yield "ideas", labs_record(it)


def a2_suggestions(doc: dict):
    for res in doc.get("result") or []:
        for it in res.get("items") or []:
            if it.get("suggestion"):
                yield it


def ads_keyword(kw: str) -> str | None:
    """Google Ads refuse certains caractères, plus de 80 caractères ou de 10 mots."""
    k = re.sub(r"\s+", " ", kw.lower().replace("’", "'")).strip()
    if not k or len(k) > 80 or len(k.split()) > 10 or any(
            not (c.isalnum() or c in "_ '-" or unicodedata.category(c)[0] == "M") for c in k):
        return None
    return k


def build_universe(store: Store, notions: list[dict]) -> dict:
    kws: dict[str, dict] = {}
    links: set[tuple[str, str, str]] = set()

    def add(rec: dict, source: str, notion_id: str):
        kw = (rec.get("keyword") or "").strip()
        norm = normalize(kw)
        if not norm:
            return
        cur = kws.setdefault(norm, {"keyword": kw, "keyword_norm": norm, "sources": set(),
                                    "notion_ids": set(), "labs_search_volume": None, "labs_cpc": None,
                                    "labs_competition": None, "keyword_difficulty": None,
                                    "labs_intent": None})
        cur["sources"].add(source)
        cur["notion_ids"].add(notion_id)
        for src_f, dst_f in (("search_volume", "labs_search_volume"), ("cpc", "labs_cpc"),
                             ("competition", "labs_competition"),
                             ("keyword_difficulty", "keyword_difficulty"),
                             ("main_intent", "labs_intent")):
            if cur[dst_f] is None and rec.get(src_f) is not None:
                cur[dst_f] = rec[src_f]
        links.add((norm, notion_id, source))

    for n in track(notions, "Construction de l'univers de mots-clés", **part("univers")):
        doc = store.read(f"a1/{n['notion_id']}.json") or {}
        for source, rec in a1_keywords(doc):
            add(rec, source, n["notion_id"])
        doc = store.read(f"a2/{n['notion_id']}.json") or {}
        for it in a2_suggestions(doc):
            add({"keyword": it["suggestion"]}, "autocomplete", n["notion_id"])

    items = sorted(kws.values(), key=lambda r: r["keyword_norm"])
    for r in items:
        r["sources"], r["notion_ids"] = sorted(r["sources"]), sorted(r["notion_ids"])
    return {"built_at": now_iso(), "keywords": items,
            "links": [{"keyword_norm": k, "notion_id": n, "source": s} for k, n, s in sorted(links)]}


# --------------------------------------------------------------------------- #
# Étapes de collecte
# --------------------------------------------------------------------------- #
def labs_cost(tasks: int, items: int) -> float:
    return tasks * PRICE["labs_task"] + items * PRICE["labs_item"]


A1_CALLS = ("keyword_suggestions", "related_keywords", "keyword_ideas")
# Position de chaque étape dans la barre d'avancement de la console.
PARTS = {"a1": 1, "a2": 2, "univers": 3, "a4": 4, "a3": 5, "a5": 6, "a6": 7}
DEFAULT_ZONES_TABLE = "test-barometre-juridique.referentiel.zones_dataforseo"
GEO_CHOICES = ("aucune", "departements", "departements_villes")


def part(step: str) -> dict:
    """Vide pour une étape étrangère à la famille A (run_queue sert aussi à releves_visibilite.py)."""
    return {"part": PARTS[step], "parts": len(PARTS)} if step in PARTS else {}
FAILED_A1 = re.compile(r"HTTP 40[123]\b|\b40(?!102)[12]\d\d\b")


def a1_failed(doc: dict | None) -> bool:
    """Fichier A1 sans aucun résultat et dont toutes les erreurs sont des refus d'accès ou de crédit
    (écrit par une version antérieure quand le crédit DataForSEO s'est épuisé) : à recollecter."""
    if not doc:
        return True
    errors = doc.get("errors") or {}
    return (not any(doc.get(k) for k in A1_CALLS) and len(errors) == len(A1_CALLS)
            and all(FAILED_A1.search(str(e)) for e in errors.values()))


def step_a1(api: DataForSEO, store: Store, notions: list[dict], a) -> None:
    existing = [n for n in notions if store.exists(f"a1/{n['notion_id']}.json")]
    failed: set[str] = set()
    if existing:
        log(f"A1 : vérification de {len(existing)} fichier(s) déjà collecté(s)…")
        c = Counter("A1 formulations : vérification des fichiers déjà collectés", len(existing), **part("a1"))

        def check(n: dict) -> bool:
            bad = a1_failed(store.read(f"a1/{n['notion_id']}.json"))
            c.tick()
            return bad
        with ThreadPoolExecutor(max_workers=a.workers) as pool:
            for n, bad in zip(existing, pool.map(check, existing)):
                if bad:
                    failed.add(n["notion_id"])
        if failed:
            log(f"  {len(failed)} notion(s) sans résultat (refus d'accès ou crédit épuisé) : recollectées")
    done_ids = {n["notion_id"] for n in existing} - failed
    todo = [n for n in notions if n["notion_id"] not in done_ids]
    per_notion = labs_cost(3, 3 * a.limit)
    log(f"A1 formulations : {len(todo)} notion(s) à collecter "
        f"(≤ {per_notion * len(todo):.2f} $), {len(notions) - len(todo)} déjà faites")
    base = {"location_code": a.location, "language_code": a.lang}

    def one(n: dict) -> float:
        api.guard(per_notion)
        doc = {"notion_id": n["notion_id"], "seed": n["seed"], "collected_at": now_iso(),
               "errors": {}, "cost": 0.0}
        calls = {
            "keyword_suggestions": ("dataforseo_labs/google/keyword_suggestions/live",
                                    {**base, "keyword": n["seed"], "limit": a.limit,
                                     "include_seed_keyword": True}),
            "related_keywords": ("dataforseo_labs/google/related_keywords/live",
                                 {**base, "keyword": n["seed"], "depth": a.related_depth,
                                  "limit": a.limit, "include_seed_keyword": True}),
            "keyword_ideas": ("dataforseo_labs/google/keyword_ideas/live",
                              {**base, "keywords": [n["seed"]], "limit": a.limit}),
        }
        for name, (endpoint, task) in calls.items():
            try:
                t = api.live(endpoint, {**task, "tag": n["notion_id"]})
                doc["cost"] += t.get("cost") or 0
                if fatal_status(t.get("status_code")):
                    raise ApiFatal(f"{t.get('status_message')} ({t.get('status_code')} sur {endpoint})")
                if t.get("status_code") == 20000:
                    doc[name] = t.get("result") or []
                else:
                    doc[name], doc["errors"][name] = [], f"{t.get('status_code')} {t.get('status_message')}"
            except (ApiFatal, BudgetExceeded):
                raise  # rien n'est écrit : la notion sera reprise
            except RuntimeError as exc:
                doc[name], doc["errors"][name] = [], str(exc)
        store.write(f"a1/{n['notion_id']}.json", doc)
        return doc["cost"]

    done = 0
    c = Counter("A1 formulations (DataForSEO Labs)", len(todo), **part("a1"))
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        futures = [pool.submit(one, n) for n in todo]
        for fut in as_completed(futures):
            try:
                fut.result()
                done += 1
                c.tick(cost=round(api.spent, 2))
                if done % 25 == 0 or done == len(todo):
                    log(f"  A1 {done}/{len(todo)} · {api.spent:.2f} $")
            except (BudgetExceeded, ApiFatal) as exc:
                for f in futures:
                    f.cancel()
                raise exc


def run_queue(api: DataForSEO, store: Store, folder: str, post_endpoint: str, get_endpoint: str,
              live_endpoint: str, jobs: dict[str, dict], a, redo: set[str] = frozenset(),
              phase: str = "", step: str = "a2") -> None:
    """
    jobs : {nom_fichier: tâche}. Chaque résultat est écrit dans <folder>/<nom>.json.
    File standard : les identifiants postés sont mémorisés dans <folder>/_tasks.json pour la reprise.
    """
    todo = {k: t for k, t in jobs.items() if k in redo or not store.exists(f"{folder}/{k}.json")}
    if not todo:
        return

    def save(name: str, task: dict) -> None:
        store.write(f"{folder}/{name}.json", {
            "name": name, "collected_at": now_iso(), "task_id": task.get("id"),
            "status_code": task.get("status_code"), "status_message": task.get("status_message"),
            "cost": task.get("cost"), "data": task.get("data"), "result": task.get("result") or []})

    if a.live:
        c = Counter(phase, len(todo), **part(step))

        def one(item):
            name, task = item
            save(name, api.live(live_endpoint, {**task, "tag": name}))
            c.tick(cost=round(api.spent, 2))
        with ThreadPoolExecutor(max_workers=a.workers) as pool:
            list(pool.map(one, todo.items()))
        return

    posted: dict[str, str] = {k: v for k, v in store.read(f"{folder}/_tasks.json", {}).items() if k not in redo}
    to_post = [(k, t) for k, t in todo.items() if k not in posted]
    for i in range(0, len(to_post), POST_CHUNK):
        progress(f"{phase} : envoi des tâches", i, len(to_post), **part(step))
        chunk = to_post[i:i + POST_CHUNK]
        created = api.post(post_endpoint, [{**t, "tag": k} for k, t in chunk])
        for (k, _), task in zip(chunk, created):
            if task.get("status_code") == 20100:
                posted[k] = task["id"]
            else:
                save(k, task)  # erreur immédiate : conservée telle quelle
        store.write(f"{folder}/_tasks.json", posted)
    pending = {k: tid for k, tid in posted.items() if k in todo}
    log(f"  {folder} : {len(pending)} tâche(s) en file standard, attente des résultats…")

    deadline = time.time() + a.queue_timeout
    wait = 15
    progress(f"{phase} : résultats reçus de la file DataForSEO", len(posted) - len(pending), len(posted),
             force=True, **part(step))
    while pending and time.time() < deadline:
        time.sleep(wait)
        wait = min(60, wait + 15)

        def check(item):
            name, tid = item
            try:
                return name, api.get(f"{get_endpoint}/{tid}")
            except RuntimeError as exc:
                return name, {"status_code": -1, "status_message": str(exc)}

        with ThreadPoolExecutor(max_workers=a.workers) as pool:
            for name, task in pool.map(check, list(pending.items())):
                code = task.get("status_code")
                # Task Created / Task Handed / Task In Queue / réseau : on réessaie
                if code in (20100, 40601, 40602, -1):
                    continue
                save(name, task)
                pending.pop(name)
        log(f"  {folder} : {len(posted) - len(pending)}/{len(posted)} prêtes")
        progress(f"{phase} : résultats reçus de la file DataForSEO", len(posted) - len(pending), len(posted),
                 force=True, cost=round(api.spent, 2), **part(step))
    if pending:
        raise RuntimeError(f"{folder} : {len(pending)} tâche(s) toujours en file après "
                           f"{a.queue_timeout} s ; relancez avec --run-id pour les récupérer (déjà payées)")


def a2_failed(doc: dict | None) -> bool:
    """Fichier A2 écrit avec un refus ou une panne passagère (code 401xx/402xx) : à recollecter."""
    code = (doc or {}).get("status_code")
    return (fatal_status(code) or code in PASSAGERS) and not doc.get("result")


def step_a2(api, store, notions, a) -> None:
    jobs = {n["notion_id"]: {"keyword": n["seed"], "location_code": a.location,
                             "language_code": langue_google(a.lang)} for n in notions}
    existing = [k for k in jobs if store.exists(f"a2/{k}.json")]
    c = Counter("A2 autocomplete : vérification des fichiers déjà collectés", len(existing), **part("a2"))

    def check(k: str) -> bool:
        bad = a2_failed(store.read(f"a2/{k}.json"))
        c.tick()
        return bad
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        redo = {k for k, bad in zip(existing, pool.map(check, existing)) if bad}
    if redo:
        log(f"A2 : {len(redo)} fichier(s) en refus de crédit : recollectés")
    todo = len(jobs) - len(existing) + len(redo)
    log(f"A2 autocomplete : {todo} tâche(s) (≤ {todo * PRICE['autocomplete_task']:.2f} $)")
    api.guard(todo * PRICE["autocomplete_task"])
    run_queue(api, store, "a2", "serp/google/autocomplete/task_post",
              "serp/google/autocomplete/task_get/advanced", "serp/google/autocomplete/live/advanced",
              jobs, a, redo=redo, phase="A2 autocomplete", step="a2")


def batches(items: list[str], size: int) -> list[list[str]]:
    return [items[i:i + size] for i in range(0, len(items), size)]


def step_a4(api, store, universe: dict, a) -> None:
    valid = sorted({k for k in (ads_keyword(r["keyword"]) for r in universe["keywords"]) if k})
    skipped = len(universe["keywords"]) - len(valid)
    jobs = {}
    for loc in a.ads_locations:
        for i, batch in enumerate(batches(valid, ADS_BATCH)):
            jobs[f"{loc}_{i:04d}"] = {"keywords": batch, "location_code": loc,
                                      **langue_ads(a.lang)}
    todo = sum(not store.exists(f"a4/{k}.json") for k in jobs)
    log(f"A4 Google Ads : {len(valid)} mots-clés × {len(a.ads_locations)} zone(s) = {len(jobs)} tâche(s), "
        f"{todo} à faire (≤ {todo * PRICE['ads_task']:.2f} $) ; {skipped} refusés par Google Ads (format)")
    api.guard(todo * PRICE["ads_task"])
    run_queue(api, store, "a4", "keywords_data/google_ads/search_volume/task_post",
              "keywords_data/google_ads/search_volume/task_get",
              "keywords_data/google_ads/search_volume/live", jobs, a, phase="A4 Google Ads", step="a4")


def load_zones(a) -> list[dict]:
    """Zones de l'étape A6 : départements (et grandes villes) du référentiel referentiel.zones_dataforseo."""
    if a.geo == "aucune":
        return []
    if a.geo_zones_file:
        zones = json.loads(Path(a.geo_zones_file).read_text(encoding="utf-8"))
    else:
        from google.cloud import bigquery
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", a.geo_table):
            sys.exit("--geo-table : nom de table invalide")
        client = bigquery.Client(project=a.project)
        try:
            zones = [dict(r) for r in client.query(
                f"SELECT location_code, nom, zone_type, code_departement, code_insee FROM `{a.geo_table}` "
                "WHERE actif ORDER BY zone_type, nom").result()]
        except Exception as exc:
            sys.exit(f"Zones introuvables ({a.geo_table}) : chargez d'abord les référentiels territoriaux "
                     f"(console, action « Référentiels territoriaux », mode charger). Détail : {exc}")
    wanted = {"departement"} | ({"ville"} if a.geo == "departements_villes" else set())
    zones = [z for z in zones if z["zone_type"] in wanted and z.get("actif", True) is not False]
    if not zones:
        sys.exit("Aucune zone active pour l'étape A6.")
    return zones


def geo_keywords(store: Store, universe: dict, a) -> list[str]:
    """Les a.geo_top mots-clés retenus au plus fort volume national, au format accepté par Google Ads."""
    ranked = sorted(in_scope_keywords(store, universe, a),
                    key=lambda r: -max((r.get("_volume") or 0), r.get("labs_search_volume") or 0))
    out = []
    for r in ranked:
        k = ads_keyword(r["keyword"])
        if k and k not in out:
            out.append(k)
        if len(out) >= a.geo_top:
            break
    return out


def a6_zones(store, a, write: bool = True) -> list[dict]:
    """Zones figées au premier passage, complétées des zones devenues actives depuis dans le référentiel
    (ex. la zone d'une commune nouvelle) : une reprise ne paie que ces dernières."""
    frozen = store.read("a6/_zones.json")
    current = load_zones(a)
    if frozen is None:
        zones = current
    else:
        known = {z["location_code"] for z in frozen}
        added = [z for z in current if z["location_code"] not in known]
        if added:
            log("A6 : zone(s) ajoutée(s) au référentiel depuis la collecte : "
                + ", ".join(f"{z['nom']} ({z['location_code']})" for z in added))
        zones = frozen + added
        if not added:
            return frozen
    if write:
        store.write("a6/_zones.json", zones)
    return zones


def step_a6(api, store, universe: dict, a) -> None:
    zones = a6_zones(store, a)
    keywords = store.read("a6/_keywords.json")
    if keywords is None:
        keywords = geo_keywords(store, universe, a)
        store.write("a6/_keywords.json", keywords)
    jobs = {}
    for z in zones:
        for i, batch in enumerate(batches(keywords, ADS_BATCH)):
            jobs[f"{z['location_code']}_{i:02d}"] = {"keywords": batch, "location_code": z["location_code"],
                                                     **langue_ads(a.lang)}
    todo = sum(not store.exists(f"a6/{k}.json") for k in jobs)
    villes = sum(1 for z in zones if z["zone_type"] == "ville")
    log(f"A6 volumes par zone : {len(keywords)} mots-clés × {len(zones)} zone(s) "
        f"({len(zones) - villes} départements, {villes} villes) = {len(jobs)} tâche(s), "
        f"{todo} à faire (≤ {todo * PRICE['ads_task']:.2f} $)")
    api.guard(todo * PRICE["ads_task"])
    run_queue(api, store, "a6", "keywords_data/google_ads/search_volume/task_post",
              "keywords_data/google_ads/search_volume/task_get",
              "keywords_data/google_ads/search_volume/live", jobs, a, phase="A6 volumes par zone", step="a6")


def ads_index(store: Store, location: int) -> dict[str, dict]:
    out = {}
    for name in track(store.list("a4"), "Lecture des volumes Google Ads"):
        if not name.startswith(f"{location}_"):
            continue
        doc = store.read(f"a4/{name}")
        for r in doc.get("result") or []:
            out[normalize(r.get("keyword") or "")] = r
    return out


def in_scope_keywords(store: Store, universe: dict, a) -> list[dict]:
    ads = ads_index(store, a.ads_locations[0])
    kept = []
    for r in universe["keywords"]:
        vol = max((ads.get(r["keyword_norm"]) or {}).get("search_volume") or 0,
                  r["labs_search_volume"] or 0)
        if vol >= a.min_volume:
            kept.append({**r, "_volume": vol})
    return kept


def step_labs_batch(api, store, folder: str, endpoint: str, keywords: list[str], size: int,
                    extra: dict, label: str, a) -> None:
    jobs = {f"{i:04d}": b for i, b in enumerate(batches(keywords, size))}
    todo = {k: b for k, b in jobs.items() if not store.exists(f"{folder}/{k}.json")}
    est = labs_cost(len(todo), sum(len(b) for b in todo.values()))
    log(f"{label} : {len(keywords)} mots-clés, {len(todo)}/{len(jobs)} tâche(s) à faire (≈ {est:.2f} $)")
    api.guard(est)

    c = Counter(label, len(todo), **part(folder))

    def one(item):
        name, batch = item
        task = api.live(endpoint, {"keywords": batch, "language_code": a.lang, **extra, "tag": name})
        store.write(f"{folder}/{name}.json", {
            "name": name, "collected_at": now_iso(), "task_id": task.get("id"),
            "status_code": task.get("status_code"), "status_message": task.get("status_message"),
            "cost": task.get("cost"), "keywords": batch, "result": task.get("result") or []})
        c.tick(cost=round(api.spent, 2))

    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        list(pool.map(one, todo.items()))


# --------------------------------------------------------------------------- #
# Estimation
# --------------------------------------------------------------------------- #
def estimate(store: Store, notions: list[dict], a) -> list[tuple[str, int, float, str]]:
    # Fichier absent ou écrit avec un refus de crédit : la notion sera (re)collectée et payée.
    c = Counter("Estimation : lecture des fichiers déjà collectés", len(notions))

    def todo(n: dict) -> tuple[bool, bool]:
        a1 = store.exists(f"a1/{n['notion_id']}.json")
        a2 = store.exists(f"a2/{n['notion_id']}.json")
        out = (not a1 or a1_failed(store.read(f"a1/{n['notion_id']}.json")),
               not a2 or a2_failed(store.read(f"a2/{n['notion_id']}.json")))
        c.tick()
        return out
    with ThreadPoolExecutor(max_workers=max(a.workers, 16)) as pool:
        flags = list(pool.map(todo, notions))
    n_a1 = sum(f[0] for f in flags)
    n_a2 = sum(f[1] for f in flags)
    a.a1_redo = sum(f[0] and store.exists(f"a1/{n['notion_id']}.json") for f, n in zip(flags, notions))
    universe = store.read("universe.json")
    if universe:
        k, how = len(universe["keywords"]), "univers réel"
    else:
        # ~ 3 × limit mots-clés bruts par notion, dont environ la moitié de doublons
        k, how = int(len(notions) * 3 * a.limit * 0.5), "hypothèse : 50 % de doublons"
    k_scope = int(k * 0.5) if not universe else len(in_scope_keywords(store, universe, a))
    rows = [
        ("A1 formulations (3 endpoints Labs)", n_a1, labs_cost(3 * n_a1, 3 * a.limit * n_a1), "plafond"),
        ("A2 autocomplete", n_a2, n_a2 * PRICE["autocomplete_task"], ""),
        ("A4 Google Ads", k, math.ceil(k / ADS_BATCH) * len(a.ads_locations) * PRICE["ads_task"], how),
        ("A3 intention", k_scope, labs_cost(math.ceil(k_scope / INTENT_BATCH), k_scope),
         "après filtre de volume" + ("" if universe else " (hypothèse : 50 %)")),
        ("A5 historique", k_scope, labs_cost(math.ceil(k_scope / HISTORY_BATCH), k_scope), ""),
    ]
    if a.geo != "aucune":
        zones = a6_zones(store, a, write=False)
        frozen = store.read("a6/_keywords.json")
        n_kw = len(frozen) if frozen else min(a.geo_top, k_scope)
        jobs = len(zones) * math.ceil(n_kw / ADS_BATCH)
        done = len([n for n in store.list("a6") if not n.startswith("_")]) if store.exists("a6/_zones.json") else 0
        villes = sum(1 for z in zones if z["zone_type"] == "ville")
        rows.append(("A6 volumes par zone (Google Ads)", n_kw * len(zones),
                     max(0, jobs - done) * PRICE["ads_task"],
                     f"{n_kw} mots-clés × {len(zones) - villes} départements + {villes} villes"))
    steps = set(a.steps.split(","))
    # Étapes non demandées : rien ne sera dépensé pour elles.
    rows = [(n, v, c if (n[:2].lower() in steps) else 0.0, note if n[:2].lower() in steps else "non demandée")
            for n, v, c, note in rows]
    return rows


# --------------------------------------------------------------------------- #
# Commande collect
# --------------------------------------------------------------------------- #
def keep_collected(store: Store, manifest: dict, notions: list[dict], a) -> list[dict]:
    """Réduit une collecte interrompue aux notions dont A1 a réellement abouti : le reste n'est
    jamais collecté. La liste initiale est conservée dans notions_initial.json."""
    c = Counter("Tri des notions déjà collectées", len(notions))

    def good(n: dict) -> bool:
        ok = store.exists(f"a1/{n['notion_id']}.json") and not a1_failed(store.read(f"a1/{n['notion_id']}.json"))
        c.tick()
        return ok
    with ThreadPoolExecutor(max_workers=max(a.workers, 16)) as pool:
        ok = list(pool.map(good, notions))
    kept = [n for n, good in zip(notions, ok) if good]
    log(f"Collecte limitée aux notions déjà collectées : {len(kept)} gardée(s) sur {len(notions)}, "
        f"{len(notions) - len(kept)} abandonnée(s) (aucun appel payant pour elles)")
    if not kept:
        sys.exit("Aucune notion n'a de résultat A1 dans cette collecte : rien à récupérer.")
    if len(kept) < len(notions) and not a.dry_run:
        if not store.exists("notions_initial.json"):
            store.write("notions_initial.json", notions)
        store.write("notions.json", kept)
        manifest["kept_collected"] = {"at": now_iso(), "kept": len(kept), "dropped": len(notions) - len(kept)}
        store.write("manifest.json", manifest)
    return kept


def cmd_collect(a) -> None:
    run_id = a.run_id or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    bucket = None if a.no_gcs else gcs_client(a.project).bucket(a.bucket.removeprefix("gs://").strip("/"))
    store = Store(Path(a.out), run_id, bucket, a.prefix)

    manifest = store.read("manifest.json")
    if manifest:  # reprise : mêmes notions et mêmes paramètres qu'au départ
        notions = store.read("notions.json")
        p = manifest["params"]
        for k in ("location", "lang", "limit", "related_depth", "min_volume", "ads_locations"):
            setattr(a, k, p[k])
        a.secteur = p.get("secteur") or "Droit"
        log(f"Reprise de {run_id} : {len(notions)} notions, {manifest['total_cost']:.2f} $ déjà dépensés")
        if a.keep_collected:
            notions = keep_collected(store, manifest, notions, a)
    else:
        # Le pays d'abord (il sert au filtre de volume), puis les villes demandées en plus.
        a.ads_locations = list(dict.fromkeys([a.location, *a.ads_locations]))
        if a.keep_collected:
            sys.exit(f"--keep-collected sert à terminer une collecte existante : {run_id} est introuvable dans {store.uri}.")
        notions = load_notions(a)
        if not notions:
            filtres = ", ".join(f"{k}={v!r}" for k, v in (("match", a.match), ("notion_ids", a.notion_ids))
                                if v) or "aucun"
            sys.exit(f"Aucune notion sélectionnée (filtres : {filtres}). Le filtre porte sur le libellé "
                     "des notions de la taxonomie (ex. « Période d'essai », « Licenciement d'un salarié "
                     "protégé ») : essayez par exemple 'licenciement|rupture'.")
        manifest = {"run_id": run_id, "started_at": now_iso(), "total_cost": 0.0, "steps": {},
                    "params": {k: getattr(a, k) for k in ("location", "lang", "limit", "related_depth",
                                                          "min_volume", "ads_locations", "geo", "geo_top", "secteur")},
                    "notions_source": a.notions_csv or a.notions_bq}

    if a.location != FRANCE and a.geo != "aucune":
        log("A6 (départements et grandes villes) n'existe que pour la France : étape ignorée. "
            "Pour d'autres pays, ajoutez des villes à l'étape Google Ads.")
        a.geo = manifest["params"]["geo"] = "aucune"
    a.a1_redo = 0
    rows = estimate(store, notions, a)
    log(f"\nExécution {run_id} · {len(notions)} notions · stockage {store.uri}")
    log(f"{'Étape':<38}{'volume':>10}{'coût max':>11}")
    for name, n, cost, note in rows:
        log(f"{name:<38}{n:>10}{cost:>10.2f} $  {note}")
    total = sum(r[2] for r in rows)
    spent = manifest["total_cost"]
    log(f"{'Total estimé restant':<38}{'':>10}{total:>10.2f} $  (plafond --max-cost {a.max_cost:.2f} $)")
    if spent:
        # Le plafond couvre toute la collecte, y compris ce qui a déjà été payé.
        log(f"{'Déjà dépensé':<38}{'':>10}{spent:>10.2f} $  plafond nécessaire : au moins "
            f"{math.ceil(spent + total)} $")
    log("")
    # Copie locale lisible par machine (résumé de la console) ; jamais envoyée dans le bucket.
    store.local.mkdir(parents=True, exist_ok=True)
    (store.local / "estimate.json").write_text(json.dumps({
        "run_id": run_id, "notions": len(notions), "total": round(total, 4), "max_cost": a.max_cost,
        "spent": round(spent, 4), "needed_cap": math.ceil(spent + total) if spent else None,
        "a1_redo": a.a1_redo, "keep_collected": bool(a.keep_collected),
        "rows": [{"step": n, "volume": v, "cost": round(c, 4), "note": note} for n, v, c, note in rows],
        "sample": [n["libelle_notion"] for n in notions[:12]]}, ensure_ascii=False), encoding="utf-8")
    if os.getenv("DATAFORSEO_LOGIN"):
        verifier_labs(a.location, a.lang)
    if a.dry_run:
        return

    if not store.exists("manifest.json"):
        store.write("notions.json", notions)
        store.write("manifest.json", manifest)

    login, pwd = os.getenv("DATAFORSEO_LOGIN"), os.getenv("DATAFORSEO_PASSWORD")
    if not (login and pwd):
        sys.exit("Définissez DATAFORSEO_LOGIN et DATAFORSEO_PASSWORD.")
    api = DataForSEO(login, pwd, a.max_cost, spent=manifest["total_cost"])
    steps = set(a.steps.split(","))

    def checkpoint(step: str, before: float, **info) -> None:
        manifest["steps"].setdefault(step, {"cost": 0.0})
        manifest["steps"][step]["cost"] = round(manifest["steps"][step]["cost"] + api.spent - before, 5)
        manifest["steps"][step].update(info, updated_at=now_iso())
        manifest["total_cost"] = round(api.spent, 5)
        store.write("manifest.json", manifest)

    try:
        for step, fn in (("a1", step_a1), ("a2", step_a2)):
            if step in steps:
                before = api.spent
                try:
                    fn(api, store, notions, a)
                finally:
                    checkpoint(step, before)

        missing = [n["notion_id"] for n in notions
                   if not store.exists(f"a1/{n['notion_id']}.json")
                   or not store.exists(f"a2/{n['notion_id']}.json")]
        if missing:
            log(f"Univers non construit : {len(missing)} notion(s) sans A1/A2 (reprenez avec --run-id {run_id}).")
            return

        universe = store.read("universe.json")
        if universe is None:
            universe = build_universe(store, notions)
            store.write("universe.json", universe)
        log(f"Univers : {len(universe['keywords'])} mots-clés uniques, {len(universe['links'])} liens mot-clé × notion")

        if "a4" in steps:
            before = api.spent
            try:
                step_a4(api, store, universe, a)
            finally:
                checkpoint("a4", before)

        scope = [r["keyword"] for r in in_scope_keywords(store, universe, a)]
        log(f"Filtre de volume ≥ {a.min_volume} : {len(scope)} mots-clés retenus pour A3 et A5")
        for step, folder, endpoint, size, extra, label in (
                ("a3", "a3", "dataforseo_labs/google/search_intent/live", INTENT_BATCH, {},
                 "A3 intention"),
                ("a5", "a5", "dataforseo_labs/google/historical_keyword_data/live", HISTORY_BATCH,
                 {"location_code": a.location}, "A5 historique")):
            if step in steps:
                before = api.spent
                try:
                    step_labs_batch(api, store, folder, endpoint, scope, size, extra, label, a)
                finally:
                    checkpoint(step, before, keywords=len(scope))

        if "a6" in steps and a.geo != "aucune":
            before = api.spent
            try:
                step_a6(api, store, universe, a)
            finally:
                checkpoint("a6", before, geo=a.geo, geo_top=a.geo_top)
    except BudgetExceeded as exc:
        log(f"\n⛔ {exc}\n   Rien n'est perdu : relancez avec --run-id {run_id} et un --max-cost plus élevé.")
        sys.exit(2)
    except ApiFatal as exc:
        log(f"\n⛔ DataForSEO a refusé la suite : {exc}."
            f"\n   Rechargez le compte DataForSEO (ou corrigez les identifiants), puis reprenez avec --run-id {run_id} :"
            f"\n   ce qui a déjà été collecté est conservé et ne sera pas repayé.")
        sys.exit(3)

    log(f"\n✔ Collecte {run_id} terminée · coût total {api.spent:.4f} $ · {store.uri}")
    log(f"  Chargement BigQuery : python3 univers_mots_cles_bq.py {store.uri}")


# --------------------------------------------------------------------------- #
def main() -> None:
    p = argparse.ArgumentParser(description="Famille A : collecte de l'univers de mots-clés (DataForSEO)")
    p.add_argument("--run-id", help="reprendre une collecte existante")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--notions-csv", help="CSV avec les colonnes id_notion, libelle_notion")
    src.add_argument("--notions-bq", default=DEFAULT_NOTIONS_TABLE, help="table BigQuery des notions")
    p.add_argument("--notion-ids", help="liste d'id_notion séparés par des virgules")
    p.add_argument("--match", help="expression régulière sur le libellé (ex. 'licenciement|rupture')")
    p.add_argument("--max-notions", type=int, help="garder les N premières notions (ordre alphabétique)")
    p.add_argument("--steps", default="a1,a2,a3,a4,a5,a6", help="étapes à exécuter")
    p.add_argument("--geo", choices=GEO_CHOICES, default="aucune",
                   help="A6 : volumes Google Ads par département (et grandes villes) pour les mots-clés principaux")
    p.add_argument("--geo-top", type=int, default=1000, help="A6 : nombre de mots-clés mesurés dans chaque zone")
    p.add_argument("--geo-table", default=DEFAULT_ZONES_TABLE, help="A6 : table BigQuery des zones")
    p.add_argument("--geo-zones-file", help="A6 : zones lues dans un fichier JSON (tests) au lieu de BigQuery")
    p.add_argument("--keep-collected", action="store_true",
                   help="avec --run-id : terminer la collecte sur les seules notions dont A1 a abouti")
    p.add_argument("--location", type=int, default=2250, help="location_code (2250 = France)")
    p.add_argument("--lang", default="fr")
    p.add_argument("--limit", type=int, default=100, help="résultats max par endpoint Labs et par notion")
    p.add_argument("--related-depth", type=int, default=1, choices=range(0, 5))
    p.add_argument("--min-volume", type=int, default=10,
                   help="volume mensuel minimal pour A3 et A5 (Google Ads ou Labs)")
    p.add_argument("--secteur", default="Droit", help="secteur des notions à collecter")
    p.add_argument("--ads-locations", default="",
                   help="villes ou zones Google Ads mesurées en plus du pays, séparées par des virgules")
    p.add_argument("--live", action="store_true",
                   help="A2 et A4 en live (plus rapide, plus cher) au lieu de la file standard")
    p.add_argument("--queue-timeout", type=int, default=2700, help="attente max de la file standard (s)")
    p.add_argument("--workers", type=int, default=6)
    p.add_argument("--max-cost", type=float, default=25.0, help="plafond de dépense en dollars")
    p.add_argument("--dry-run", action="store_true", help="afficher l'estimation et s'arrêter")
    p.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT", DEFAULT_GCP_PROJECT))
    p.add_argument("--bucket", default=os.getenv("GCS_BUCKET", DEFAULT_GCS_BUCKET))
    p.add_argument("--prefix", default=DEFAULT_PREFIX, help="dossier racine dans le bucket")
    p.add_argument("--out", default=DEFAULT_OUT, help="copie locale")
    p.add_argument("--no-gcs", action="store_true", help="stockage local uniquement")
    a = p.parse_args()
    a.ads_locations = [int(x) for x in str(a.ads_locations).split(",") if x]
    if a.notions_csv:
        a.notions_bq = None
    cmd_collect(a)

if __name__ == "__main__":
    main()
