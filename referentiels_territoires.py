#!/usr/bin/env python3
"""
Référentiels territoriaux : communes, ressorts des juridictions, zones DataForSEO.

  python3 referentiels_territoires.py --inspect   structure brute des sources publiques (aucune écriture)
  python3 referentiels_territoires.py --check     construit les tables et affiche les contrôles (aucune écriture)
  python3 referentiels_territoires.py --load      idem, puis écrit dans BigQuery (dataset referentiel)

Tables produites (dataset referentiel) :
  communes          une ligne par commune : département, région, population, codes postaux, et ses juridictions
                    (cour d'appel, tribunal judiciaire, tribunal de proximité, conseil de prud'hommes,
                    tribunal administratif, cour administrative d'appel)
  zones_dataforseo  zones Google Ads interrogeables pour les volumes locaux (départements, grandes villes)
Vue :
  parts_departement_juridiction  part de la population de chaque département dans chaque ressort,
                                 pour répartir un volume départemental entre juridictions

Sources (publiques, gratuites) :
  - geo.api.gouv.fr : communes et départements (code INSEE, population)
  - data.gouv.fr « Liste des juridictions compétentes pour les communes de France » (ministère de la Justice)
  - annuaire de l'administration (service-public.fr) : tribunaux administratifs et cours administratives d'appel
  - DataForSEO : liste des zones Google Ads pour la France (appel gratuit)
"""
from __future__ import annotations

import argparse
import base64
import csv
import io
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter, defaultdict

from progress import progress

UA = {"User-Agent": "barometre-juridique/1.0 (referentiels)"}
JURIDICTIONS_DATASET = "6392017edf7251532fda4bab"
ANNUAIRE = ("https://api-lannuaire.service-public.fr/api/explore/v2.1/catalog/datasets/"
            "api-lannuaire-administration/records")
DFS_LOCATIONS = "https://api.dataforseo.com/v3/keywords_data/google_ads/locations/fr"
DEFAULT_PROJECT = "test-barometre-juridique"
DATASET = "referentiel"
CITY_MIN_POPULATION = 100_000
MAX_ANOMALIES = 0.03  # au-delà, le fichier des juridictions est jugé corrompu et rien n'est chargé

# Régions telles que Google les nomme dans ses zones (anciennes et nouvelles) -> code INSEE de la région
REGIONS = {
    "ile-de-france": "11", "centre-val de loire": "24", "bourgogne-franche-comte": "27", "burgundy": "27",
    "franche-comte": "27", "normandy": "28", "lower normandy": "28", "upper normandy": "28",
    "hauts-de-france": "32", "nord-pas-de-calais": "32", "picardy": "32", "grand est": "44", "alsace": "44",
    "lorraine": "44", "champagne-ardenne": "44", "pays de la loire": "52", "brittany": "53",
    "nouvelle-aquitaine": "75", "aquitaine": "75", "limousin": "75", "poitou-charentes": "75",
    "occitanie": "76", "midi-pyrenees": "76", "languedoc-roussillon": "76", "auvergne-rhone-alpes": "84",
    "auvergne": "84", "rhone-alpes": "84", "provence-alpes-cote d'azur": "93", "corsica": "94",
}


def get(url: str, timeout: int = 180, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def get_json(url: str, **kw):
    return json.loads(get(url, **kw))


def norm(s: str) -> str:
    """« Saint-Étienne » -> « saint etienne » : clé de rapprochement des noms."""
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"\bst\b", "saint", re.sub(r"\bste\b", "sainte", s))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


REGION_CODES = {norm(k): v for k, v in REGIONS.items()}


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# --------------------------------------------------------------------------- #
# Sources
# --------------------------------------------------------------------------- #
def load_communes() -> tuple[dict[str, dict], dict[str, dict]]:
    progress("Téléchargement des communes (geo.api.gouv.fr)", force=True)
    rows = get_json("https://geo.api.gouv.fr/communes?fields=nom,code,codeDepartement,codeRegion,population,"
                    "codesPostaux&format=json")
    deps = get_json("https://geo.api.gouv.fr/departements?fields=nom,code,codeRegion")
    communes = {c["code"]: {"code_insee": c["code"], "nom": c["nom"], "code_departement": c.get("codeDepartement"),
                            "code_region": c.get("codeRegion"), "population": c.get("population") or 0,
                            "codes_postaux": c.get("codesPostaux") or []} for c in rows}
    departements = {d["code"]: {"code": d["code"], "nom": d["nom"], "code_region": d.get("codeRegion")} for d in deps}
    log(f"Communes : {len(communes)} ; départements : {len(departements)}")
    return communes, departements


def latest_csv(dataset: str) -> dict:
    d = get_json(f"https://www.data.gouv.fr/api/1/datasets/{dataset}/")
    csvs = [r for r in d.get("resources", []) if (r.get("format") or "").lower() == "csv"]
    if not csvs:
        raise RuntimeError("aucun fichier CSV dans le jeu de données des juridictions")
    return max(csvs, key=lambda r: r.get("last_modified") or "")


def decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def load_judiciaire() -> tuple[dict[str, dict], dict]:
    progress("Téléchargement des ressorts judiciaires (data.gouv.fr)", force=True)
    res = latest_csv(JURIDICTIONS_DATASET)
    rows = list(csv.reader(io.StringIO(decode(get(res["url"]))), delimiter=";"))
    header, body = rows[0], [r for r in rows[1:] if len(r) >= 14 and r[0].strip()]
    if len(header) < 14 or "commune" not in norm(header[0]):
        raise RuntimeError(f"structure inattendue du fichier des juridictions : {header}")
    out = {}
    for r in body:
        code = r[0].strip().zfill(5)
        out[code] = {"ca_id": r[3].strip() or None, "ca_nom": r[4].strip() or None,
                     "tj_id": r[6].strip() or None, "tj_nom": r[7].strip() or None,
                     "tprx_id": r[9].strip() or None, "tprx_nom": r[10].strip() or None,
                     "cph_id": r[12].strip() or None, "cph_nom": r[13].strip() or None}
    # Paris, Lyon et Marseille sont décrits par arrondissement (75101…, 69381…, 13201…) : on reporte
    # leurs juridictions sur le code de la commune, quand tous les arrondissements concordent.
    for commune, prefix in (("75056", "751"), ("69123", "6938"), ("13055", "132")):
        arr = [v for k, v in out.items() if k.startswith(prefix) and k != commune]
        if commune not in out and arr:
            out[commune] = {k: (arr[0][k] if all(a[k] == arr[0][k] for a in arr) else None) for k in arr[0]}
    meta = {"fichier": res["title"], "url": res["url"], "modifie_le": res.get("last_modified", "")[:10]}
    log(f"Ressorts judiciaires : {len(out)} communes ({meta['fichier']}, {meta['modifie_le']})")
    return out, meta


# Ressorts des tribunaux administratifs (code de justice administrative, art. R221-3) : département -> siège.
# Les seules exceptions infra-départementales (emprises des aéroports d'Orly et de Roissy) sont négligées.
TA_DEPARTEMENTS = {
    "Amiens": "02 60 80", "Bastia": "2A 2B", "Besançon": "25 39 70 90", "Bordeaux": "24 33 47",
    "Caen": "14 50 61", "Cergy-Pontoise": "92 95", "Châlons-en-Champagne": "08 10 51 52",
    "Clermont-Ferrand": "03 15 43 63", "Dijon": "21 58 71 89", "Grenoble": "26 38 73 74", "Lille": "59 62",
    "Limoges": "19 23 36 87", "Lyon": "01 07 42 69", "Marseille": "04 05 13", "Melun": "77 94",
    "Montpellier": "11 34 66", "Montreuil": "93", "Nancy": "54 55 88", "Nantes": "44 49 53 72 85",
    "Nice": "06", "Nîmes": "30 48 84", "Orléans": "18 28 37 41 45", "Paris": "75", "Pau": "32 40 64 65",
    "Poitiers": "16 17 79 86", "Rennes": "22 29 35 56", "Rouen": "27 76", "Strasbourg": "57 67 68",
    "Toulon": "83", "Toulouse": "09 12 31 46 81 82", "Versailles": "78 91",
    "la Guadeloupe": "971", "la Martinique": "972", "la Guyane": "973", "La Réunion": "974", "Mayotte": "976",
}
# Ressorts des cours administratives d'appel (art. R221-7) : siège de la CAA -> tribunaux administratifs.
CAA_TRIBUNAUX = {
    "Bordeaux": ["Bordeaux", "Limoges", "Pau", "Poitiers", "la Guadeloupe", "la Martinique", "la Guyane",
                 "La Réunion", "Mayotte"],
    "Douai": ["Amiens", "Lille", "Rouen"], "Lyon": ["Clermont-Ferrand", "Dijon", "Grenoble", "Lyon"],
    "Marseille": ["Bastia", "Marseille", "Nice", "Toulon"],
    "Nancy": ["Besançon", "Châlons-en-Champagne", "Nancy", "Strasbourg"],
    "Nantes": ["Caen", "Nantes", "Orléans", "Rennes"], "Paris": ["Melun", "Paris"],
    "Toulouse": ["Montpellier", "Nîmes", "Toulouse"], "Versailles": ["Cergy-Pontoise", "Montreuil", "Versailles"],
}
SIEGES_OUTRE_MER = {"la Guadeloupe": "Basse-Terre", "la Martinique": "Schoelcher", "la Guyane": "Cayenne",
                    "La Réunion": "Saint-Denis", "Mayotte": "Mamoudzou"}
COMPETENCE = ("https://api-lannuaire.service-public.fr/api/explore/v2.1/catalog/datasets/"
              "api-lannuaire-administration-locale-competence-geographique/records")


def court_name(prefix: str, place: str) -> str:
    """(« Tribunal administratif », « Orléans ») -> « Tribunal administratif d'Orléans »."""
    if place[:3].lower() in ("la ", "le "):
        return f"{prefix} de {place}"
    return f"{prefix} {'d' + chr(39) if norm(place)[:1] in 'aeiouy' else 'de '}{place}"


def ressorts_administratifs() -> dict[str, dict]:
    """Code département -> {ta_nom, caa_nom}."""
    caa_of = {ta: caa for caa, tas in CAA_TRIBUNAUX.items() for ta in tas}
    out = {}
    for ta, deps in TA_DEPARTEMENTS.items():
        for d in deps.split():
            out[d] = {"ta_nom": court_name("Tribunal administratif", ta),
                      "caa_nom": court_name("Cour administrative d'appel", caa_of[ta]),
                      "ta_siege": ta, "caa_siege": caa_of[ta]}
    return out


def annuaire_noms(ids: set[str], cache: dict) -> list[str]:
    todo = [i for i in ids if i not in cache]
    if todo:
        where = urllib.parse.quote(" or ".join(f'id="{i}"' for i in todo))
        for rec in get_json(f"{ANNUAIRE}?limit=20&select=id,nom&where={where}").get("results", []):
            cache[rec["id"]] = rec.get("nom") or ""
    return [cache.get(i, "") for i in ids]


def controle_annuaire(communes: dict, ressorts: dict) -> tuple[list[str], int]:
    """Compare la table légale au jeu « compétence géographique » de l'annuaire service-public,
    pour la commune la plus peuplée de chaque département."""
    top = {}
    for c in communes.values():
        d = c["code_departement"]
        if d in ressorts and (d not in top or c["population"] > top[d]["population"]):
            top[d] = c
    cache, ecarts, verifies = {}, [], 0
    for d, c in progress_iter(sorted(top.items()), "Contrôle des ressorts administratifs (annuaire)"):
        try:
            where = urllib.parse.quote(f'code_insee_commune="{c["code_insee"]}" and '
                                       f'(code_type_service_local="ta" or code_type_service_local="caa")')
            recs = get_json(f"{COMPETENCE}?limit=10&where={where}").get("results", [])
        except Exception as exc:
            ecarts.append(f"{d} {c['nom']} : annuaire injoignable ({exc})")
            continue
        for rec in recs:
            ids = rec.get("id_service_local")
            ids = set(json.loads(ids) if isinstance(ids, str) else (ids or []))
            noms = annuaire_noms(ids, cache)
            kind = rec.get("code_type_service_local")
            attendu = ressorts[d]["ta_siege" if kind == "ta" else "caa_siege"]
            variantes = {norm(attendu).removeprefix("la "), norm(SIEGES_OUTRE_MER.get(attendu, attendu))}
            if not any(v in norm(n) for v in variantes for n in noms):
                ecarts.append(f"{d} {c['nom']} ({kind}) : table légale « {attendu} », annuaire {noms}")
            else:
                verifies += 1
    return ecarts, verifies


def progress_iter(items, phase):
    items = list(items)
    for i, it in enumerate(items):
        progress(phase, i, len(items))
        yield it
    progress(phase, len(items), len(items))


def load_administratif(communes: dict) -> tuple[dict[str, dict], dict]:
    ressorts = ressorts_administratifs()
    out = {code: {k: ressorts[c["code_departement"]][k] for k in ("ta_nom", "caa_nom")}
           for code, c in communes.items() if c["code_departement"] in ressorts}
    ecarts, verifies = controle_annuaire(communes, ressorts)
    log(f"Juridictions administratives : {len({r['ta_nom'] for r in ressorts.values()})} TA, "
        f"{len(CAA_TRIBUNAUX)} CAA (CJA R221-3 et R221-7)")
    return out, {"ecarts": ecarts, "verifies": verifies, "departements": sorted(ressorts)}


def load_dfs_locations() -> list[dict]:
    login, pwd = os.getenv("DATAFORSEO_LOGIN"), os.getenv("DATAFORSEO_PASSWORD")
    if not (login and pwd):
        raise RuntimeError("DATAFORSEO_LOGIN et DATAFORSEO_PASSWORD sont nécessaires pour la liste des zones")
    progress("Liste des zones Google Ads (DataForSEO, gratuit)", force=True)
    token = base64.b64encode(f"{login}:{pwd}".encode()).decode()
    api = os.getenv("DATAFORSEO_API", "https://api.dataforseo.com/v3").rstrip("/")
    d = get_json(api + DFS_LOCATIONS.removeprefix("https://api.dataforseo.com/v3"),
                 headers={"Authorization": f"Basic {token}"})
    task = (d.get("tasks") or [{}])[0]
    if task.get("status_code") != 20000:
        raise RuntimeError(f"DataForSEO : {task.get('status_code')} {task.get('status_message')}")
    return task.get("result") or []


# --------------------------------------------------------------------------- #
# Construction
# --------------------------------------------------------------------------- #
def build_communes(communes, judiciaire, administratif) -> list[dict]:
    rows = []
    for code, c in sorted(communes.items()):
        j, a = judiciaire.get(code, {}), administratif.get(code, {})
        rows.append({**c, **{k: j.get(k) for k in ("ca_id", "ca_nom", "tj_id", "tj_nom", "tprx_id", "tprx_nom",
                                                    "cph_id", "cph_nom")},
                     "ta_nom": a.get("ta_nom"), "caa_nom": a.get("caa_nom")})
    return rows


def build_zones(locations, communes, departements, min_population: int) -> tuple[list[dict], list[str]]:
    by_dep_name = {norm(d["nom"]): d for d in departements.values()}
    pop_dep = Counter()
    for c in communes.values():
        pop_dep[c["code_departement"]] += c["population"]
    big = defaultdict(list)  # (nom normalisé, région) -> communes peuplées
    for c in communes.values():
        if c["population"] >= min_population and c["code_insee"] != "75056":  # Paris = département 75
            big[(norm(c["nom"]), c["code_region"])].append(c)
    zones, warnings, matched = [], [], set()
    candidats: dict[str, list[dict]] = defaultdict(list)
    for loc in locations:
        parts = [p.strip() for p in loc["location_name"].split(",")]
        name, region = parts[0], norm(parts[-2]) if len(parts) >= 3 else ""
        if loc["location_type"] == "Department":
            if norm(name) == "arrondissement of lyon":
                zones.append({"location_code": loc["location_code"], "location_name": loc["location_name"],
                              "zone_type": "metropole", "nom": "Métropole de Lyon", "code_departement": "69",
                              "code_region": "84", "code_insee": None, "population": None, "actif": False})
                continue
            d = by_dep_name.get(norm(name))
            if not d:
                warnings.append(f"zone département non rattachée : {loc['location_name']}")
                continue
            zones.append({"location_code": loc["location_code"], "location_name": loc["location_name"],
                          "zone_type": "departement", "nom": d["nom"], "code_departement": d["code"],
                          "code_region": d["code_region"], "code_insee": None,
                          "population": pop_dep[d["code"]], "actif": True})
        elif loc["location_type"] in ("City", "Municipality"):
            for c in big.get((norm(name), REGION_CODES.get(region)), []):
                candidats[c["code_insee"]].append(loc)
    # Plusieurs zones Google pour une même commune (communes nouvelles, ex. Annecy en 2017) : la plus
    # récente (code le plus élevé) couvre le périmètre actuel ; les autres sont gardées, inactives.
    communes_par_code = {c["code_insee"]: c for cs in big.values() for c in cs}
    for code, locs in candidats.items():
        c = communes_par_code[code]
        matched.add(code)
        locs = sorted({l["location_code"]: l for l in locs}.values(), key=lambda l: l["location_code"], reverse=True)
        if len(locs) > 1:
            warnings.append(f"{c['nom']} : {len(locs)} zones Google ({', '.join(str(l['location_code']) for l in locs)}), "
                            f"la plus récente ({locs[0]['location_code']}) est retenue")
        for i, loc in enumerate(locs):
            zones.append({"location_code": loc["location_code"], "location_name": loc["location_name"],
                          "zone_type": "ville", "nom": c["nom"], "code_departement": c["code_departement"],
                          "code_region": c["code_region"], "code_insee": c["code_insee"],
                          "population": c["population"], "actif": i == 0})
    for (n, r), cs in big.items():
        for c in cs:
            if c["code_insee"] not in matched and c["code_departement"] < "97":
                warnings.append(f"ville de plus de {min_population:,} hab. sans zone Google Ads : {c['nom']}")
    return zones, warnings


# --------------------------------------------------------------------------- #
# Contrôles
# --------------------------------------------------------------------------- #
def check(rows: list[dict], zones: list[dict], judiciaire_meta, admin_meta, zone_warnings) -> tuple[bool, list[str]]:
    report, ok = [], True
    metro = [r for r in rows if r["code_departement"] and r["code_departement"] < "97"]
    for field, label in (("tj_nom", "tribunal judiciaire"), ("ca_nom", "cour d'appel"), ("cph_nom", "prud'hommes"),
                         ("ta_nom", "tribunal administratif"), ("caa_nom", "cour administrative d'appel")):
        missing = sum(1 for r in metro if not r[field])
        report.append(f"Communes de métropole sans {label} : {missing} sur {len(metro)}")
    # Cohérence : les communes d'un même ressort sont presque toutes dans le même département
    # (le fichier a déjà été publié avec des lignes mélangées).
    for field, label in (("tj_nom", "tribunal judiciaire"), ("cph_nom", "prud'hommes")):
        deps = defaultdict(Counter)
        for r in metro:
            if r[field]:
                deps[r[field]][r["code_departement"]] += 1
        odd = sum(sum(c.values()) - c.most_common(1)[0][1] for c in deps.values())
        rate = odd / max(1, sum(1 for r in metro if r[field]))
        report.append(f"Communes hors du département principal de leur {label} : {odd} ({rate:.1%})")
        if rate > MAX_ANOMALIES:
            ok = False
            report.append(f"  ✗ au-delà de {MAX_ANOMALIES:.0%} : fichier des juridictions jugé incohérent")
    for field, label in (("ta_nom", "tribunal administratif"), ("caa_nom", "cour administrative d'appel")):
        if sum(1 for r in metro if not r[field]) > 0.05 * len(metro):
            report.append(f"  ⚠ {label} : couverture incomplète, la colonne sera chargée telle quelle")
    tj_ca = defaultdict(set)
    for r in metro:
        if r["tj_nom"]:
            tj_ca[r["tj_nom"]].add(r["ca_nom"])
    split = [tj for tj, cas in tj_ca.items() if len(cas) > 1]
    report.append(f"Tribunaux judiciaires : {len(tj_ca)} ; rattachés à plusieurs cours d'appel : {len(split)}"
                  + (f" ({', '.join(split[:5])})" if split else ""))
    for name, code in (("Paris", "75056"), ("Lyon", "69123"), ("Marseille", "13055"), ("Nanterre", "92050"),
                       ("Brenod", "01060"), ("Apt", "84003")):
        r = next((x for x in rows if x["code_insee"] == code), None)
        if r:
            report.append(f"  {name} : {r['tj_nom']} · {r['ca_nom']} · {r['cph_nom']} · {r['ta_nom']} · {r['caa_nom']}")
    deps = [z for z in zones if z["zone_type"] == "departement"]
    villes = [z for z in zones if z["zone_type"] == "ville" and z["actif"]]
    report.append(f"Zones Google Ads : {len(deps)} départements, {len(villes)} villes "
                  f"(≥ {CITY_MIN_POPULATION:,} hab.), métropole de Lyon en option")
    report.append("  Villes : " + ", ".join(sorted(z["nom"] for z in villes)))
    if len(deps) < 90:
        ok = False
        report.append("  ✗ moins de 90 départements rattachés")
    report += [f"  ⚠ {w}" for w in zone_warnings[:30]]
    report.append(f"Source judiciaire : {judiciaire_meta['fichier']} (modifié le {judiciaire_meta['modifie_le']})")
    report.append(f"Ressorts administratifs : {admin_meta['verifies']} rattachements confirmés par l'annuaire "
                  f"service-public, {len(admin_meta['ecarts'])} écart(s)")
    if admin_meta["ecarts"]:
        report.append("  (la table légale prévaut : l'annuaire rattache certains départements selon la région "
                      "administrative, ex. Indre, Gers, Hautes-Pyrénées, Vaucluse)")
    report += [f"  ⚠ {e}" for e in admin_meta["ecarts"][:20]]
    if len(admin_meta["ecarts"]) > 15:
        ok = False
        report.append("  ✗ trop d'écarts avec l'annuaire : table des ressorts administratifs à revoir")
    return ok, report


# --------------------------------------------------------------------------- #
# BigQuery
# --------------------------------------------------------------------------- #
COMMUNES_SCHEMA = [
    ("code_insee", "STRING", "Code INSEE de la commune"), ("nom", "STRING", "Nom"),
    ("code_departement", "STRING", "Département"), ("code_region", "STRING", "Région (code INSEE)"),
    ("population", "INT64", "Population municipale (INSEE, via geo.api.gouv.fr)"),
    ("codes_postaux", "ARRAY<STRING>", "Codes postaux"),
    ("ca_id", "STRING", "Cour d'appel : identifiant SRJ (ministère de la Justice)"),
    ("ca_nom", "STRING", "Cour d'appel compétente"),
    ("tj_id", "STRING", "Tribunal judiciaire : identifiant SRJ"), ("tj_nom", "STRING", "Tribunal judiciaire compétent"),
    ("tprx_id", "STRING", "Tribunal de proximité : identifiant SRJ"),
    ("tprx_nom", "STRING", "Tribunal de proximité compétent (vide pour les communes exclusives au TJ)"),
    ("cph_id", "STRING", "Conseil de prud'hommes : identifiant SRJ"),
    ("cph_nom", "STRING", "Conseil de prud'hommes compétent"),
    ("ta_nom", "STRING", "Tribunal administratif compétent (annuaire service-public)"),
    ("caa_nom", "STRING", "Cour administrative d'appel compétente (annuaire service-public)"),
]
ZONES_SCHEMA = [
    ("location_code", "INT64", "Code de zone DataForSEO / Google Ads"),
    ("location_name", "STRING", "Nom de la zone chez Google"),
    ("zone_type", "STRING", "departement, ville ou metropole"),
    ("nom", "STRING", "Nom français"), ("code_departement", "STRING", "Département"),
    ("code_region", "STRING", "Région"), ("code_insee", "STRING", "Commune (zones de type ville)"),
    ("population", "INT64", "Population couverte"),
    ("actif", "BOOL", "Interrogée par défaut par l'étape A6 (volumes par zone)"),
]
PARTS_VIEW = """CREATE OR REPLACE VIEW `{p}.{ds}.parts_departement_juridiction`
OPTIONS(description="Part de la population de chaque département dans chaque ressort de juridiction : sert à répartir un volume de recherche départemental entre juridictions.")
AS
WITH c AS (SELECT * FROM `{p}.{ds}.communes` WHERE population > 0),
l AS (
  SELECT code_departement, 'departement' AS type_juridiction, code_departement AS juridiction, population FROM c
  UNION ALL SELECT code_departement, 'tj', tj_nom, population FROM c WHERE tj_nom IS NOT NULL
  UNION ALL SELECT code_departement, 'cph', cph_nom, population FROM c WHERE cph_nom IS NOT NULL
  UNION ALL SELECT code_departement, 'ca', ca_nom, population FROM c WHERE ca_nom IS NOT NULL
  UNION ALL SELECT code_departement, 'ta', ta_nom, population FROM c WHERE ta_nom IS NOT NULL
  UNION ALL SELECT code_departement, 'caa', caa_nom, population FROM c WHERE caa_nom IS NOT NULL)
SELECT code_departement, type_juridiction, juridiction, SUM(population) AS population,
       SAFE_DIVIDE(SUM(population), SUM(SUM(population)) OVER (PARTITION BY code_departement, type_juridiction)) AS part
FROM l GROUP BY code_departement, type_juridiction, juridiction"""


def bq_schema(cols):
    from google.cloud import bigquery
    out = []
    for name, typ, desc in cols:
        mode = "REPEATED" if typ.startswith("ARRAY<") else "NULLABLE"
        typ = typ[6:-1] if mode == "REPEATED" else typ
        out.append(bigquery.SchemaField(name, {"INT64": "INTEGER", "BOOL": "BOOLEAN"}.get(typ, typ),
                                        mode=mode, description=desc))
    return out


def write_bq(project: str, communes: list[dict], zones: list[dict], meta: dict) -> None:
    from google.cloud import bigquery
    client = bigquery.Client(project=project)
    for table, rows, cols, desc in (
            ("communes", communes, COMMUNES_SCHEMA,
             f"Communes et juridictions compétentes. Judiciaire : {meta['fichier']} ({meta['modifie_le']}) ; "
             "administratif : annuaire service-public.fr ; population : geo.api.gouv.fr"),
            ("zones_dataforseo", zones, ZONES_SCHEMA, "Zones Google Ads (DataForSEO) pour les volumes locaux")):
        progress(f"Écriture de {DATASET}.{table} dans BigQuery", force=True)
        job = client.load_table_from_json(rows, f"{project}.{DATASET}.{table}", job_config=bigquery.LoadJobConfig(
            schema=bq_schema(cols), write_disposition="WRITE_TRUNCATE"))
        job.result()
        t = client.get_table(f"{project}.{DATASET}.{table}")
        t.description = desc
        client.update_table(t, ["description"])
        log(f"  {table:<20} {len(rows):>8} lignes")
    client.query(PARTS_VIEW.format(p=project, ds=DATASET)).result()
    log(f"  vue parts_departement_juridiction à jour")


# --------------------------------------------------------------------------- #
def inspect() -> None:
    """Aperçu brut des sources : en-tête du fichier des juridictions et table des ressorts administratifs."""
    meta = latest_csv(JURIDICTIONS_DATASET)
    log(f"Fichier des juridictions : {meta.get('title')} ({meta.get('last_modified')})")
    log("\n".join(decode(get(meta["url"])).splitlines()[:5]))
    log("\nRessorts administratifs (CJA R221-3 / R221-7) :")
    for d, r in sorted(ressorts_administratifs().items()):
        log(f"  {d:<4} {r['ta_nom']:<45} {r['caa_nom']}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--inspect", action="store_true", help="structure brute des sources")
    mode.add_argument("--check", action="store_true", help="construire et contrôler, sans écrire")
    mode.add_argument("--load", action="store_true", help="construire, contrôler, puis écrire dans BigQuery")
    p.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT", DEFAULT_PROJECT))
    p.add_argument("--min-population", type=int, default=CITY_MIN_POPULATION,
                   help="population minimale des villes interrogées une à une")
    a = p.parse_args()
    if a.inspect:
        return inspect()
    communes, departements = load_communes()
    judiciaire, jmeta = load_judiciaire()
    administratif, ameta = load_administratif(communes)
    zones, zwarn = build_zones(load_dfs_locations(), communes, departements, a.min_population)
    rows = build_communes(communes, judiciaire, administratif)
    ok, report = check(rows, zones, jmeta, ameta, zwarn)
    log("\nContrôles :")
    for line in report:
        log(line)
    if not ok:
        sys.exit("\n⛔ Contrôles en échec : rien n'a été écrit dans BigQuery.")
    if a.load:
        log(f"\nÉcriture dans {a.project}.{DATASET} :")
        write_bq(a.project, rows, zones, jmeta)
        log("\n✔ Référentiels territoriaux chargés")
    else:
        log("\n✔ Contrôles réussis (mode vérification : rien n'a été écrit)")


if __name__ == "__main__":
    main()
