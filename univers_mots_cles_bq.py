#!/usr/bin/env python3
"""
univers_mots_cles_bq.py — Charge les collectes de la famille A (univers_mots_cles.py) dans BigQuery.

Entrée : un ou plusieurs dossiers de collecte, dans GCS ou en local, ou un simple run_id, ou --all
pour toutes les collectes trouvées sous gs://<bucket>/univers_mots_cles/.
Une collecte doit être terminée (manifest.json, notions.json, universe.json présents).

Sortie : dataset BigQuery `univers_mots_cles` (multi-région US, comme le bucket), 8 tables reliées
par `run_id` :

  runs                1 ligne par collecte : paramètres, volumes, coût par étape
  notions             1 ligne par notion : mot-clé envoyé, nb de mots-clés, demande (liens forts)
  keywords            l'univers fusionné : volume et CPC Google Ads, difficulté, intention, sources
  keyword_notions     liens mot-clé × notion × source, avec contains_seed (lien fort)
  autocomplete        A2 : suggestions Google Suggest
  search_intent       A3 : intention et intentions secondaires
  ads_volumes         A4 et A6 : volumes, CPC, enchères, 12 mois, par zone
  historical_volumes  A5 : série mensuelle (format long)

Vue volumes_territoires : volumes A6 par département, juridiction (TJ, CPH, CA, TA, CAA) et grande ville.

Fonctionnement (même principe que keyword_360_bq.py, via bq_utils.py) :
  1. les fichiers bruts sont lus, aplatis et typés en NDJSON, déposés dans
     gs://<bucket>/univers_mots_cles/<run_id>/bq/<table>.ndjson ;
  2. un script SQL crée dataset et tables au besoin, charge les NDJSON (LOAD DATA) puis, dans une
     transaction, remplace les lignes des collectes concernées : recharger ne crée pas de doublons.

Usage :
  python3 univers_mots_cles_bq.py gs://minibase/univers_mots_cles/20261206-101500
  python3 univers_mots_cles_bq.py 20261206-101500                 # cherché dans le bucket par défaut
  python3 univers_mots_cles_bq.py resultats/univers_mots_cles/20261206-101500
  python3 univers_mots_cles_bq.py --all
  python3 univers_mots_cles_bq.py --all --sql-only > load.sql     # prépare les NDJSON, affiche le SQL

Droits : BigQuery Data Editor + Job User sur le projet, lecture/écriture sur le bucket.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from bq_utils import bq_ts, build_load_sql, check_columns, run_sql, to_float, to_int, to_ndjson
from keyword_360 import (DEFAULT_GCP_PROJECT, DEFAULT_GCS_BUCKET, gcs_client, light_stem, normalize,
                         tokens)
from progress import progress, track
from univers_mots_cles import DEFAULT_OUT, DEFAULT_PREFIX, INTENT_FR, Store, a2_suggestions, log, now_iso

DEFAULT_DATASET = "univers_mots_cles"
DEFAULT_LOCATION = "US"  # doit être celle du bucket pour que LOAD DATA puisse le lire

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
        ("loaded_at", "TIMESTAMP", "Date de chargement dans BigQuery"),
        ("secteur", "STRING", "Secteur d'activité (vide = Droit)")],
        "added": ["secteur"]},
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
    "ads_volumes": {"description": "A4 (France) et A6 (départements, grandes villes) : volumes et CPC Google Ads, "
                                   "12 mois d'historique, par zone (location_code, voir referentiel.zones_dataforseo)",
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


# Volumes A6 regroupés par territoire. Les volumes départementaux sont répartis entre ressorts au prorata
# de la population (referentiel.parts_departement_juridiction) ; les grandes villes sont des mesures
# directes, à lire à part : elles sont déjà incluses dans leur département.
GEO_VIEW = """CREATE OR REPLACE VIEW `{p}.{ds}.volumes_territoires`
OPTIONS(description="A6 : volume mensuel estimé par mot-clé et par territoire (département, tribunal judiciaire, prud'hommes, cour d'appel, tribunal administratif, cour administrative d'appel, grande ville). Juridictions : volumes départementaux répartis au prorata de la population ; villes : mesure Google Ads directe, déjà comprise dans le département.")
AS
WITH zv AS (
  SELECT a.run_id, a.keyword, a.keyword_norm, a.search_volume, z.zone_type, z.nom, z.code_departement,
         z.code_insee, z.population
  FROM `{p}.{ds}.ads_volumes` a
  JOIN `{p}.referentiel.zones_dataforseo` z USING (location_code)
  WHERE z.actif AND z.zone_type IN ('departement', 'ville')),
parts AS (SELECT * FROM `{p}.referentiel.parts_departement_juridiction`),
pop AS (SELECT type_juridiction, juridiction, SUM(population) AS population FROM parts GROUP BY 1, 2),
dep AS (
  SELECT zv.run_id, p.type_juridiction AS type_territoire, p.juridiction AS code_territoire,
         IF(p.type_juridiction = 'departement', zv.nom, p.juridiction) AS territoire,
         zv.keyword, zv.keyword_norm, zv.search_volume * p.part AS volume
  FROM zv JOIN parts p ON p.code_departement = zv.code_departement
  WHERE zv.zone_type = 'departement')
SELECT d.run_id, d.type_territoire, d.code_territoire, ANY_VALUE(d.territoire) AS territoire, d.keyword_norm,
       ANY_VALUE(d.keyword) AS keyword, SUM(d.volume) AS volume_estime, ANY_VALUE(pop.population) AS population,
       'repartition_population' AS methode
FROM dep d LEFT JOIN pop ON pop.type_juridiction = d.type_territoire AND pop.juridiction = d.code_territoire
GROUP BY d.run_id, d.type_territoire, d.code_territoire, d.keyword_norm
UNION ALL
SELECT run_id, 'ville', code_insee, nom, keyword_norm, keyword, CAST(search_volume AS FLOAT64), population,
       'mesure_directe'
FROM zv WHERE zone_type = 'ville'"""


def create_geo_view(project: str, dataset: str, location: str) -> None:
    from google.cloud import bigquery
    try:
        bigquery.Client(project=project, location=location).query(
            GEO_VIEW.format(p=project, ds=dataset)).result()
        log("  vue volumes_territoires à jour (A6 par département, juridiction et grande ville)")
    except Exception as exc:  # référentiels territoriaux pas encore chargés
        log(f"  ⚠ vue volumes_territoires non créée : {str(exc)[:200]}")


def month_rows(monthly: list[dict] | None) -> list[dict]:
    return [{"month": f"{m['year']:04d}-{m['month']:02d}-01", "search_volume": to_int(m.get("search_volume"))}
            for m in monthly or [] if m.get("year") and m.get("month")]


def build_rows(store: Store) -> dict[str, list[dict]]:
    manifest = store.read("manifest.json")
    notions = store.read("notions.json")
    universe = store.read("universe.json")
    if not (manifest and notions and universe):
        raise ValueError(f"{store.uri} : collecte incomplète (manifest.json, notions.json et "
                         f"universe.json sont nécessaires ; terminez-la avec univers_mots_cles.py --run-id)")
    run_id, p = manifest["run_id"], manifest["params"]
    base = {"run_id": run_id, "collected_at": bq_ts(manifest["started_at"])}

    def stamped(doc):
        return {"run_id": run_id, "collected_at": bq_ts(doc.get("collected_at") or manifest["started_at"])}

    # A4 (France) et A6 (départements, grandes villes) : même format Google Ads, distingués par location_code
    ads_rows, ads_main = [], {}
    files = [("a4", n) for n in store.list("a4")] + [("a6", n) for n in store.list("a6") if not n.startswith("_")]
    for folder, name in track(files, "Lecture des volumes Google Ads (A4, A6)"):
        if name.startswith("_"):
            continue
        doc = store.read(f"{folder}/{name}")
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
    for name in track(store.list("a3"), "Lecture des intentions (A3)"):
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
    for name in track(store.list("a5"), "Lecture de l'historique (A5)"):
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
    for n in track(notions, "Lecture des suggestions (A2)"):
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
    # Chinois, japonais, thaï… s'écrivent sans espaces : la notion est alors cherchée telle quelle dans le mot-clé.
    seed_norm = {n["notion_id"]: normalize(n["seed"]) for n in notions}
    link_rows = [{**base, **l, "contains_seed": seed_stems[l["notion_id"]]
                  <= {light_stem(t) for t in tokens(l["keyword_norm"])}
                  or (not seed_norm[l["notion_id"]].isascii() and seed_norm[l["notion_id"]] in l["keyword_norm"])}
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
               "loaded_at": bq_ts(now_iso()), "secteur": p.get("secteur") or "Droit"}

    return {"runs": [run_row], "notions": notion_rows, "keywords": kw_rows,
            "keyword_notions": link_rows, "autocomplete": ac_rows, "search_intent": intent_rows,
            "ads_volumes": ads_rows, "historical_volumes": hist_rows}




# --------------------------------------------------------------------------- #
# Collectes à charger
# --------------------------------------------------------------------------- #
def open_run(location: str, client, bucket_name: str, prefix: str, out: str) -> Store:
    """gs://bucket/prefixe/<run_id>, dossier local …/<run_id> ou simple <run_id>."""
    location = location.rstrip("/")
    if location.startswith("gs://"):
        bucket, _, path = location.removeprefix("gs://").partition("/")
        run_prefix, _, run_id = path.rpartition("/")
        return Store(Path(out), run_id, client.bucket(bucket), run_prefix or prefix)
    path = Path(location)
    if path.is_dir():  # dossier local ; les NDJSON partent quand même dans le bucket (LOAD DATA)
        return Store(path.parent, path.name, client.bucket(bucket_name), prefix)
    if "/" in location:
        raise ValueError(f"{location} : dossier introuvable")
    return Store(Path(out), location, client.bucket(bucket_name), prefix)


def list_gcs_runs(client, bucket: str, prefix: str) -> list[str]:
    """Toutes les collectes terminées : dossiers <prefix>/<run_id>/ qui contiennent universe.json."""
    rx = re.compile(rf"{re.escape(prefix.strip('/'))}/([^/]+)/universe\.json")
    return sorted(f"gs://{bucket}/{prefix.strip('/')}/{m.group(1)}"
                  for b in client.list_blobs(bucket, prefix=prefix.strip("/") + "/")
                  if (m := rx.fullmatch(b.name)))


# --------------------------------------------------------------------------- #
def main() -> None:
    p = argparse.ArgumentParser(description="Charge les collectes de la famille A dans BigQuery")
    p.add_argument("runs", nargs="*",
                   help="gs://bucket/univers_mots_cles/<run_id>, dossier local ou run_id")
    p.add_argument("--all", action="store_true",
                   help="charger toutes les collectes terminées sous gs://<bucket>/<prefix>/")
    p.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT", DEFAULT_GCP_PROJECT))
    p.add_argument("--dataset", default=os.getenv("BQ_DATASET", DEFAULT_DATASET))
    p.add_argument("--location", default=os.getenv("BQ_LOCATION", DEFAULT_LOCATION),
                   help="emplacement du dataset (compatible avec celui du bucket)")
    p.add_argument("--bucket", default=os.getenv("GCS_BUCKET", DEFAULT_GCS_BUCKET),
                   help="bucket des collectes et des fichiers NDJSON intermédiaires")
    p.add_argument("--prefix", default=DEFAULT_PREFIX, help="dossier racine des collectes dans le bucket")
    p.add_argument("--out", default=DEFAULT_OUT, help="cache local des fichiers lus")
    p.add_argument("--sql-only", action="store_true",
                   help="préparer les NDJSON et afficher le SQL sans l'exécuter")
    a = p.parse_args()
    if not a.runs and not a.all:
        p.error("indiquez au moins une collecte, ou --all")

    bucket_name = a.bucket.removeprefix("gs://").strip("/")
    client = gcs_client(a.project)
    locations = list(a.runs) + (list_gcs_runs(client, bucket_name, a.prefix) if a.all else [])
    if not locations:
        if not a.all:
            sys.exit("Aucune collecte indiquée (donnez un run_id ou --all).")
        base = a.prefix.strip("/") + "/"
        folders = sorted({b.name[len(base):].split("/")[0]
                          for b in client.list_blobs(bucket_name, prefix=base) if b.name.endswith("manifest.json")})
        hint = (f"Collecte(s) inachevée(s), sans universe.json : {', '.join(folders)}. "
                "L'univers n'est construit qu'une fois A1 et A2 terminées pour toutes les notions : "
                "reprenez la collecte avec son run_id et un plafond de dépense suffisant."
                if folders else "Le dossier est vide : lancez d'abord une collecte.")
        sys.exit(f"Aucune collecte terminée sous gs://{bucket_name}/{base}. {hint}")

    uris: dict[str, list[str]] = {t: [] for t in TABLES}
    run_ids: list[str] = []
    for loc in dict.fromkeys(locations):
        store = open_run(loc, client, bucket_name, a.prefix, a.out)
        try:
            rows = build_rows(store)
        except ValueError as exc:
            log(f"  ✗ {exc}")
            continue
        run_id = rows["runs"][0]["run_id"]
        if run_id in run_ids:
            continue
        check_columns(TABLES, rows)
        for table, items in rows.items():
            if items:
                uris[table].append(store.upload(f"bq/{table}.ndjson", to_ndjson(items),
                                                "application/x-ndjson"))
        run_ids.append(run_id)
        log(f"  ☁ {run_id} : " + ", ".join(f"{t} {len(r)}" for t, r in rows.items()))
    if not run_ids:
        sys.exit("Aucune collecte chargeable.")

    sql = build_load_sql(a.project, a.dataset, a.location, DATASET_DESCRIPTION, TABLES,
                         "run_id", run_ids, uris, "univers_mots_cles_bq.py")
    if a.sql_only:
        print(sql)
        return
    progress("Chargement dans BigQuery (requête unique, quelques secondes à quelques minutes)", force=True)
    counts = run_sql(sql, a.project, a.location)
    log(f"\n✔ {len(run_ids)} collecte(s) chargée(s) dans {a.project}.{a.dataset}")
    for table, n in counts:
        log(f"  {table:<20} {n:>8} lignes")
    create_geo_view(a.project, a.dataset, a.location)


if __name__ == "__main__":
    main()
