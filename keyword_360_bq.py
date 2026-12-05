#!/usr/bin/env python3
"""
keyword_360_bq.py — Charge les résultats de keyword_360.py dans BigQuery.

Entrée : un ou plusieurs dossiers d'exécution produits par keyword_360.py, en local ou dans GCS
(ils contiennent analysis.json et raw.json), ou --all pour tout le préfixe du bucket.

Sortie : un dataset BigQuery (par défaut `keyword_360`, multi-région US comme le bucket) avec
5 tables, toutes reliées par `run_key` (= "<mot-cle>/<horodatage>", ex. avocat-droit-du-travail/20261205-190602) :

  runs           1 ligne par exécution : paramètres, coût, totaux, emplacement GCS
  keywords       1 ligne par mot-clé : volume, CPC, KD, intention, facette, sources…
  facets         1 ligne par facette thématique : nb de mots-clés, volume cumulé, rang
  lexical_terms  champ lexical : unigrammes et bigrammes pondérés, avec leur rang
  serp_results   résultats Google de la SERP du mot-clé : organiques + pack local (concurrents)

Fonctionnement :
  1. Les fichiers sont lus, aplatis et typés en lignes NDJSON, déposées dans
     gs://<bucket>/<prefix>/<mot-cle>/<horodatage>/bq/<table>.ndjson
  2. Un script SQL BigQuery crée dataset et tables s'ils n'existent pas (tables partitionnées
     par jour de collecte et clusterisées), charge les NDJSON dans des tables temporaires
     (LOAD DATA) puis, dans une transaction, supprime les lignes des runs concernés et insère
     les nouvelles. Recharger un run est donc sans risque : jamais de doublons.

Usage :
  python3 keyword_360_bq.py gs://minibase/keyword_360/avocat-droit-du-travail/20261205-190602/
  python3 keyword_360_bq.py resultats/avocat-droit-du-travail/20261205-190602
  python3 keyword_360_bq.py --all                       # (re)charge toutes les exécutions du bucket
  python3 keyword_360_bq.py --all --sql-only > load.sql # prépare les NDJSON, affiche le SQL sans l'exécuter

Dépendances : google-cloud-storage, et google-cloud-bigquery pour l'exécution directe.
Authentification : identifiants Google par défaut (gcloud auth application-default login).
Droits : BigQuery Data Editor + Job User sur le projet, lecture/écriture sur le bucket.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from keyword_360 import DEFAULT_GCP_PROJECT, DEFAULT_GCS_BUCKET, gcs_client, normalize

DEFAULT_DATASET = "keyword_360"
DEFAULT_LOCATION = "US"  # doit être celle du bucket pour que LOAD DATA puisse le lire

# --------------------------------------------------------------------------- #
# Schéma : (colonne, type, description). L'ordre est celui des colonnes en base.
# --------------------------------------------------------------------------- #
COMMON = [
    ("run_key", "STRING", "Identifiant de l'exécution : <mot-cle>/<horodatage>"),
    ("seed", "STRING", "Mot-clé de départ"),
    ("collected_at", "TIMESTAMP", "Date de collecte DataForSEO (UTC)"),
]

TABLES: dict[str, dict] = {
    "runs": {
        "description": "Une ligne par exécution de keyword_360.py",
        "columns": COMMON + [
            ("seed_slug", "STRING", "Mot-clé normalisé, utilisé dans les chemins"),
            ("run_id", "STRING", "Horodatage de l'exécution (AAAAMMJJ-HHMMSS)"),
            ("location_code", "INT64", "location_code DataForSEO (2250 = France)"),
            ("language_code", "STRING", "Langue"),
            ("depth", "INT64", "Profondeur du graphe related_keywords"),
            ("limit_per_endpoint", "INT64", "Résultats max par endpoint Labs"),
            ("expand", "INT64", "Nombre de mots-clés réutilisés pour l'expansion"),
            ("api_cost_usd", "FLOAT64", "Coût DataForSEO en dollars"),
            ("total_keywords", "INT64", "Nombre de mots-clés uniques"),
            ("total_search_volume", "INT64", "Somme des volumes mensuels connus"),
            ("facet_count", "INT64", "Nombre de facettes thématiques"),
            ("gcs_uri", "STRING", "Dossier des fichiers source dans GCS"),
            ("loaded_at", "TIMESTAMP", "Date de chargement dans BigQuery"),
        ],
        "cluster": ["seed"],
    },
    "keywords": {
        "description": "Un mot-clé par ligne et par exécution",
        "columns": COMMON + [
            ("keyword", "STRING", "Mot-clé tel que renvoyé par la source"),
            ("keyword_norm", "STRING", "Mot-clé normalisé (minuscules, sans accents) : clé de dédoublonnage"),
            ("facet", "STRING", "Facette thématique attribuée"),
            ("search_volume", "INT64", "Volume de recherche mensuel moyen"),
            ("cpc", "FLOAT64", "Coût par clic Google Ads (USD)"),
            ("competition", "FLOAT64", "Concurrence Google Ads (0-1)"),
            ("keyword_difficulty", "INT64", "Difficulté SEO DataForSEO (0-100)"),
            ("intent", "STRING", "Intention principale (informationnel, commercial, transactionnel, navigationnel, local)"),
            ("intent_source", "STRING", "dataforseo ou regle (déduite par keyword_360.py)"),
            ("is_question", "BOOL", "Formulé comme une question"),
            ("modifiers", "ARRAY<STRING>", "Catégories de modificateurs détectées"),
            ("sources", "ARRAY<STRING>", "Sources ayant renvoyé le mot-clé"),
        ],
        "cluster": ["seed", "facet"],
    },
    "facets": {
        "description": "Facettes thématiques par exécution",
        "columns": COMMON + [
            ("facet", "STRING", "Nom de la facette"),
            ("facet_rank", "INT64", "Rang par volume cumulé (1 = la plus recherchée)"),
            ("keyword_count", "INT64", "Nombre de mots-clés"),
            ("total_search_volume", "INT64", "Volume cumulé"),
            ("top_keyword", "STRING", "Mot-clé le plus recherché de la facette"),
        ],
        "cluster": ["seed"],
    },
    "lexical_terms": {
        "description": "Champ lexical pondéré par le volume (racine carrée)",
        "columns": COMMON + [
            ("term_type", "STRING", "unigram ou bigram"),
            ("term", "STRING", "Terme"),
            ("term_rank", "INT64", "Rang dans son type (1 = le plus fort)"),
            ("weight", "FLOAT64", "Poids"),
        ],
        "cluster": ["seed", "term_type"],
    },
    "serp_results": {
        "description": "SERP Google du mot-clé de départ : résultats organiques et pack local",
        "columns": COMMON + [
            ("item_type", "STRING", "organic ou local_pack"),
            ("rank_group", "INT64", "Position dans son type de résultat"),
            ("rank_absolute", "INT64", "Position absolue dans la page"),
            ("domain", "STRING", "Domaine"),
            ("website_name", "STRING", "Nom du site"),
            ("title", "STRING", "Titre"),
            ("url", "STRING", "URL"),
            ("breadcrumb", "STRING", "Fil d'Ariane affiché"),
            ("description", "STRING", "Extrait"),
            ("phone", "STRING", "Téléphone (pack local)"),
            ("rating_value", "FLOAT64", "Note moyenne"),
            ("rating_votes", "INT64", "Nombre d'avis"),
        ],
        "cluster": ["seed", "item_type"],
    },
}

INTENT_FR = {"informational": "informationnel", "commercial": "commercial",
             "transactional": "transactionnel", "navigational": "navigationnel"}


# --------------------------------------------------------------------------- #
# Lecture d'un dossier d'exécution (local ou gs://)
# --------------------------------------------------------------------------- #
class RunSource:
    def __init__(self, location: str, client=None):
        self.location = location.rstrip("/")
        self.client = client
        parts = self.location.removeprefix("gs://").split("/")
        if len(parts) < 2:
            raise ValueError(f"{location} : attendu …/<mot-cle>/<horodatage>")
        self.slug, self.run_id = parts[-2], parts[-1]
        self.run_key = f"{self.slug}/{self.run_id}"

    def read_json(self, name: str) -> dict:
        if self.location.startswith("gs://"):
            bucket, _, path = self.location.removeprefix("gs://").partition("/")
            return json.loads(self.client.bucket(bucket).blob(f"{path}/{name}").download_as_text())
        return json.loads((Path(self.location) / name).read_text(encoding="utf-8"))


def list_gcs_runs(client, bucket: str, prefix: str) -> list[str]:
    """Tous les dossiers <prefix>/<mot-cle>/<horodatage>/ qui contiennent un analysis.json."""
    runs = set()
    for blob in client.list_blobs(bucket, prefix=prefix.strip("/") + "/"):
        m = re.fullmatch(rf"({re.escape(prefix.strip('/'))}/[^/]+/[^/]+)/analysis\.json", blob.name)
        if m:
            runs.add(f"gs://{bucket}/{m.group(1)}")
    return sorted(runs)


# --------------------------------------------------------------------------- #
# Aplatissement en lignes
# --------------------------------------------------------------------------- #
def bq_ts(value: str | None) -> str | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f+00:00")


def to_int(v):
    return None if v is None or v == "" else int(round(float(v)))


def to_float(v):
    return None if v is None or v == "" else float(v)


def real_domain(item: dict) -> str | None:
    """Les liens Google « goto » masquent le site : on reprend alors le domaine du fil d'Ariane."""
    domain = item.get("domain")
    crumb = (item.get("breadcrumb") or "").split(" ")[0]
    if (not domain or domain.endswith("google.com")) and crumb.startswith("http"):
        return urlparse(crumb).netloc or domain
    return domain


def build_rows(src: RunSource, gcs_uri: str) -> dict[str, list[dict]]:
    analysis = src.read_json("analysis.json")
    raw = src.read_json("raw.json")
    run = raw.get("run") or {}
    seed = analysis.get("seed") or raw.get("seed")
    collected = run.get("collected_at") or datetime.strptime(
        src.run_id, "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc).isoformat()
    base = {"run_key": src.run_key, "seed": seed, "collected_at": bq_ts(collected)}

    # keywords
    keywords = []
    for k in analysis.get("keywords") or []:
        intent = k.get("main_intent")
        source = None
        if intent:
            source = "regle" if intent.endswith("(règle)") else "dataforseo"
            intent = intent.replace("(règle)", "").strip()
            intent = INTENT_FR.get(intent, intent)
        keywords.append({**base,
                         "keyword": k["keyword"],
                         "keyword_norm": normalize(k["keyword"]),
                         "facet": k.get("facet"),
                         "search_volume": to_int(k.get("search_volume")),
                         "cpc": to_float(k.get("cpc")),
                         "competition": to_float(k.get("competition")),
                         "keyword_difficulty": to_int(k.get("keyword_difficulty")),
                         "intent": intent,
                         "intent_source": source,
                         "is_question": bool(k.get("is_question")),
                         "modifiers": list(k.get("modifiers") or []),
                         "sources": list(k.get("sources") or [])})
    volume_of = {k["keyword"]: k["search_volume"] or 0 for k in keywords}

    # facets (analysis.json les donne déjà triées par volume décroissant)
    facets = []
    for rank, (name, kws) in enumerate((analysis.get("facets") or {}).items(), start=1):
        facets.append({**base, "facet": name, "facet_rank": rank, "keyword_count": len(kws),
                       "total_search_volume": sum(volume_of.get(k, 0) for k in kws),
                       "top_keyword": max(kws, key=lambda k: volume_of.get(k, 0)) if kws else None})

    # lexical_terms
    lexical = []
    for term_type, key in (("unigram", "unigrams"), ("bigram", "bigrams")):
        for rank, (term, weight) in enumerate((analysis.get("lexical_field") or {}).get(key) or [],
                                              start=1):
            lexical.append({**base, "term_type": term_type, "term": term, "term_rank": rank,
                            "weight": to_float(weight)})

    # serp_results
    serp = []
    for res in raw.get("serp") or []:
        for it in res.get("items") or []:
            if it.get("type") not in ("organic", "local_pack"):
                continue
            rating = it.get("rating") or {}
            serp.append({**base,
                         "item_type": it["type"],
                         "rank_group": to_int(it.get("rank_group")),
                         "rank_absolute": to_int(it.get("rank_absolute")),
                         "domain": real_domain(it),
                         "website_name": it.get("website_name"),
                         "title": it.get("title"),
                         "url": it.get("url"),
                         "breadcrumb": it.get("breadcrumb"),
                         "description": it.get("description"),
                         "phone": it.get("phone"),
                         "rating_value": to_float(rating.get("value")),
                         "rating_votes": to_int(rating.get("votes_count"))})

    runs = [{**base,
             "seed_slug": src.slug,
             "run_id": src.run_id,
             "location_code": to_int(raw.get("location_code")),
             "language_code": raw.get("language_code"),
             "depth": to_int(run.get("depth")),
             "limit_per_endpoint": to_int(run.get("limit")),
             "expand": to_int(run.get("expand")),
             "api_cost_usd": to_float(analysis.get("api_cost_usd") or run.get("api_cost_usd")),
             "total_keywords": len(keywords),
             "total_search_volume": sum(volume_of.values()),
             "facet_count": len(facets),
             "gcs_uri": gcs_uri,
             "loaded_at": bq_ts(datetime.now(timezone.utc).isoformat())}]

    return {"runs": runs, "keywords": keywords, "facets": facets,
            "lexical_terms": lexical, "serp_results": serp}


def check_columns(rows: dict[str, list[dict]]) -> None:
    for table, items in rows.items():
        expected = [c for c, _, _ in TABLES[table]["columns"]]
        for r in items:
            if list(r) != expected:
                raise AssertionError(f"{table} : colonnes {list(r)} ≠ schéma {expected}")


# --------------------------------------------------------------------------- #
# SQL
# --------------------------------------------------------------------------- #
def sql_str(s: str) -> str:
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def build_sql(project: str, dataset: str, location: str, run_keys: list[str],
              uris: dict[str, list[str]]) -> str:
    ds = f"`{project}.{dataset}`"
    out = [f"-- Généré par keyword_360_bq.py le {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} UTC",
           f"-- Runs : {', '.join(run_keys)}", "",
           f"CREATE SCHEMA IF NOT EXISTS {ds}",
           f"  OPTIONS (location = {sql_str(location)}, "
           f"description = {sql_str('Résultats keyword_360 (DataForSEO) : mots-clés, facettes, champ lexical, SERP')});",
           ""]
    for name, t in TABLES.items():
        cols = ",\n".join(f"  {c} {typ} OPTIONS (description = {sql_str(d)})"
                          for c, typ, d in t["columns"])
        out += [f"CREATE TABLE IF NOT EXISTS {ds}.{name} (\n{cols}\n)",
                "PARTITION BY DATE(collected_at)",
                f"CLUSTER BY {', '.join(t['cluster'])}",
                f"OPTIONS (description = {sql_str(t['description'])});", ""]

    for name, t in TABLES.items():
        if not uris.get(name):
            continue
        cols = ", ".join(f"{c} {typ}" for c, typ, _ in t["columns"])
        uri_list = ", ".join(sql_str(u) for u in uris[name])
        out += [f"LOAD DATA INTO TEMP TABLE _stg_{name} ({cols})",
                f"  FROM FILES (format = 'JSON', uris = [{uri_list}]);", ""]

    keys = ", ".join(sql_str(k) for k in run_keys)
    out += ["BEGIN TRANSACTION;"]
    for name, t in TABLES.items():
        cols = ", ".join(c for c, _, _ in t["columns"])
        out.append(f"DELETE FROM {ds}.{name} WHERE run_key IN ({keys});")
        if uris.get(name):
            out.append(f"INSERT INTO {ds}.{name} ({cols}) SELECT {cols} FROM _stg_{name};")
    out += ["COMMIT TRANSACTION;", ""]

    counts = "\nUNION ALL ".join(
        f"SELECT {sql_str(n)} AS table_name, COUNT(*) AS rows_for_these_runs "
        f"FROM {ds}.{n} WHERE run_key IN ({keys})" for n in TABLES)
    out += [counts + ";", ""]
    return "\n".join(out)


# --------------------------------------------------------------------------- #
def main() -> None:
    p = argparse.ArgumentParser(description="Charge les résultats keyword_360 dans BigQuery")
    p.add_argument("runs", nargs="*",
                   help="dossier(s) d'exécution : gs://bucket/keyword_360/<mot-cle>/<horodatage> ou local")
    p.add_argument("--all", action="store_true",
                   help="charger toutes les exécutions trouvées sous gs://<bucket>/<prefix>/")
    p.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT", DEFAULT_GCP_PROJECT))
    p.add_argument("--dataset", default=os.getenv("BQ_DATASET", DEFAULT_DATASET))
    p.add_argument("--location", default=os.getenv("BQ_LOCATION", DEFAULT_LOCATION),
                   help="emplacement du dataset (doit être compatible avec celui du bucket)")
    p.add_argument("--bucket", default=os.getenv("GCS_BUCKET", DEFAULT_GCS_BUCKET),
                   help="bucket pour les fichiers intermédiaires NDJSON")
    p.add_argument("--prefix", default=os.getenv("GCS_PREFIX", "keyword_360"))
    p.add_argument("--sql-only", action="store_true",
                   help="préparer les NDJSON et afficher le SQL sans l'exécuter")
    a = p.parse_args()
    if not a.runs and not a.all:
        p.error("indiquez au moins un dossier d'exécution, ou --all")

    bucket_name = a.bucket.removeprefix("gs://").strip("/")
    gcs = gcs_client(a.project)
    bucket = gcs.bucket(bucket_name)
    locations = list(a.runs) + (list_gcs_runs(gcs, bucket_name, a.prefix) if a.all else [])
    if not locations:
        sys.exit("Aucune exécution trouvée.")

    uris: dict[str, list[str]] = {t: [] for t in TABLES}
    run_keys: list[str] = []
    for loc in dict.fromkeys(locations):
        src = RunSource(loc, gcs)
        if src.run_key in run_keys:
            continue
        stage = f"{a.prefix.strip('/')}/{src.run_key}/bq"
        gcs_uri = loc if loc.startswith("gs://") else f"gs://{bucket_name}/{a.prefix.strip('/')}/{src.run_key}"
        rows = build_rows(src, gcs_uri.rstrip("/") + "/")
        check_columns(rows)
        for table, items in rows.items():
            if not items:
                continue
            data = "\n".join(json.dumps(r, ensure_ascii=False) for r in items) + "\n"
            bucket.blob(f"{stage}/{table}.ndjson").upload_from_string(
                data.encode("utf-8"), content_type="application/x-ndjson")
            uris[table].append(f"gs://{bucket_name}/{stage}/{table}.ndjson")
        run_keys.append(src.run_key)
        print(f"  ☁ {src.run_key} : " + ", ".join(f"{t} {len(r)}" for t, r in rows.items()),
              file=sys.stderr)

    sql = build_sql(a.project, a.dataset, a.location, run_keys, uris)
    if a.sql_only:
        print(sql)
        return

    try:
        from google.cloud import bigquery
    except ImportError:
        sys.exit("Exécution BigQuery : installez `pip install google-cloud-bigquery` "
                 "(ou utilisez --sql-only et lancez le SQL dans la console).")
    client = bigquery.Client(project=a.project, location=a.location)
    job = client.query(sql)
    job.result()
    # Le résultat du script est celui de sa dernière instruction : le comptage final.
    last = next(j for j in client.list_jobs(parent_job=job.job_id)
                if getattr(j, "statement_type", None) == "SELECT")
    print(f"\n✔ {len(run_keys)} exécution(s) chargée(s) dans {a.project}.{a.dataset}", file=sys.stderr)
    for row in last.result():
        print(f"  {row.table_name:<14} {row.rows_for_these_runs:>6} lignes", file=sys.stderr)


if __name__ == "__main__":
    main()
