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
    meta = {"fichier": res["title"], "url": res["url"], "modifie_le": res.get("last_modified", "")[:10]}
    log(f"Ressorts judiciaires : {len(out)} communes ({meta['fichier']}, {meta['modifie_le']})")
    return out, meta


def annuaire(service: str) -> list[dict]:
    """Fiches de l'annuaire service-public d'un type donné, avec les communes de leur zone de compétence."""
    out, offset = [], 0
    where = urllib.parse.quote(f'pivot like "{service}"')
    while True:
        res = get_json(f"{ANNUAIRE}?limit=100&offset={offset}&where={where}")
        for rec in res.get("results", []):
            pivots = rec.get("pivot")
            pivots = json.loads(pivots) if isinstance(pivots, str) else (pivots or [])
            communes = sorted({c for p in pivots if p.get("type_service_local") == service
                               for c in (p.get("code_insee_commune") or [])})
            if communes:
                out.append({"nom": rec.get("nom"), "communes": communes, "id": rec.get("id"),
                            "hierarchie": rec.get("hierarchie")})
        offset += 100
        if offset >= (res.get("total_count") or 0):
            return out


def court_name(nom: str, prefix: str) -> str:
    """« Tribunal administratif - Lille » -> « Tribunal administratif de Lille »."""
    place = re.sub(rf"^{prefix}\s*[-:–]?\s*(de |d'|du )?", "", nom or "", flags=re.I).strip()
    article = "d'" if norm(place)[:1] in "aeiouy" else "de "
    return f"{prefix} {article}{place}".replace("de Le ", "du ")


def load_administratif() -> tuple[dict[str, dict], dict]:
    progress("Téléchargement des juridictions administratives (annuaire service-public)", force=True)
    ta, caa = annuaire("ta"), annuaire("caa")
    out: dict[str, dict] = defaultdict(dict)
    for rec in ta:
        for c in rec["communes"]:
            out[c]["ta_nom"] = court_name(rec["nom"], "Tribunal administratif")
    for rec in caa:
        for c in rec["communes"]:
            out[c]["caa_nom"] = court_name(rec["nom"], "Cour administrative d'appel")
    meta = {"ta": len(ta), "caa": len(caa),
            "ta_communes": {court_name(r["nom"], "Tribunal administratif"): len(r["communes"]) for r in ta},
            "caa_communes": {court_name(r["nom"], "Cour administrative d'appel"): len(r["communes"]) for r in caa},
            "caa_hierarchie": [str(r.get("hierarchie"))[:300] for r in caa[:2]],
            "ta_hierarchie": [str(r.get("hierarchie"))[:300] for r in ta[:2]]}
    log(f"Juridictions administratives : {len(ta)} TA, {len(caa)} CAA")
    return dict(out), meta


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
            key = (norm(name), REGION_CODES.get(region))
            for c in big.get(key, []):
                if c["code_insee"] in matched:
                    continue
                matched.add(c["code_insee"])
                zones.append({"location_code": loc["location_code"], "location_name": loc["location_name"],
                              "zone_type": "ville", "nom": c["nom"], "code_departement": c["code_departement"],
                              "code_region": c["code_region"], "code_insee": c["code_insee"],
                              "population": c["population"], "actif": True})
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
    villes = [z for z in zones if z["zone_type"] == "ville"]
    report.append(f"Zones Google Ads : {len(deps)} départements, {len(villes)} villes "
                  f"(≥ {CITY_MIN_POPULATION:,} hab.), métropole de Lyon en option")
    report.append("  Villes : " + ", ".join(sorted(z["nom"] for z in villes)))
    if len(deps) < 90:
        ok = False
        report.append("  ✗ moins de 90 départements rattachés")
    report += [f"  ⚠ {w}" for w in zone_warnings[:30]]
    report.append(f"Source judiciaire : {judiciaire_meta['fichier']} (modifié le {judiciaire_meta['modifie_le']})")
    report.append(f"Annuaire : {admin_meta['ta']} TA, {admin_meta['caa']} CAA ; communes par CAA : "
                  + ", ".join(f"{k} {v}" for k, v in admin_meta["caa_communes"].items()))
    report.append("  Communes par TA : " + ", ".join(f"{k.removeprefix('Tribunal administratif ')} {v}"
                                                      for k, v in sorted(admin_meta["ta_communes"].items())))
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
    res = latest_csv(JURIDICTIONS_DATASET)
    rows = list(csv.reader(io.StringIO(decode(get(res["url"]))), delimiter=";"))
    log(f"Fichier judiciaire : {res['title']} · {len(rows)} lignes")
    for r in rows[1:]:
        if r[0].startswith(("6938", "1320", "1321", "7510", "7511", "7512")) or norm(r[1]).startswith(("lyon", "marseille")):
            log(f"  {r[:2]} {r[4]} · {r[7]} · {r[13]}")
    log("\nCatalogue de l'annuaire service-public :")
    cat = get_json("https://api-lannuaire.service-public.fr/api/explore/v2.1/catalog/datasets?limit=50")
    for d in cat.get("results", []):
        log(f"  {d.get('dataset_id')} · {(d.get('metas') or {}).get('default', {}).get('title')}")
    log("\nFiche complète du tribunal administratif de Lille :")
    where = urllib.parse.quote('nom like "Lille" and pivot like "ta"')
    rec = (get_json(f"{ANNUAIRE}?limit=1&where={where}").get("results") or [{}])[0]
    for k, v in sorted(rec.items()):
        if v not in (None, "", "[]"):
            log(f"  {k} : {str(v)[:900]}")
    for url in ("https://fr.wikipedia.org/w/index.php?title=Tribunal_administratif_(France)&action=raw",
                "https://www.conseil-etat.fr/tribunaux-administratifs-et-cours-administratives-d-appel"):
        try:
            text = get(url).decode("utf-8", errors="replace")
            log(f"\n{url} : {len(text)} caractères")
            for line in text.splitlines():
                if re.search(r"ressort|départements?\s*:", line, re.I) and len(line) < 600:
                    log(f"  {line.strip()[:500]}")
        except Exception as exc:
            log(f"\n{url} : ✗ {exc}")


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
    administratif, ameta = load_administratif()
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
