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
  python3 univers_mots_cles.py collect --max-notions 300 --dry-run
  # 2. Collecter (notions lues dans BigQuery, ou --notions-csv fichier.csv)
  python3 univers_mots_cles.py collect --max-notions 300 --max-cost 25
  # 3. Reprendre une exécution interrompue
  python3 univers_mots_cles.py collect --run-id 20261206-101500 --max-cost 40
  # 4. Charger dans BigQuery (dataset univers_mots_cles)
  python3 univers_mots_cles.py load 20261206-101500          # ou --sql-only pour obtenir le SQL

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
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from bq_utils import bq_ts, build_load_sql, check_columns, run_sql, to_float, to_int, to_ndjson
from keyword_360 import (DEFAULT_GCP_PROJECT, DEFAULT_GCS_BUCKET, gcs_client, light_stem, normalize,
                         tokens)

API_BASE = "https://api.dataforseo.com/v3"
DEFAULT_PREFIX = "univers_mots_cles"
DEFAULT_DATASET = "univers_mots_cles"
DEFAULT_LOCATION = "US"
DEFAULT_NOTIONS_TABLE = "test-barometre-juridique.taximonie_juridique.notions_juridiques"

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


class DataForSEO:
    def __init__(self, login: str, password: str, max_cost: float, spent: float = 0.0):
        token = base64.b64encode(f"{login}:{password}".encode()).decode()
        self.headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}
        self.max_cost = max_cost
        self.spent = spent
        self._lock = threading.Lock()

    def _request(self, endpoint: str, body=None, retries: int = 4) -> dict:
        url = f"{API_BASE}/{endpoint}"
        data = None if body is None else json.dumps(body).encode()
        for attempt in range(1, retries + 1):
            try:
                req = urllib.request.Request(url, data=data, headers=self.headers,
                                             method="GET" if body is None else "POST")
                with urllib.request.urlopen(req, timeout=180) as resp:
                    payload = json.loads(resp.read().decode())
                break
            except urllib.error.HTTPError as exc:
                if exc.code < 500 and exc.code != 429 or attempt == retries:
                    raise RuntimeError(f"{endpoint}: HTTP {exc.code}") from exc
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                if attempt == retries:
                    raise RuntimeError(f"{endpoint}: échec réseau ({exc})") from exc
            time.sleep(2 ** attempt)
        if body is not None:  # seuls les POST sont facturés
            with self._lock:
                self.spent += payload.get("cost") or 0
        if payload.get("status_code") != 20000:
            raise RuntimeError(f"{endpoint}: {payload.get('status_code')} {payload.get('status_message')}")
        return payload

    def guard(self, upcoming: float = 0.0) -> None:
        if self.spent + upcoming > self.max_cost:
            raise BudgetExceeded(f"plafond atteint : {self.spent:.2f} $ dépensés, "
                                 f"+{upcoming:.2f} $ prévus > --max-cost {self.max_cost:.2f} $")

    def live(self, endpoint: str, task: dict) -> dict:
        """Une tâche live ; renvoie la tâche (status_code, cost, result…)."""
        self.guard()
        return self._request(endpoint, [task])["tasks"][0]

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
        client = bigquery.Client(project=a.project)
        rows = [{"notion_id": r.id_notion, "libelle_notion": r.libelle_notion}
                for r in client.query(f"SELECT id_notion, libelle_notion FROM `{a.notions_bq}`").result()]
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
        r["seed"] = clean_seed(r["libelle_notion"])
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
    if not k or len(k) > 80 or len(k.split()) > 10 or re.search(r"[^\w\s'\-]", k):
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

    for n in notions:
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


def step_a1(api: DataForSEO, store: Store, notions: list[dict], a) -> None:
    todo = [n for n in notions if not store.exists(f"a1/{n['notion_id']}.json")]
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
                if t.get("status_code") == 20000:
                    doc[name] = t.get("result") or []
                else:
                    doc[name], doc["errors"][name] = [], f"{t.get('status_code')} {t.get('status_message')}"
            except RuntimeError as exc:
                doc[name], doc["errors"][name] = [], str(exc)
        store.write(f"a1/{n['notion_id']}.json", doc)
        return doc["cost"]

    done = 0
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        futures = [pool.submit(one, n) for n in todo]
        for fut in as_completed(futures):
            try:
                fut.result()
                done += 1
                if done % 25 == 0 or done == len(todo):
                    log(f"  A1 {done}/{len(todo)} · {api.spent:.2f} $")
            except BudgetExceeded as exc:
                for f in futures:
                    f.cancel()
                raise exc


def run_queue(api: DataForSEO, store: Store, folder: str, post_endpoint: str, get_endpoint: str,
              live_endpoint: str, jobs: dict[str, dict], a) -> None:
    """
    jobs : {nom_fichier: tâche}. Chaque résultat est écrit dans <folder>/<nom>.json.
    File standard : les identifiants postés sont mémorisés dans <folder>/_tasks.json pour la reprise.
    """
    todo = {k: t for k, t in jobs.items() if not store.exists(f"{folder}/{k}.json")}
    if not todo:
        return

    def save(name: str, task: dict) -> None:
        store.write(f"{folder}/{name}.json", {
            "name": name, "collected_at": now_iso(), "task_id": task.get("id"),
            "status_code": task.get("status_code"), "status_message": task.get("status_message"),
            "cost": task.get("cost"), "data": task.get("data"), "result": task.get("result") or []})

    if a.live:
        def one(item):
            name, task = item
            save(name, api.live(live_endpoint, {**task, "tag": name}))
        with ThreadPoolExecutor(max_workers=a.workers) as pool:
            list(pool.map(one, todo.items()))
        return

    posted: dict[str, str] = store.read(f"{folder}/_tasks.json", {})
    to_post = [(k, t) for k, t in todo.items() if k not in posted]
    for i in range(0, len(to_post), POST_CHUNK):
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
                if code in (40601, 40602, -1):  # Task Handed / Task In Queue / réseau : on réessaie
                    continue
                save(name, task)
                pending.pop(name)
        log(f"  {folder} : {len(posted) - len(pending)}/{len(posted)} prêtes")
    if pending:
        raise RuntimeError(f"{folder} : {len(pending)} tâche(s) toujours en file après "
                           f"{a.queue_timeout} s ; relancez avec --run-id pour les récupérer (déjà payées)")


def step_a2(api, store, notions, a) -> None:
    jobs = {n["notion_id"]: {"keyword": n["seed"], "location_code": a.location,
                             "language_code": a.lang} for n in notions}
    todo = sum(not store.exists(f"a2/{k}.json") for k in jobs)
    log(f"A2 autocomplete : {todo} tâche(s) (≤ {todo * PRICE['autocomplete_task']:.2f} $)")
    api.guard(todo * PRICE["autocomplete_task"])
    run_queue(api, store, "a2", "serp/google/autocomplete/task_post",
              "serp/google/autocomplete/task_get/advanced", "serp/google/autocomplete/live/advanced",
              jobs, a)


def batches(items: list[str], size: int) -> list[list[str]]:
    return [items[i:i + size] for i in range(0, len(items), size)]


def step_a4(api, store, universe: dict, a) -> None:
    valid = sorted({k for k in (ads_keyword(r["keyword"]) for r in universe["keywords"]) if k})
    skipped = len(universe["keywords"]) - len(valid)
    jobs = {}
    for loc in a.ads_locations:
        for i, batch in enumerate(batches(valid, ADS_BATCH)):
            jobs[f"{loc}_{i:04d}"] = {"keywords": batch, "location_code": loc,
                                      "language_code": a.lang}
    todo = sum(not store.exists(f"a4/{k}.json") for k in jobs)
    log(f"A4 Google Ads : {len(valid)} mots-clés × {len(a.ads_locations)} zone(s) = {len(jobs)} tâche(s), "
        f"{todo} à faire (≤ {todo * PRICE['ads_task']:.2f} $) ; {skipped} refusés par Google Ads (format)")
    api.guard(todo * PRICE["ads_task"])
    run_queue(api, store, "a4", "keywords_data/google_ads/search_volume/task_post",
              "keywords_data/google_ads/search_volume/task_get",
              "keywords_data/google_ads/search_volume/live", jobs, a)


def ads_index(store: Store, location: int) -> dict[str, dict]:
    out = {}
    for name in store.list("a4"):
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
            kept.append(r)
    return kept


def step_labs_batch(api, store, folder: str, endpoint: str, keywords: list[str], size: int,
                    extra: dict, label: str, a) -> None:
    jobs = {f"{i:04d}": b for i, b in enumerate(batches(keywords, size))}
    todo = {k: b for k, b in jobs.items() if not store.exists(f"{folder}/{k}.json")}
    est = labs_cost(len(todo), sum(len(b) for b in todo.values()))
    log(f"{label} : {len(keywords)} mots-clés, {len(todo)}/{len(jobs)} tâche(s) à faire (≈ {est:.2f} $)")
    api.guard(est)

    def one(item):
        name, batch = item
        task = api.live(endpoint, {"keywords": batch, "language_code": a.lang, **extra, "tag": name})
        store.write(f"{folder}/{name}.json", {
            "name": name, "collected_at": now_iso(), "task_id": task.get("id"),
            "status_code": task.get("status_code"), "status_message": task.get("status_message"),
            "cost": task.get("cost"), "keywords": batch, "result": task.get("result") or []})

    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        list(pool.map(one, todo.items()))


# --------------------------------------------------------------------------- #
# Estimation
# --------------------------------------------------------------------------- #
def estimate(store: Store, notions: list[dict], a) -> list[tuple[str, int, float, str]]:
    n_a1 = sum(not store.exists(f"a1/{n['notion_id']}.json") for n in notions)
    n_a2 = sum(not store.exists(f"a2/{n['notion_id']}.json") for n in notions)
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
    return rows


# --------------------------------------------------------------------------- #
# Commande collect
# --------------------------------------------------------------------------- #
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
        log(f"Reprise de {run_id} : {len(notions)} notions, {manifest['total_cost']:.2f} $ déjà dépensés")
    else:
        notions = load_notions(a)
        if not notions:
            sys.exit("Aucune notion sélectionnée.")
        manifest = {"run_id": run_id, "started_at": now_iso(), "total_cost": 0.0, "steps": {},
                    "params": {k: getattr(a, k) for k in ("location", "lang", "limit", "related_depth",
                                                          "min_volume", "ads_locations")},
                    "notions_source": a.notions_csv or a.notions_bq}

    rows = estimate(store, notions, a)
    log(f"\nExécution {run_id} · {len(notions)} notions · stockage {store.uri}")
    log(f"{'Étape':<38}{'volume':>10}{'coût max':>11}")
    for name, n, cost, note in rows:
        log(f"{name:<38}{n:>10}{cost:>10.2f} $  {note}")
    total = sum(r[2] for r in rows)
    log(f"{'Total estimé restant':<38}{'':>10}{total:>10.2f} $  (plafond --max-cost {a.max_cost:.2f} $)\n")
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
    except BudgetExceeded as exc:
        log(f"\n⛔ {exc}\n   Rien n'est perdu : relancez avec --run-id {run_id} et un --max-cost plus élevé.")
        sys.exit(2)

    log(f"\n✔ Collecte {run_id} terminée · coût total {api.spent:.4f} $ · {store.uri}")
    log(f"  Chargement : python3 univers_mots_cles.py load {run_id}")


# --------------------------------------------------------------------------- #
# Schéma BigQuery
# --------------------------------------------------------------------------- #
RUN = [("run_id", "STRING", "Identifiant de la collecte (AAAAMMJJ-HHMMSS, UTC)"),
       ("collected_at", "TIMESTAMP", "Date de collecte (UTC)")]
KW = [("keyword", "STRING", "Mot-clé"),
      ("keyword_norm", "STRING", "Mot-clé normalisé (minuscules, sans accents) : clé de jointure")]
MONTHLY = "ARRAY<STRUCT<month DATE, search_volume INT64>>"

TABLES: dict[str, dict] = {
    "runs": {"description": "Une ligne par collecte", "cluster": ["run_id"], "columns": RUN + [
        ("location_code", "INT64", "Zone DataForSEO des collectes Labs (2250 = France)"),
        ("language_code", "STRING", "Langue"),
        ("notions_count", "INT64", "Notions de départ"),
        ("keywords_count", "INT64", "Mots-clés uniques de l'univers"),
        ("keywords_in_scope", "INT64", "Mots-clés retenus après filtre de volume (A3, A5)"),
        ("min_volume", "INT64", "Seuil de volume du filtre"),
        ("ads_locations", "ARRAY<INT64>", "Zones interrogées dans Google Ads (A4)"),
        ("cost_a1", "FLOAT64", "Coût A1 (USD)"), ("cost_a2", "FLOAT64", "Coût A2 (USD)"),
        ("cost_a3", "FLOAT64", "Coût A3 (USD)"), ("cost_a4", "FLOAT64", "Coût A4 (USD)"),
        ("cost_a5", "FLOAT64", "Coût A5 (USD)"), ("cost_total", "FLOAT64", "Coût total (USD)"),
        ("params", "STRING", "Paramètres de la collecte (JSON)"),
        ("gcs_uri", "STRING", "Dossier des réponses brutes"),
        ("loaded_at", "TIMESTAMP", "Date de chargement dans BigQuery")]},
    "notions": {"description": "Notions juridiques de départ et mot-clé interrogé",
                "cluster": ["notion_id"], "columns": RUN + [
        ("notion_id", "STRING", "id_notion de la taxonomie"),
        ("libelle_notion", "STRING", "Libellé de la notion"),
        ("seed", "STRING", "Mot-clé envoyé à DataForSEO (libellé nettoyé)"),
        ("keywords_found", "INT64", "Mots-clés de l'univers rattachés à la notion (liens forts et faibles)"),
        ("keywords_strong", "INT64", "Mots-clés retenus qui contiennent les termes de la notion"),
        ("search_volume_strong", "INT64", "Volume mensuel cumulé de ces mots-clés : taille de la demande de la notion")]},
    "keywords": {"description": "Univers de mots-clés : une ligne par mot-clé, toutes sources fusionnées",
                 "cluster": ["in_scope", "keyword_norm"], "columns": RUN + KW + [
        ("in_scope", "BOOL", "Retenu par le filtre de volume (collectes A3 et A5)"),
        ("sources", "ARRAY<STRING>", "suggestions, related, ideas, autocomplete"),
        ("notion_ids", "ARRAY<STRING>", "Notions auxquelles le mot-clé est rattaché"),
        ("search_volume", "INT64", "Volume mensuel Google Ads (1re zone), sinon Labs"),
        ("cpc", "FLOAT64", "CPC Google Ads (USD), sinon Labs"),
        ("ads_competition_index", "INT64", "Concurrence Google Ads (0-100)"),
        ("labs_search_volume", "INT64", "Volume DataForSEO Labs"),
        ("labs_competition", "FLOAT64", "Concurrence Labs (0-1)"),
        ("keyword_difficulty", "INT64", "Difficulté SEO (0-100)"),
        ("intent", "STRING", "Intention (A3, sinon Labs) : informationnel, commercial, transactionnel, navigationnel"),
        ("intent_probability", "FLOAT64", "Probabilité de l'intention (A3)")]},
    "keyword_notions": {"description": "Liens mot-clé × notion × source (A1, A2)",
                        "cluster": ["notion_id", "keyword_norm"], "columns": RUN + [
        ("keyword_norm", "STRING", "Mot-clé normalisé"),
        ("notion_id", "STRING", "Notion"),
        ("source", "STRING", "suggestions, related, ideas ou autocomplete"),
        ("contains_seed", "BOOL", "Le mot-clé contient tous les termes de la notion (lien fort)")]},
    "autocomplete": {"description": "A2 : suggestions Google Suggest pour chaque notion",
                     "cluster": ["notion_id"], "columns": RUN + [
        ("notion_id", "STRING", "Notion"), ("seed", "STRING", "Saisie envoyée"),
        ("rank", "INT64", "Rang de la suggestion"), ("suggestion", "STRING", "Suggestion"),
        ("suggestion_norm", "STRING", "Suggestion normalisée"),
        ("relevance", "INT64", "Score de pertinence Google"),
        ("suggestion_type", "STRING", "Type de suggestion")]},
    "search_intent": {"description": "A3 : intention de recherche (DataForSEO Labs)",
                      "cluster": ["intent", "keyword_norm"], "columns": RUN + KW + [
        ("intent", "STRING", "Intention principale"),
        ("probability", "FLOAT64", "Probabilité"),
        ("secondary_intents", "ARRAY<STRUCT<intent STRING, probability FLOAT64>>",
         "Intentions secondaires")]},
    "ads_volumes": {"description": "A4 : volumes et CPC Google Ads, 12 mois d'historique, par zone",
                    "cluster": ["location_code", "keyword_norm"], "columns": RUN + [
        ("location_code", "INT64", "Zone")] + KW + [
        ("search_volume", "INT64", "Volume mensuel moyen"),
        ("cpc", "FLOAT64", "CPC moyen (USD)"),
        ("competition", "STRING", "LOW, MEDIUM, HIGH"),
        ("competition_index", "INT64", "Concurrence (0-100)"),
        ("low_top_of_page_bid", "FLOAT64", "Enchère basse haut de page (USD)"),
        ("high_top_of_page_bid", "FLOAT64", "Enchère haute haut de page (USD)"),
        ("monthly_searches", MONTHLY, "Volumes des 12 derniers mois")]},
    "historical_volumes": {"description": "A5 : volumes mensuels historiques (DataForSEO Labs), format long",
                           "cluster": ["keyword_norm"], "columns": RUN + KW + [
        ("month", "DATE", "Mois (1er jour)"),
        ("search_volume", "INT64", "Volume du mois")]},
}
DATASET_DESCRIPTION = ("Famille A : univers de mots-clés juridiques (DataForSEO) — formulations, "
                       "autocomplete, intention, volumes Google Ads, historique")


def month_rows(monthly: list[dict] | None) -> list[dict]:
    return [{"month": f"{m['year']:04d}-{m['month']:02d}-01", "search_volume": to_int(m.get("search_volume"))}
            for m in monthly or [] if m.get("year") and m.get("month")]


def build_rows(store: Store, a) -> dict[str, list[dict]]:
    manifest = store.read("manifest.json")
    notions = store.read("notions.json")
    universe = store.read("universe.json")
    if not (manifest and notions and universe):
        sys.exit("Collecte incomplète : manifest.json, notions.json et universe.json sont nécessaires.")
    run_id, p = manifest["run_id"], manifest["params"]
    a.ads_locations, a.min_volume = p["ads_locations"], p["min_volume"]
    base = {"run_id": run_id, "collected_at": bq_ts(manifest["started_at"])}

    def stamped(doc):
        return {"run_id": run_id, "collected_at": bq_ts(doc.get("collected_at") or manifest["started_at"])}

    # A4
    ads_rows, ads_main = [], {}
    for name in store.list("a4"):
        doc = store.read(f"a4/{name}")
        for r in doc.get("result") or []:
            row = {**stamped(doc), "location_code": to_int(r.get("location_code")),
                   "keyword": r.get("keyword"), "keyword_norm": normalize(r.get("keyword") or ""),
                   "search_volume": to_int(r.get("search_volume")), "cpc": to_float(r.get("cpc")),
                   "competition": r.get("competition"),
                   "competition_index": to_int(r.get("competition_index")),
                   "low_top_of_page_bid": to_float(r.get("low_top_of_page_bid")),
                   "high_top_of_page_bid": to_float(r.get("high_top_of_page_bid")),
                   "monthly_searches": month_rows(r.get("monthly_searches"))}
            ads_rows.append(row)
            if row["location_code"] == p["ads_locations"][0]:
                ads_main[row["keyword_norm"]] = row

    # A3
    intent_rows, intent_of = [], {}
    for name in store.list("a3"):
        doc = store.read(f"a3/{name}")
        for res in doc.get("result") or []:
            for it in res.get("items") or []:
                ki = it.get("keyword_intent") or {}
                row = {**stamped(doc), "keyword": it.get("keyword"),
                       "keyword_norm": normalize(it.get("keyword") or ""),
                       "intent": INTENT_FR.get(ki.get("label"), ki.get("label")),
                       "probability": to_float(ki.get("probability")),
                       "secondary_intents": [{"intent": INTENT_FR.get(s.get("label"), s.get("label")),
                                              "probability": to_float(s.get("probability"))}
                                             for s in it.get("secondary_keyword_intents") or []]}
                intent_rows.append(row)
                intent_of[row["keyword_norm"]] = row

    # A5 : chaque relevé mensuel donne 12 mois ; le relevé le plus récent fait foi pour un mois donné
    hist_rows = []
    for name in store.list("a5"):
        doc = store.read(f"a5/{name}")
        for res in doc.get("result") or []:
            for it in res.get("items") or []:
                months: dict[str, int | None] = {}
                snapshots = sorted(it.get("history") or [], key=lambda h: (h["year"], h["month"]),
                                   reverse=True)
                for snap in snapshots:
                    for m in month_rows((snap.get("keyword_info") or {}).get("monthly_searches")):
                        months.setdefault(m["month"], m["search_volume"])
                for month, vol in sorted(months.items()):
                    hist_rows.append({**stamped(doc), "keyword": it.get("keyword"),
                                      "keyword_norm": normalize(it.get("keyword") or ""),
                                      "month": month, "search_volume": vol})

    # A2
    seed_of = {n["notion_id"]: n["seed"] for n in notions}
    ac_rows = []
    for n in notions:
        doc = store.read(f"a2/{n['notion_id']}.json") or {}
        for it in a2_suggestions(doc):
            ac_rows.append({**stamped(doc), "notion_id": n["notion_id"], "seed": seed_of[n["notion_id"]],
                            "rank": to_int(it.get("rank_absolute")), "suggestion": it["suggestion"],
                            "suggestion_norm": normalize(it["suggestion"]),
                            "relevance": to_int(it.get("relevance")),
                            "suggestion_type": it.get("suggestion_type")})

    # Univers
    kw_rows = []
    for r in universe["keywords"]:
        ads = ads_main.get(r["keyword_norm"]) or {}
        it = intent_of.get(r["keyword_norm"]) or {}
        best_volume = max(ads.get("search_volume") or 0, r["labs_search_volume"] or 0)
        labs_intent = r.get("labs_intent")
        kw_rows.append({**base, "keyword": r["keyword"], "keyword_norm": r["keyword_norm"],
                        "in_scope": best_volume >= p["min_volume"],
                        "sources": r["sources"], "notion_ids": r["notion_ids"],
                        "search_volume": to_int(ads.get("search_volume") if ads.get("search_volume") is not None
                                                else r["labs_search_volume"]),
                        "cpc": to_float(ads.get("cpc") if ads.get("cpc") is not None else r["labs_cpc"]),
                        "ads_competition_index": ads.get("competition_index"),
                        "labs_search_volume": to_int(r["labs_search_volume"]),
                        "labs_competition": to_float(r["labs_competition"]),
                        "keyword_difficulty": to_int(r["keyword_difficulty"]),
                        "intent": it.get("intent") or INTENT_FR.get(labs_intent, labs_intent),
                        "intent_probability": it.get("probability")})
    scope = {r["keyword_norm"]: r for r in kw_rows if r["in_scope"]}

    seed_stems = {n["notion_id"]: {light_stem(t) for t in tokens(n["seed"])} for n in notions}
    link_rows = [{**base, **l, "contains_seed": seed_stems[l["notion_id"]]
                  <= {light_stem(t) for t in tokens(l["keyword_norm"])}}
                 for l in universe["links"]]
    found: dict[str, set] = {}
    strong: dict[str, set] = {}
    for l in link_rows:
        found.setdefault(l["notion_id"], set()).add(l["keyword_norm"])
        if l["contains_seed"] and l["keyword_norm"] in scope:
            strong.setdefault(l["notion_id"], set()).add(l["keyword_norm"])
    notion_rows = []
    for n in notions:
        st = strong.get(n["notion_id"], set())
        notion_rows.append({**base, "notion_id": n["notion_id"], "libelle_notion": n["libelle_notion"],
                            "seed": n["seed"], "keywords_found": len(found.get(n["notion_id"], ())),
                            "keywords_strong": len(st),
                            "search_volume_strong": sum(scope[k]["search_volume"] or 0 for k in st)})

    steps = manifest.get("steps", {})
    run_row = {**base, "location_code": p["location"], "language_code": p["lang"],
               "notions_count": len(notions), "keywords_count": len(kw_rows),
               "keywords_in_scope": len(scope), "min_volume": p["min_volume"],
               "ads_locations": p["ads_locations"],
               **{f"cost_{s}": to_float((steps.get(s) or {}).get("cost")) for s in ("a1", "a2", "a3", "a4", "a5")},
               "cost_total": to_float(manifest.get("total_cost")),
               "params": json.dumps(p, ensure_ascii=False), "gcs_uri": store.uri,
               "loaded_at": bq_ts(now_iso())}

    return {"runs": [run_row], "notions": notion_rows, "keywords": kw_rows,
            "keyword_notions": link_rows, "autocomplete": ac_rows, "search_intent": intent_rows,
            "ads_volumes": ads_rows, "historical_volumes": hist_rows}


def cmd_load(a) -> None:
    bucket = gcs_client(a.project).bucket(a.bucket.removeprefix("gs://").strip("/"))
    store = Store(Path(a.out), a.run_id, bucket, a.prefix)
    rows = build_rows(store, a)
    check_columns(TABLES, rows)
    uris = {}
    for table, items in rows.items():
        if items:
            uris[table] = [store.upload(f"bq/{table}.ndjson", to_ndjson(items), "application/x-ndjson")]
    log(f"  ☁ {store.uri}bq/ : " + ", ".join(f"{t} {len(r)}" for t, r in rows.items()))
    sql = build_load_sql(a.project, a.dataset, a.location_bq, DATASET_DESCRIPTION, TABLES,
                         "run_id", [a.run_id], uris, "univers_mots_cles.py")
    if a.sql_only:
        print(sql)
        return
    counts = run_sql(sql, a.project, a.location_bq)
    log(f"\n✔ Collecte {a.run_id} chargée dans {a.project}.{a.dataset}")
    for table, n in counts:
        log(f"  {table:<20} {n:>8} lignes")


# --------------------------------------------------------------------------- #
def main() -> None:
    p = argparse.ArgumentParser(description="Famille A : univers de mots-clés (DataForSEO)")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT", DEFAULT_GCP_PROJECT))
    common.add_argument("--bucket", default=os.getenv("GCS_BUCKET", DEFAULT_GCS_BUCKET))
    common.add_argument("--prefix", default=DEFAULT_PREFIX, help="dossier racine dans le bucket")
    common.add_argument("--out", default="resultats/univers_mots_cles", help="copie locale")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("collect", parents=[common], help="collecter A1 à A5")
    c.add_argument("--run-id", help="reprendre une collecte existante")
    src = c.add_mutually_exclusive_group()
    src.add_argument("--notions-csv", help="CSV avec les colonnes id_notion, libelle_notion")
    src.add_argument("--notions-bq", default=DEFAULT_NOTIONS_TABLE, help="table BigQuery des notions")
    c.add_argument("--notion-ids", help="liste d'id_notion séparés par des virgules")
    c.add_argument("--match", help="expression régulière sur le libellé (ex. 'licenciement|rupture')")
    c.add_argument("--max-notions", type=int, help="garder les N premières notions (ordre alphabétique)")
    c.add_argument("--steps", default="a1,a2,a3,a4,a5", help="étapes à exécuter")
    c.add_argument("--location", type=int, default=2250, help="location_code (2250 = France)")
    c.add_argument("--lang", default="fr")
    c.add_argument("--limit", type=int, default=100, help="résultats max par endpoint Labs et par notion")
    c.add_argument("--related-depth", type=int, default=1, choices=range(0, 5))
    c.add_argument("--min-volume", type=int, default=10,
                   help="volume mensuel minimal pour A3 et A5 (Google Ads ou Labs)")
    c.add_argument("--ads-locations", default="2250",
                   help="zones Google Ads séparées par des virgules (la 1re sert au filtre)")
    c.add_argument("--live", action="store_true",
                   help="A2 et A4 en live (plus rapide, plus cher) au lieu de la file standard")
    c.add_argument("--queue-timeout", type=int, default=2700, help="attente max de la file standard (s)")
    c.add_argument("--workers", type=int, default=6)
    c.add_argument("--max-cost", type=float, default=25.0, help="plafond de dépense en dollars")
    c.add_argument("--dry-run", action="store_true", help="afficher l'estimation et s'arrêter")
    c.add_argument("--no-gcs", action="store_true", help="stockage local uniquement")

    l = sub.add_parser("load", parents=[common], help="charger une collecte dans BigQuery")
    l.add_argument("run_id")
    l.add_argument("--dataset", default=os.getenv("BQ_DATASET", DEFAULT_DATASET))
    l.add_argument("--location-bq", default=os.getenv("BQ_LOCATION", DEFAULT_LOCATION))
    l.add_argument("--sql-only", action="store_true", help="préparer les NDJSON et afficher le SQL")

    a = p.parse_args()
    if a.cmd == "collect":
        a.ads_locations = [int(x) for x in str(a.ads_locations).split(",") if x]
        if a.notions_csv:
            a.notions_bq = None
        cmd_collect(a)
    else:
        cmd_load(a)


if __name__ == "__main__":
    main()
