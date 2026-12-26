#!/usr/bin/env python3
"""
radar.py — Radar des marchés : les recherches d'un pays où des annonceurs paient déjà cher, sans mot de départ.

  python3 radar.py --dry-run                 # coût maximal, gratuit
  python3 radar.py --max-cost 0.5 --load     # recherche et chargement dans BigQuery

DataForSEO Labs (top_searches) liste les recherches les plus demandées d'un pays, filtrées par prix du clic,
concurrence publicitaire et volume. Le tri par marché est fait à la lecture (console/lib/radar.js), pas ici :
il peut être amélioré sans repayer.
Fichiers : gs://minibase/radar/<run_id>/ ; tables univers_mots_cles.radar et radar_runs.
Une recherche interrompue se reprend avec --run-id : les pages déjà payées sont relues.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import bq_utils
from keyword_360 import normalize
from progress import Counter
from univers_mots_cles import INTENT_FR, ApiFatal, BudgetExceeded, DataForSEO, Store, fatal_status, now_iso

PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "test-barometre-juridique")
BUCKET = os.getenv("GCS_BUCKET", "minibase")
DATASET = "univers_mots_cles"
ENDPOINT = "dataforseo_labs/google/top_searches/live"
PAGE = 1000                                  # maximum par appel
PRIX_TACHE, PRIX_LIGNE = 0.012, 0.00012      # tarif général de DataForSEO Labs, vérifié sur la première page


class Arret(Exception):
    pass


def pages(nombre: int) -> list[tuple[int, int]]:
    """(début, nombre de lignes) de chaque appel."""
    return [(d, min(PAGE, nombre - d)) for d in range(0, nombre, PAGE)]


def estimer(nombre: int) -> dict:
    lots = pages(nombre)
    return {"appels": len(lots), "total": round(sum(PRIX_TACHE + n * PRIX_LIGNE for _, n in lots), 4)}


def filtres(a) -> list:
    f = [["keyword_info.cpc", ">=", a.clic_min], "and", ["keyword_info.competition", ">=", a.concurrence_min / 100],
         "and", ["keyword_info.search_volume", ">=", a.volume_min]]
    if a.volume_max:
        f += ["and", ["keyword_info.search_volume", "<=", a.volume_max]]
    if a.contient:  # % et _ sont des jokers de « like » : ils sont retirés
        f += ["and", ["keyword", "like", f"%{re.sub(r'[%_]', ' ', a.contient).strip().lower()}%"]]
    return f


def ligne(item: dict) -> dict | None:
    """Une recherche de l'API au format de la table ; None si une donnée essentielle manque."""
    item = item.get("keyword_data") or item
    info = item.get("keyword_info") or {}
    kw, volume, cpc, conc = item.get("keyword"), info.get("search_volume"), info.get("cpc"), info.get("competition")
    if not kw or not normalize(kw) or not volume or not cpc or conc is None:
        return None
    mois = sorted((m["year"], m["month"], m["search_volume"]) for m in info.get("monthly_searches") or []
                  if m.get("year") and m.get("month") and m.get("search_volume") is not None)[-12:]
    intention = (item.get("search_intent_info") or {}).get("main_intent")
    return {"keyword": kw, "keyword_norm": normalize(kw), "volume": int(volume), "cpc": float(cpc), "concurrence": round(100 * conc),
            "intent": INTENT_FR.get(intention, intention), "difficulte": bq_utils.to_int((item.get("keyword_properties") or {}).get("keyword_difficulty")),
            "enchere_basse": bq_utils.to_float(info.get("low_top_of_page_bid")), "enchere_haute": bq_utils.to_float(info.get("high_top_of_page_bid")),
            "serie": " ".join(f"{y}-{m:02d}:{v}" for y, m, v in mois) or None}


def chercher(api: DataForSEO, store: Store, a) -> dict:
    lots, vues, erreurs = pages(a.nombre), {}, []
    c, prevu, disponibles, lues = Counter("Recherche des marchés", len(lots)), PRIX_TACHE + PAGE * PRIX_LIGNE, None, 0
    for debut, n in lots:
        nom = f"pages/{debut:05d}-{n}.json"
        doc = store.read(nom)
        if not doc:
            avant = api.spent
            try:
                t = api.live(ENDPOINT, {"location_code": a.location, "language_code": a.lang, "limit": n, "offset": debut, "filters": filtres(a)}, prevu)
            except BudgetExceeded:
                if not lues:
                    raise
                erreurs.append(f"plafond atteint : recherche arrêtée après {lues} résultats")
                break
            code = t.get("status_code")
            if fatal_status(code):
                raise ApiFatal(f"{t.get('status_message')} ({code} sur {ENDPOINT})")
            if code not in (20000, 40102):  # 40102 : aucun résultat
                raise Arret(f"DataForSEO a refusé la recherche : {code} {t.get('status_message')}")
            prevu = max(prevu, api.spent - avant)  # si le tarif réel est plus haut que prévu, le plafond en tient compte
            doc = {"collected_at": now_iso(), "cost": t.get("cost"), "result": t.get("result") or []}
            store.write(nom, doc)
        items = [i for r in doc["result"] for i in r.get("items") or []]
        disponibles = next((r["total_count"] for r in doc["result"] if r.get("total_count") is not None), disponibles)
        lues += len(items)
        for x in filter(None, map(ligne, items)):
            vues.setdefault(x["keyword_norm"], x)
        c.tick(cost=round(api.spent, 2))
        if len(items) < n:
            break
    return {"lignes": list(vues.values()), "lues": lues, "disponibles": disponibles, "erreurs": erreurs}


CLE = [("run_key", "STRING", "Identifiant de la recherche"), ("collected_at", "TIMESTAMP", "Fin de la recherche (UTC)"),
       ("location_code", "INT64", "Code du pays"), ("language_code", "STRING", "Langue")]
TABLES = {
    "radar_runs": {"description": "Radar des marchés : une ligne par recherche sans mot de départ (radar.py).", "cluster": ["run_key"], "added": ("volume_max",), "columns": [
        *CLE, ("clic_min", "FLOAT64", "Prix du clic minimal ($)"), ("concurrence_min", "INT64", "Concurrence minimale (0 à 100)"),
        ("volume_min", "INT64", "Recherches par mois minimales"), ("volume_max", "INT64", "Recherches par mois maximales, vide sans limite"),
        ("contient", "STRING", "Mot imposé, vide sinon"),
        ("gardees", "INT64", "Recherches enregistrées"), ("disponibles", "INT64", "Recherches qui passent les filtres chez DataForSEO"),
        ("cout", "FLOAT64", "Coût DataForSEO ($)"), ("gcs_uri", "STRING", "Fichiers d'origine")]},
    "radar": {"description": "Radar des marchés : recherches où des annonceurs paient déjà, sans mot de départ (radar.py).", "cluster": ["run_key"], "columns": [
        *CLE, ("keyword", "STRING", "Recherche"), ("keyword_norm", "STRING", "Forme normalisée"), ("volume", "INT64", "Recherches par mois"),
        ("cpc", "FLOAT64", "Prix moyen du clic ($)"), ("concurrence", "INT64", "Concurrence publicitaire (0 à 100)"),
        ("intent", "STRING", "Intention principale"), ("difficulte", "INT64", "Difficulté d'apparaître en première page (0 à 100)"),
        ("enchere_basse", "FLOAT64", "Enchère basse de haut de page ($)"), ("enchere_haute", "FLOAT64", "Enchère haute de haut de page ($)"),
        ("serie", "STRING", "Douze derniers mois : AAAA-MM:recherches, séparés par des espaces")]},
}


def lignes_bq(run_id: str, a, r: dict, uri: str) -> dict[str, list[dict]]:
    tete = {"run_key": run_id, "collected_at": bq_utils.bq_ts(r["collected_at"]), "location_code": a.location, "language_code": a.lang}
    rows = {"radar_runs": [{**tete, "clic_min": a.clic_min, "concurrence_min": a.concurrence_min, "volume_min": a.volume_min,
                            "volume_max": a.volume_max or None, "contient": a.contient or None,
                            "gardees": len(r["lignes"]), "disponibles": r["disponibles"], "cout": r["cout"], "gcs_uri": uri}],
            "radar": [{**tete, **x} for x in r["lignes"]]}
    bq_utils.check_columns(TABLES, rows)
    return rows


def charger(store: Store, run_id: str, a, r: dict) -> None:
    rows = lignes_bq(run_id, a, r, store.uri)
    uris = {t: [store.upload(f"bq/{t}.ndjson", bq_utils.to_ndjson(v), "application/x-ndjson")] for t, v in rows.items() if v}
    sql = bq_utils.build_load_sql(PROJECT, DATASET, "US", "Univers de mots-clés", TABLES, "run_key", [run_id], uris, "radar.py")
    for t, n in bq_utils.run_sql(sql, PROJECT, "US"):
        print(f"  {t:<20} {n} lignes")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--location", type=int, default=2250)
    p.add_argument("--lang", default="fr")
    p.add_argument("--nombre", type=int, default=1000, help="recherches à lire, les plus demandées d'abord")
    p.add_argument("--clic-min", type=float, default=3.0, help="prix du clic minimal ($)")
    p.add_argument("--concurrence-min", type=int, default=40, help="concurrence publicitaire minimale (0 à 100)")
    p.add_argument("--volume-min", type=int, default=200, help="recherches par mois minimales")
    p.add_argument("--volume-max", type=int, default=10000, help="recherches par mois maximales : au-delà, surtout des marques (0 = sans limite)")
    p.add_argument("--contient", default="", help="mot que la recherche doit contenir (facultatif)")
    p.add_argument("--max-cost", type=float, default=0.5)
    p.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--load", action="store_true", help="charger dans BigQuery")
    p.add_argument("--no-gcs", action="store_true")
    a = p.parse_args(argv)
    try:
        est = estimer(a.nombre)
        print(f"Coût maximal estimé : {est['total']:.2f} $ pour {a.nombre} recherches, en {est['appels']} appel(s)")
        if a.volume_max and a.volume_max < a.volume_min:
            raise Arret("le maximum de recherches par mois est plus petit que le minimum")
        if a.dry_run:
            return 0
        if est["total"] > a.max_cost:
            raise Arret(f"coût maximal estimé {est['total']:.2f} $ > plafond {a.max_cost:.2f} $ : rien n'a été dépensé")
        login, mdp = os.getenv("DATAFORSEO_LOGIN"), os.getenv("DATAFORSEO_PASSWORD")
        if not login or not mdp:
            raise Arret("identifiants DataForSEO absents")
        bucket = None
        if not a.no_gcs:
            from google.cloud import storage
            bucket = storage.Client(project=PROJECT).bucket(BUCKET)
        store = Store(Path("resultats/radar"), a.run_id, bucket, "radar")
        # Les pages payées ne valent que pour les réglages qui les ont produites.
        reglages = {k: getattr(a, k) for k in ("location", "lang", "clic_min", "concurrence_min", "volume_min", "volume_max", "contient")}
        if (anciens := store.read("reglages.json")) and {"volume_max": 0, **anciens} != reglages:  # les premières recherches n'avaient pas de maximum
            raise Arret(f"la recherche {a.run_id} a été faite avec d'autres réglages : remettez les mêmes, ou laissez l'identifiant vide")
        store.write("reglages.json", reglages)
        api = DataForSEO(login, mdp, a.max_cost, (store.read("cout.json") or {}).get("total", 0.0))
        try:
            r = chercher(api, store, a)
        finally:
            store.write("cout.json", {"total": round(api.spent, 4)})
        if not r["lignes"]:
            raise Arret("aucune recherche ne passe ces filtres : baissez le prix du clic, la concurrence ou le volume")
        r.update(collected_at=now_iso(), cout=round(api.spent, 4))
        store.write("radar.json", r)
        print(f"✔ {len(r['lignes'])} recherches enregistrées sur {r['disponibles'] or '?'} disponibles · {api.spent:.3f} $")
        for e in r["erreurs"]:
            print(f"  ⚠ {e}")
        if a.load:
            charger(store, a.run_id, a, r)
    except (Arret, ApiFatal, BudgetExceeded) as exc:
        sys.exit(f"⛔ {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
