#!/usr/bin/env python3
"""
radar_sites.py — Radar des marchés : les sites et boutiques présents dans Google sur les recherches d'un marché.

  python3 radar_sites.py --marche "Travaux" --recherches "serrurier ; plombier" --dry-run
  python3 radar_sites.py --marche "Travaux" --recherches "serrurier ; plombier" --max-cost 0.2 --load

  1. sites      DataForSEO Labs (serp_competitors) : sites classés sur l'ensemble des recherches, avec leur trafic estimé
  2. pages      première page de Google pour les premières recherches : annonces payantes, boutiques avec prix, entreprises locales
Le type de site (boutique, comparateur, site public…) est déduit à la lecture (console/lib/sites.js) : il peut être amélioré sans repayer.
Fichiers : gs://minibase/radar_sites/<run_id>/ ; tables univers_mots_cles.radar_sites et radar_sites_runs.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import bq_utils
from keyword_360 import normalize
from mots_client import PRIX, RECHERCHE, SERP, Collecte, liste, masquee, site
from progress import Counter
from radar import Arret
from univers_mots_cles import ApiFatal, BudgetExceeded, DataForSEO, Store, now_iso

PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "test-barometre-juridique")
BUCKET = os.getenv("GCS_BUCKET", "minibase")
DATASET = "univers_mots_cles"
CONCURRENTS = "dataforseo_labs/google/serp_competitors/live"
SITES_MAX, RECHERCHES_MAX = 100, 50
BOUTIQUES = {"shopping", "popular_products", "google_shopping", "product_considerations", "refine_products"}


class CollecteSites(Collecte):
    @staticmethod
    def prix(endpoint: str) -> float:
        return PRIX["serp"] if endpoint == SERP else PRIX["labs_task"] + SITES_MAX * PRIX["labs_item"]


def estimer(pages: int) -> dict:
    lignes = [["Sites présents sur ces recherches", 1, CollecteSites.prix(CONCURRENTS)], ["Premières pages de Google", pages, pages * PRIX["serp"]]]
    return {"rows": lignes, "total": round(sum(x[2] for x in lignes), 4)}


def domaine(texte: str | None) -> str | None:
    """Nom de domaine propre, sans « www. » ; None si ce n'en est pas un."""
    d = re.sub(r"^(https?://)?(www\.)?", "", (texte or "").strip().lower()).split("/")[0].split("?")[0]
    return d if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", d) else None


def rassembler(concurrents: list[dict], pages: dict[str, list[dict]]) -> list[dict]:
    """Une ligne par site : concurrents de Labs, puis ce que montrent les premières pages lues."""
    sites: dict[str, dict] = {}

    def fiche(cle: str, dom: str | None) -> dict:
        return sites.setdefault(cle, {"site": cle, "domaine": dom, "titre": None, "url": None, "recherches": [], "rang": None, "trafic": None,
                                      "publicite": False, "annonce": None, "boutique": False, "prix": None, "local": False})

    def vu(f: dict, recherche: str) -> None:
        if recherche not in f["recherches"]:
            f["recherches"].append(recherche)

    for r in concurrents or []:
        for i in r.get("items") or []:
            if not (d := domaine(i.get("domain"))):
                continue
            f = fiche(d, d)
            f["trafic"], f["rang"] = bq_utils.to_float(i.get("etv")), bq_utils.to_float(i.get("median_position"))
            for k in i.get("keywords_positions") or {}:
                vu(f, k)
    for recherche, resultat in pages.items():
        for i in (x for r in resultat or [] for x in r.get("items") or []):
            typ = i.get("type")
            if typ in ("organic", "paid", "local_pack"):
                d = domaine(i.get("domain")) if not (i.get("url") and masquee(i["url"])) else domaine(site(i))
                d = d if d and not d.startswith("google.") else None
                if not d:
                    continue
                f = fiche(d, d)
                vu(f, recherche)
                if typ == "paid":
                    f["publicite"], f["annonce"] = True, f["annonce"] or i.get("title")
                elif typ == "local_pack":
                    f["local"] = True
                    f["titre"] = f["titre"] or i.get("title")
                else:
                    f["titre"] = f["titre"] or i.get("title")
                    f["url"] = f["url"] or (None if masquee(i["url"]) else i["url"]) if i.get("url") else f["url"]
                    f["rang"] = f["rang"] or i.get("rank_group")
            elif typ in BOUTIQUES:
                for p in i.get("items") or []:
                    nom = next((p[k] for k in ("seller", "source", "domain") if isinstance(p, dict) and isinstance(p.get(k), str) and p[k].strip()), None)
                    if not nom:
                        continue
                    d = domaine(p.get("domain")) or domaine(nom)
                    # « Leroy Merlin » et leroymerlin.fr sont le même site quand il est déjà connu.
                    colle = re.sub(r"[^a-z0-9]", "", normalize(nom))
                    d = d or next((k for k, s in sites.items() if s["domaine"] and re.sub(r"[^a-z0-9]", "", k.rsplit(".", 1)[0]) == colle), None)
                    f = fiche(d or nom.strip(), d)
                    vu(f, recherche)
                    f["boutique"] = True
                    prix = p.get("price")
                    valeur, devise = (prix.get("current"), prix.get("currency")) if isinstance(prix, dict) else (None, None)
                    if f["prix"] is None and valeur:
                        f["prix"] = f"{valeur} {devise or ''}".strip()
    return sorted(sites.values(), key=lambda f: (-f["publicite"], -len(f["recherches"]), -(f["trafic"] or 0), f["site"]))[:200]


def collecter(c: Collecte, recherches: list[str], pages: int) -> dict:
    lues = recherches[:pages]
    compte = Counter("Sites du marché", 1 + len(lues))
    concurrents = c.appel("sites", CONCURRENTS, {"keywords": [r.lower() for r in recherches], "limit": SITES_MAX})
    compte.tick(cost=round(c.api.spent, 3))
    resultats = {}
    for n, r in enumerate(lues):
        resultats[r.lower()] = c.appel(f"pages/{n:02d}", SERP, {"keyword": r, **RECHERCHE})
        compte.tick(cost=round(c.api.spent, 3))
    return {"sites": rassembler(concurrents, resultats), "recherches": recherches, "pages": sum(bool(x) for x in resultats.values()), "erreurs": c.erreurs}


CLE = [("run_key", "STRING", "Identifiant de la collecte"), ("collected_at", "TIMESTAMP", "Fin de la collecte (UTC)"),
       ("location_code", "INT64", "Code du pays"), ("marche", "STRING", "Nom du marché"), ("marche_norm", "STRING", "Nom normalisé, pour le relier au Radar")]
TABLES = {
    "radar_sites_runs": {"description": "Sites d'un marché du Radar : une ligne par collecte (radar_sites.py).", "cluster": ["run_key"], "columns": [
        *CLE, ("language_code", "STRING", "Langue"), ("recherches", "ARRAY<STRING>", "Recherches étudiées"), ("pages", "INT64", "Premières pages de Google lues"),
        ("sites", "INT64", "Sites trouvés"), ("cout", "FLOAT64", "Coût DataForSEO ($)"), ("gcs_uri", "STRING", "Fichiers d'origine")]},
    "radar_sites": {"description": "Sites et boutiques présents dans Google sur les recherches d'un marché (radar_sites.py).", "cluster": ["run_key"], "columns": [
        *CLE, ("site", "STRING", "Domaine, ou nom du vendeur si Google ne donne pas son adresse"), ("domaine", "STRING", "Domaine, vide s'il est inconnu"),
        ("titre", "STRING", "Titre de la page affichée"), ("url", "STRING", "Page affichée"), ("recherches", "ARRAY<STRING>", "Recherches où le site apparaît"),
        ("rang", "FLOAT64", "Rang médian dans Google"), ("trafic", "FLOAT64", "Visites par mois estimées sur ces recherches"),
        ("publicite", "BOOL", "Annonce payante vue au moment de la collecte"), ("annonce", "STRING", "Titre de l'annonce"),
        ("boutique", "BOOL", "Produit vu dans les résultats d'achat"), ("prix", "STRING", "Exemple de prix affiché"), ("local", "BOOL", "Fiche d'entreprise locale")]},
}


def lignes_bq(run_id: str, a, r: dict, uri: str) -> dict[str, list[dict]]:
    tete = {"run_key": run_id, "collected_at": bq_utils.bq_ts(r["collected_at"]), "location_code": a.location, "marche": a.marche.strip(), "marche_norm": normalize(a.marche)}
    rows = {"radar_sites_runs": [{**tete, "language_code": a.lang, "recherches": r["recherches"], "pages": r["pages"], "sites": len(r["sites"]), "cout": r["cout"], "gcs_uri": uri}],
            "radar_sites": [{**tete, **s} for s in r["sites"]]}
    bq_utils.check_columns(TABLES, rows)
    return rows


def charger(store: Store, run_id: str, a, r: dict) -> None:
    uris = {t: [store.upload(f"bq/{t}.ndjson", bq_utils.to_ndjson(v), "application/x-ndjson")] for t, v in lignes_bq(run_id, a, r, store.uri).items() if v}
    sql = bq_utils.build_load_sql(PROJECT, DATASET, "US", "Univers de mots-clés", TABLES, "run_key", [run_id], uris, "radar_sites.py")
    for t, n in bq_utils.run_sql(sql, PROJECT, "US"):
        print(f"  {t:<20} {n} lignes")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--marche", required=True, help="nom du marché, comme dans le Radar")
    p.add_argument("--recherches", required=True, help="recherches du marché, séparées par des points-virgules")
    p.add_argument("--location", type=int, default=2250)
    p.add_argument("--lang", default="fr")
    p.add_argument("--pages", type=int, default=5, help="premières pages de Google à lire")
    p.add_argument("--max-cost", type=float, default=0.2)
    p.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--load", action="store_true", help="charger dans BigQuery")
    p.add_argument("--no-gcs", action="store_true")
    a = p.parse_args(argv)
    try:
        recherches = liste(a.recherches)[:RECHERCHES_MAX]
        if not recherches or not normalize(a.marche):
            raise Arret("indiquez le nom du marché et au moins une recherche")
        est = estimer(min(a.pages, len(recherches)))
        print(f"Coût maximal estimé : {est['total']:.3f} $ pour {len(recherches)} recherche(s)")
        if a.dry_run:
            return 0
        if est["total"] > a.max_cost:
            raise Arret(f"coût maximal estimé {est['total']:.3f} $ > plafond {a.max_cost:.2f} $ : rien n'a été dépensé")
        login, mdp = os.getenv("DATAFORSEO_LOGIN"), os.getenv("DATAFORSEO_PASSWORD")
        if not login or not mdp:
            raise Arret("identifiants DataForSEO absents")
        bucket = None
        if not a.no_gcs:
            from google.cloud import storage
            bucket = storage.Client(project=PROJECT).bucket(BUCKET)
        store = Store(Path("resultats/radar_sites"), a.run_id, bucket, "radar_sites")
        # Les réponses payées ne valent que pour ces réglages.
        reglages = {"marche": normalize(a.marche), "recherches": recherches, "location": a.location, "lang": a.lang}
        if (anciens := store.read("reglages.json")) and anciens != reglages:
            raise Arret(f"la collecte {a.run_id} a été faite avec d'autres réglages : remettez les mêmes, ou laissez l'identifiant vide")
        store.write("reglages.json", reglages)
        api = DataForSEO(login, mdp, a.max_cost, (store.read("cout.json") or {}).get("total", 0.0))
        c = CollecteSites(api, store, a.location, a.lang)
        try:
            r = collecter(c, recherches, a.pages)
        finally:
            store.write("cout.json", {"total": round(api.spent, 4)})
        if not r["sites"]:
            raise Arret("aucun site trouvé" + (f" : {r['erreurs'][0]}" if r["erreurs"] else " pour ces recherches"))
        r.update(collected_at=now_iso(), cout=round(api.spent, 4))
        store.write("sites.json", r)
        print(f"✔ {len(r['sites'])} sites, dont {sum(s['publicite'] for s in r['sites'])} avec une annonce · {api.spent:.3f} $")
        for e in r["erreurs"]:
            print(f"  ⚠ {e}")
        if a.load:
            charger(store, a.run_id, a, r)
    except (Arret, ApiFatal, BudgetExceeded) as exc:
        sys.exit(f"⛔ {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
