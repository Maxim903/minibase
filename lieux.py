#!/usr/bin/env python3
"""
lieux.py — Pays et villes référencés par DataForSEO, avec leurs codes, et langues admises par service.

  python3 lieux.py --check    # lit les listes et affiche les contrôles, sans rien écrire
  python3 lieux.py --load     # les écrit dans BigQuery et dans le bucket (lu par la console)

Sources (appels gratuits) : lieux des résultats Google (SERP), lieux Google Ads, pays et langues Labs.
Sorties :
  BigQuery  referentiel.lieux_dataforseo           une ligne par lieu
  Bucket    referentiels/lieux/<ISO>.json          les lieux d'un pays, chargés à la demande par la console
            referentiels/lieux/pays.json           la liste des pays (écrite en dernier)
Les codes postaux (près de la moitié de la liste d'origine) ne sont pas repris.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from progress import progress

PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "test-barometre-juridique")
BUCKET = os.getenv("GCS_BUCKET", "minibase")
PREFIXE = "referentiels/lieux/"
FRANCE = 2250

VILLES = {"City", "Municipality", "Commune", "Post town", "Municipality District"}
REGIONS = {"Country", "Region", "State", "Province", "Department", "County", "Canton", "Governorate", "Prefecture",
           "Division", "Territory", "Autonomous Community", "Union Territory", "DMA Region", "TV Region", "City Region",
           "Congressional District"}
SERP, ADS = 1, 2  # services qui acceptent le lieu : 1 = résultats Google, 2 = Google Ads, 3 = les deux

# Codes de langue (listes DataForSEO de décembre 2026). La console emploie les codes de Labs.
LANGUES_ADS = set("ar bn bg ca zh_CN zh_TW hr cs da nl en et fa fi fr de el iw hi hu is id it ja ko lv lt ms no pl pt ro "
                  "ru sr sk sl es sv tl ta te th tr uk ur vi".split())
LANGUES_IA = set("af ak sq am ar hy az eu be bn bs bg my ca ceb zh-CN zh-TW hr cs da nl en et fo fa fil fi fr fy gl ka de "
                 "el gu ha he hi hu is id ga it ja kn kk km rw ko ky lo lv lt mk ms ml mt mi mr mn ne no or om ps pl pt-BR "
                 "pt-PT pa qu ro rm ru sr sr-Latn st sd si sk sl so es sw sv tg ta te th tn tr tk uk ur uz vi cy wo yo zu".split())
PORTUGAL = 2620


def langue_google(lang: str) -> str:
    """Résultats Google et suggestions : le norvégien s'y écrit « no », et non « nb »."""
    return {"nb": "no"}.get(lang, lang)


def langue_ads(lang: str) -> dict:
    """Champ de langue d'une tâche Google Ads. Langue inconnue de Google Ads : aucun champ, donc toutes langues."""
    code = {"he": "iw", "nb": "no"}.get(lang, lang.replace("-", "_"))
    if code not in LANGUES_ADS:
        code = lang.split("-")[0]
    return {"language_code": code} if code in LANGUES_ADS else {}


def langue_ia(lang: str, location: int = FRANCE) -> str | None:
    """Langue du Mode IA, ou None s'il ne la connaît pas."""
    code = {"nb": "no", "tl": "fil", "iw": "he", "pt": "pt-PT" if location == PORTUGAL else "pt-BR"}.get(lang, lang)
    return code if code in LANGUES_IA else code.split("-")[0] if code.split("-")[0] in LANGUES_IA else None


# --------------------------------------------------------------------------- #
# Lecture de DataForSEO (gratuit)
# --------------------------------------------------------------------------- #
def lire(chemin: str) -> list[dict]:
    login, pwd = os.getenv("DATAFORSEO_LOGIN"), os.getenv("DATAFORSEO_PASSWORD")
    if not (login and pwd):
        raise RuntimeError("DATAFORSEO_LOGIN et DATAFORSEO_PASSWORD sont nécessaires")
    api = os.getenv("DATAFORSEO_API", "https://api.dataforseo.com/v3").rstrip("/")
    jeton = base64.b64encode(f"{login}:{pwd}".encode()).decode()
    req = urllib.request.Request(f"{api}/{chemin}", headers={"Authorization": f"Basic {jeton}"})
    with urllib.request.urlopen(req, timeout=180) as r:
        tache = (json.load(r).get("tasks") or [{}])[0]
    if tache.get("status_code") != 20000:
        raise RuntimeError(f"DataForSEO : {tache.get('status_code')} {tache.get('status_message')}")
    return tache.get("result") or []


def verifier_labs(location: int, lang: str) -> None:
    """Avant toute dépense : l'univers de mots-clés (Labs) ne couvre que certains pays, dans certaines langues."""
    if (location, lang) == (FRANCE, "fr"):
        return
    pays = {p["location_code"]: p for p in lire("dataforseo_labs/locations_and_languages")}
    if location not in pays:
        sys.exit(f"Le code {location} n'est pas un pays couvert par la base de mots-clés de DataForSEO. "
                 "Choisissez un pays entier marqué « mots-clés » dans l'onglet Pays et villes. Rien n'a été dépensé.")
    langues = [x["language_code"] for x in pays[location]["available_languages"]]
    if lang not in langues:
        sys.exit(f"Pour {pays[location]['location_name']}, la base de mots-clés existe en : {', '.join(langues)} "
                 f"(langue demandée : {lang}). Rien n'a été dépensé.")


# --------------------------------------------------------------------------- #
# Construction et contrôles
# --------------------------------------------------------------------------- #
def categorie(typ: str) -> str:
    return "ville" if typ in VILLES else "region" if typ in REGIONS else "quartier" if typ not in (
        "Airport", "University", "National Park") else "autre"


def construire(serp: list[dict], ads: list[dict], labs: list[dict]) -> tuple[list[dict], dict[str, list[dict]]]:
    """(pays, {ISO: lieux}). Un pays est le lieu sans parent de chaque code ISO."""
    lieux: dict[int, dict] = {}
    for service, liste in ((SERP, serp), (ADS, ads)):
        for x in liste:
            if x["location_type"] == "Postal Code":
                continue
            lieux.setdefault(x["location_code"], {**x, "services": 0})["services"] |= service
    langues = {x["location_code"]: [y["language_code"] for y in x["available_languages"]] for x in labs}
    par_pays = defaultdict(list)
    for x in lieux.values():
        par_pays[x["country_iso_code"]].append(x)
    pays, details = [], {}
    for iso, xs in sorted(par_pays.items()):
        racine = next((x for x in xs if x["location_code_parent"] is None), None)
        nom = racine["location_name"] if racine else xs[0]["location_name"].split(",")[-1]
        suite = [{"code": x["location_code"], "nom": x["location_name"].split(",")[0],
                  "region": ", ".join(x["location_name"].split(",")[1:-1]), "type": x["location_type"],
                  "categorie": categorie(x["location_type"]), "services": x["services"]}
                 for x in xs if x is not racine]
        suite.sort(key=lambda r: (r["nom"], r["region"], r["code"]))
        details[iso] = suite
        pays.append({"iso": iso, "nom": nom, "code": racine["location_code"] if racine else None,
                     "services": racine["services"] if racine else 0,
                     "langues_labs": langues.get(racine["location_code"], []) if racine else [],
                     "villes": sum(r["categorie"] == "ville" for r in suite), "lieux": len(suite)})
    return pays, details


def controler(pays: list[dict], details: dict[str, list[dict]]) -> tuple[bool, list[str]]:
    par_iso = {p["iso"]: p for p in pays}
    codes = [p["code"] for p in pays if p["code"]] + [r["code"] for xs in details.values() for r in xs]
    villes = sum(p["villes"] for p in pays)
    lyon = next((r["code"] for r in details.get("FR", []) if r["nom"] == "Lyon" and r["type"] == "City"), None)
    tests = [(len(pays) >= 200, f"{len(pays)} pays et territoires"), (villes >= 60000, f"{villes} villes et communes"),
             (len(codes) == len(set(codes)), f"{len(codes)} lieux, codes tous différents"),
             (par_iso.get("FR", {}).get("code") == FRANCE and lyon == 1006410, "France (2250) et Lyon (1006410) retrouvées"),
             (sum(bool(p["langues_labs"]) for p in pays) >= 80, f"{sum(bool(p['langues_labs']) for p in pays)} pays avec une base de mots-clés")]
    rapport = [f"  {'✓' if ok else '✗'} {texte}" for ok, texte in tests]
    sans_code = [p["nom"] for p in pays if not p["code"]]
    if sans_code:
        rapport.append(f"  ⚠ sans code de pays chez DataForSEO : {', '.join(sans_code)}")
    sans_ville = [p["nom"] for p in pays if not p["villes"]]
    rapport.append(f"  ⚠ {len(sans_ville)} territoires sans aucune ville chez DataForSEO : {', '.join(sans_ville)}")
    return all(ok for ok, _ in tests), rapport


# --------------------------------------------------------------------------- #
# Écriture
# --------------------------------------------------------------------------- #
def ecrire(pays: list[dict], details: dict[str, list[dict]], langues: list[dict]) -> None:
    from google.cloud import bigquery, storage
    progress("Écriture dans BigQuery", 1, 3, force=True)
    F = bigquery.SchemaField
    schema = [F("location_code", "INTEGER", description="Code du lieu chez DataForSEO et Google"),
              F("nom", "STRING", description="Nom du lieu (en anglais, sans accents, comme chez Google)"),
              F("region", "STRING", description="Région ou niveaux supérieurs"),
              F("type", "STRING", description="Type Google (City, Region, Country…)"),
              F("categorie", "STRING", description="pays, ville, region, quartier ou autre"),
              F("pays_iso", "STRING", description="Code ISO du pays"), F("pays_code", "INTEGER", description="Code du pays"),
              F("pays_nom", "STRING", description="Nom du pays"),
              F("resultats_google", "BOOLEAN", description="Accepté pour les résultats Google"),
              F("google_ads", "BOOLEAN", description="Accepté pour les volumes Google Ads"),
              F("langues_labs", "STRING", mode="REPEATED", description="Pays : langues de la base de mots-clés Labs")]
    lignes = []
    for p in pays:
        base = {"pays_iso": p["iso"], "pays_code": p["code"], "pays_nom": p["nom"]}
        if p["code"]:
            lignes.append({**base, "location_code": p["code"], "nom": p["nom"], "type": "Country", "categorie": "pays",
                           "resultats_google": bool(p["services"] & SERP), "google_ads": bool(p["services"] & ADS),
                           "langues_labs": p["langues_labs"]})
        lignes += [{**base, "location_code": r["code"], "nom": r["nom"], "region": r["region"] or None, "type": r["type"],
                    "categorie": r["categorie"], "resultats_google": bool(r["services"] & SERP),
                    "google_ads": bool(r["services"] & ADS), "langues_labs": []} for r in details[p["iso"]]]
    client = bigquery.Client(project=PROJECT)
    table = f"{PROJECT}.referentiel.lieux_dataforseo"
    client.load_table_from_json(lignes, table, job_config=bigquery.LoadJobConfig(
        schema=schema, write_disposition="WRITE_TRUNCATE", clustering_fields=["location_code"],
        destination_table_description="Pays, régions et villes référencés par DataForSEO (hors codes postaux)")).result()
    print(f"  lieux_dataforseo {len(lignes)} lignes")

    progress("Écriture dans le bucket", 2, 3, force=True)
    bucket = storage.Client(project=PROJECT).bucket(BUCKET)

    def deposer(nom: str, contenu) -> None:
        bucket.blob(PREFIXE + nom).upload_from_string(
            json.dumps(contenu, ensure_ascii=False, separators=(",", ":")), content_type="application/json")
    with ThreadPoolExecutor(max_workers=16) as pool:
        # Tableaux plutôt qu'objets : le fichier du plus grand pays reste sous la limite de réponse de Vercel.
        list(pool.map(lambda iso: deposer(f"{iso}.json", {"iso": iso, "colonnes": ["code", "nom", "region", "type", "categorie", "services"],
                      "lieux": [[r[k] for k in ("code", "nom", "region", "type", "categorie", "services")] for r in details[iso]]}), details))
    deposer("pays.json", {"mis_a_jour_le": datetime.now(timezone.utc).isoformat(timespec="seconds"), "pays": pays,
                          "langues": [[x["language_code"], x["language_name"]] for x in langues]})


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--load", action="store_true")
    a = p.parse_args()
    progress("Lecture des lieux DataForSEO", 0, 3, force=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        serp, ads, labs, langues = pool.map(lire, (
            "serp/google/locations", "keywords_data/google_ads/locations", "dataforseo_labs/locations_and_languages",
            "serp/google/languages"))
    pays, details = construire(serp, ads, labs)
    ok, rapport = controler(pays, details)
    print("Contrôles :", *rapport, sep="\n")
    print("Types :", ", ".join(f"{t} {n}" for t, n in Counter(r["type"] for xs in details.values() for r in xs).most_common(12)))
    if not ok:
        sys.exit("⛔ Contrôles en échec : rien n'a été écrit.")
    if a.load:
        ecrire(pays, details, langues)
        print(f"✔ {len(pays)} pays chargés, avec leurs villes et leurs codes")
    else:
        print("✔ Contrôles réussis (rien n'a été écrit)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
