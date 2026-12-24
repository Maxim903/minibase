#!/usr/bin/env python3
"""
rapport_theme.py — Rapport de veille Vantedge sur un thème, en Word et en PDF.

  python3 rapport_theme.py --theme licenciement
  python3 rapport_theme.py --theme "Accident du travail" --etude travail-lyon
  python3 rapport_theme.py --modele                         # modèle vierge à remplir
  python3 rapport_theme.py --theme licenciement --lignes lignes.json --local   # sans Google Cloud (tests)

Étapes : lecture de BigQuery (données déjà collectées, aucun appel payant), calculs (calculer()),
mise en page (rapports/generer.js, Node), conversion en PDF (LibreOffice), dépôt dans
gs://<bucket>/rapports/<theme>/<id>/ où l'onglet « Rapports » de la console les propose au téléchargement.

Le droit n'est jamais inventé : la partie juridique vient de rapports/contenus/<theme>.js, rédigée et sourcée.
Sans ce fichier, le rapport est un brouillon dont la partie juridique reste à remplir.
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import OrderedDict, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from keyword_360 import STOPWORDS, normalize, slug_of
from progress import progress

ROOT = Path(__file__).resolve().parent
DOSSIER = ROOT / "rapports"
PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "test-barometre-juridique")
BUCKET = os.getenv("GCS_BUCKET", "minibase")
UE = os.getenv("VANTEDGE_LOCATION") or "EU"
THEMES = json.loads((DOSSIER / "themes.json").read_text(encoding="utf-8"))
SECTEURS = json.loads((DOSSIER / "secteurs.json").read_text(encoding="utf-8"))
FRANCE = 2250
MIN_FORMULATIONS = 10
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]


class Arret(RuntimeError):
    """Message destiné à l'utilisateur de la console."""


# --------------------------------------------------------------------------- #
# Thème
# --------------------------------------------------------------------------- #
def slug(texte: str) -> str:
    n = normalize(texte)
    return slug_of(texte) if n and not n.isascii() else re.sub(r"[^a-z0-9]+", "-", n).strip("-")[:60].strip("-")


def definir_secteur(nom: str | None) -> dict:
    """Profil du secteur ; un secteur inconnu emploie le profil commun, sous son propre nom."""
    nom = (nom or "Droit").strip()
    connu = SECTEURS.get(slug(nom), {}) if slug(nom) and not slug(nom).startswith("_") else {}
    nom = connu.get("nom") or nom[:1].upper() + nom[1:]
    return {**SECTEURS["_autre"], "marche": f"« {nom} »", "demande": f"d’information dans le secteur « {nom} »", **connu, "nom": nom, "cle": slug(nom)}


def definir_theme(theme: str, mots: str | None = None, secteur: str | None = None) -> dict:
    """Thème connu de themes.json (« licenciement », « Le licenciement »…) ou thème libre."""
    cle = re.sub(r"^(l|la|le|les)-", "", slug(theme))
    if not cle:
        raise Arret("thème vide")
    profil = definir_secteur(secteur)
    droit = profil["cle"] == "droit"
    connu = THEMES.get(cle, {}) if droit and not cle.startswith("_") else {}
    nom = theme.strip()
    liste = [normalize(m) for m in (mots or "").split(";") if normalize(m)]
    liste = liste or connu.get("mots") or [normalize(theme)]
    if any(m.isascii() and len(m) < 3 for m in liste):
        raise Arret("chaque mot à rechercher doit avoir au moins 3 lettres")
    return {"cle": cle, "nom": connu.get("nom") or nom[:1].upper() + nom[1:],
            "sujet": connu.get("sujet") or f"« {nom} »", "branche": connu.get("branche"),
            "branche_mots": connu.get("branche_mots") or [],
            "mots": liste, "secteur": profil,
            "sous_themes": connu.get("sous_themes") or (THEMES["_defaut"] if droit else profil)["sous_themes"]}


def motif(mots: list[str]) -> str:
    """Expression régulière sûre (texte littéral), en début de mot. Les textes sont normalisés : seuls des espaces
    séparent les mots. Le chinois, le japonais et le thaï n'en mettent pas : le mot y est cherché partout."""
    libre = [m for m in mots if SANS_ESPACES.match(m)]
    debut = [m for m in mots if m not in libre]
    formes = ([r"(^| )(" + "|".join(map(_litteral, debut)) + ")"] if debut else []) + [_litteral(m) for m in libre]
    return "|".join(formes)


SANS_ESPACES = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff]")


def _litteral(m: str) -> str:
    return re.escape(m).replace(r"\ ", " ")


# --------------------------------------------------------------------------- #
# Lecture de BigQuery
# --------------------------------------------------------------------------- #
FAMILLE_A = f"`{PROJECT}.univers_mots_cles"
VISIBILITE = f"`{PROJECT}.vantedge_etudes"

SQL_COLLECTE = f"""SELECT run_id, DATE(ANY_VALUE(k.collected_at)) AS jour, COUNT(DISTINCT keyword_norm) AS n, ANY_VALUE(r.language_code) AS langue
FROM {FAMILLE_A}.keywords` k JOIN {FAMILLE_A}.runs` r USING (run_id)
WHERE r.location_code = @pays AND LOWER(IFNULL(r.secteur, 'Droit')) = LOWER(@secteur)
  AND in_scope AND REGEXP_CONTAINS(keyword_norm, @motif)
GROUP BY run_id ORDER BY n DESC, run_id DESC LIMIT 1"""
SQL_MOTS = f"""WITH k AS (SELECT keyword_norm, ANY_VALUE(keyword) AS keyword, MAX(cpc) AS cpc
  FROM {FAMILLE_A}.keywords` WHERE run_id = @run AND in_scope AND REGEXP_CONTAINS(keyword_norm, @motif) GROUP BY 1),
h AS (SELECT keyword_norm, FORMAT_DATE('%Y-%m', month) AS mois, MAX(search_volume) AS v
  FROM {FAMILLE_A}.historical_volumes` WHERE run_id = @run AND search_volume IS NOT NULL GROUP BY 1, 2)
SELECT k.keyword_norm, k.keyword, k.cpc, STRING_AGG(CONCAT(h.mois, ':', h.v), ' ' ORDER BY h.mois) AS serie
FROM k JOIN h USING (keyword_norm) GROUP BY 1, 2, 3 ORDER BY 1"""
SQL_LIEUX_JUSTICE = f"""SELECT DISTINCT territoire FROM {FAMILLE_A}.volumes_territoires`
WHERE run_id = @run AND type_territoire IN ('ville', 'tj', 'cph')"""
SQL_TERRITOIRES = f"""SELECT type_territoire, territoire, keyword_norm, ANY_VALUE(keyword) AS keyword,
  MAX(volume_estime) AS volume, MAX(population) AS population
FROM {FAMILLE_A}.volumes_territoires`
WHERE run_id = @run AND type_territoire IN ('departement', 'ville') AND REGEXP_CONTAINS(keyword_norm, @motif)
GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"""
SQL_REQUETES = f"""SELECT e.etude_id, e.creee_le, e.location_code, IFNULL(e.secteur, 'Droit') AS secteur, q.requete_id, q.texte
FROM {VISIBILITE}.etudes` e JOIN {VISIBILITE}.requetes` q USING (etude_id) ORDER BY e.creee_le DESC, q.ordre"""
SQL_RELEVES = f"""SELECT v.requete_id, v.type_releve, v.appareil, DATE(v.releve_le) AS jour, v.passage_id, v.ia_presente, a.texte
FROM {VISIBILITE}.releves` v LEFT JOIN {VISIBILITE}.reponses_ia` a USING (releve_id)
WHERE v.etude_id = @etude AND v.valable AND v.requete_id IN UNNEST(@requetes) ORDER BY 1, 2, 3, 4"""
SQL_SITES = f"""WITH v AS (SELECT releve_id, requete_id FROM {VISIBILITE}.releves`
  WHERE etude_id = @etude AND valable AND requete_id IN UNNEST(@requetes)),
g AS (SELECT r.site, COUNT(DISTINCT v.requete_id) AS google FROM {VISIBILITE}.resultats` r JOIN v USING (releve_id)
  WHERE r.type = 'organic' AND r.rank_group <= 10 AND r.site IS NOT NULL GROUP BY 1),
c AS (SELECT s.site, COUNT(DISTINCT v.requete_id) AS ia FROM {VISIBILITE}.sources_ia` s JOIN v USING (releve_id) GROUP BY 1)
SELECT site, f.famille, IFNULL(g.google, 0) AS google, IFNULL(c.ia, 0) AS ia
FROM g FULL OUTER JOIN c USING (site) LEFT JOIN {VISIBILITE}.sites` f USING (site)
ORDER BY ia DESC, google DESC, site"""


SQL_CLIENT_RUN = f"""SELECT run_key, DATE(collected_at) AS jour, termes, pages, candidates, verifiees, questions
FROM {FAMILLE_A}.mots_client_runs` WHERE theme = @theme AND location_code = @pays AND LOWER(secteur) = LOWER(@secteur)
ORDER BY collected_at DESC LIMIT 1"""
SQL_CLIENT = f"""SELECT expression, registre, volume, terme_pro, pages_theme, pages_vues, page_url, page_rang, contient_theme
FROM {FAMILLE_A}.mots_client` WHERE run_key = @cle ORDER BY IFNULL(volume, 0) DESC, expression"""
SQL_LIEUX = f"""SELECT location_code, nom, categorie, pays_iso, pays_code, pays_nom
FROM `{PROJECT}.referentiel.lieux_dataforseo` WHERE location_code IN UNNEST(@codes)"""
LIEUX_CONNUS = {2250: {"nom": "France", "categorie": "pays", "pays_iso": "FR", "pays_code": 2250, "pays_nom": "France"},
                1006410: {"nom": "Lyon", "categorie": "ville", "pays_iso": "FR", "pays_code": 2250, "pays_nom": "France"}}


def lire(theme: dict, etude: str | None = None, pays: int = FRANCE) -> dict:
    """Toutes les lignes utiles. Les datasets US et UE ne se joignent pas : deux clients."""
    from google.api_core.exceptions import NotFound
    from google.cloud import bigquery

    def requete(sql: str, lieu: str, **params) -> list[dict]:
        genre = lambda v: "INT64" if isinstance(v, int) else "STRING"  # noqa: E731
        types = [bigquery.ArrayQueryParameter(k, genre(v[0]) if v else "STRING", v) if isinstance(v, list)
                 else bigquery.ScalarQueryParameter(k, genre(v), v) for k, v in params.items()]
        job = bigquery.Client(project=PROJECT, location=lieu).query(
            sql, job_config=bigquery.QueryJobConfig(query_parameters=types, labels={"source": "rapport"}))
        return [{k: v.isoformat() if hasattr(v, "isoformat") else v for k, v in dict(r).items()} for r in job.result()]

    m = motif(theme["mots"])
    progress("Lecture des recherches", 0, 3)
    etudes = [r for r in requete(SQL_REQUETES, UE) if re.search(m, normalize(r["texte"]))
              and r["secteur"].strip().lower() == theme["secteur"]["nom"].lower() and (not etude or r["etude_id"] == etude)]
    lieux = dict(LIEUX_CONNUS)
    codes = sorted({pays, *(r["location_code"] for r in etudes)} - set(lieux))
    if codes:
        try:
            lieux.update({r["location_code"]: r for r in requete(SQL_LIEUX, "US", codes=codes)})
        except NotFound:
            raise Arret("la liste des pays n'est pas encore chargée : lancez d'abord « Pays et villes DataForSEO »") from None
    if pays not in lieux or lieux[pays]["categorie"] != "pays":
        raise Arret(f"le code {pays} n'est pas celui d'un pays")
    collectes = requete(SQL_COLLECTE, "US", motif=m, pays=pays, secteur=theme["secteur"]["nom"])
    if not collectes:
        raise Arret(f"secteur {theme['secteur']['nom']}, pays {lieux[pays]['pays_nom']} : aucune recherche collectée ne contient {' ou '.join(theme['mots'])}. "
                    "Collectez d'abord ce thème (Famille A), ou essayez d'autres mots")
    run = collectes[0]["run_id"]
    lignes = {"collecte": collectes[0], "pays": lieux[pays], "lieux": {str(k): v for k, v in lieux.items()}, "mots": requete(SQL_MOTS, "US", run=run, motif=m),
              "territoires": requete(SQL_TERRITOIRES, "US", run=run, motif=m)}
    if theme["branche_mots"] and (pro := theme["secteur"].get("professionnels")):
        lignes["conseil"] = [r for r in requete(SQL_MOTS, "US", run=run, motif=f"(^| )({pro})")
                             if re.search(motif(theme["branche_mots"]), r["keyword_norm"]) and not re.search(m, r["keyword_norm"])]
        lignes["villes"] = [r["territoire"] for r in requete(SQL_LIEUX_JUSTICE, "US", run=run)]
    try:  # facultatif : la table naît avec la première collecte des mots des internautes
        if clients := requete(SQL_CLIENT_RUN, "US", theme=theme["cle"], pays=pays, secteur=theme["secteur"]["nom"]):
            lignes["client"] = {**clients[0], "expressions": requete(SQL_CLIENT, "US", cle=clients[0]["run_key"])}
    except NotFound:
        pass
    progress("Lecture de la visibilité", 1, 3)
    # L'étude de visibilité est facultative : la plus récente qui contient des recherches du thème.
    concernees = [r for r in etudes if lieux.get(r["location_code"], {}).get("pays_code") == pays]
    if etude and not concernees:
        raise Arret(f"l'étude « {etude} » n'existe pas ou ne contient aucune recherche sur ce thème, dans ce secteur et ce pays")
    if concernees:
        ident = concernees[0]["etude_id"]
        choisies = [r for r in concernees if r["etude_id"] == ident]
        ids = [r["requete_id"] for r in choisies]
        lignes.update(requetes=choisies, releves=requete(SQL_RELEVES, UE, etude=ident, requetes=ids),
                      sites=requete(SQL_SITES, UE, etude=ident, requetes=ids))
    progress("Lecture terminée", 3, 3)
    return lignes


# --------------------------------------------------------------------------- #
# Calculs
# --------------------------------------------------------------------------- #
# Mots outils des langues les plus fréquentes : jamais un sous-thème.
MOTS_COURANTS = set("""de la el los las en y para con por que del al un una como se su es le il lo gli di da per che non con del della dei
der die das und mit fur von bei ein eine ist im auf zu wie was den dem het een van voor met op te hoe wat is zijn
o os as do da dos das em no na com como para por the and for with what how you your can are does near from about""".split())
MOTS_VIDES = set("de du des la le les l d un une pour et a au aux en par sur dans apres".split())


def decaler(mois: str, n: int) -> str:
    a, m = map(int, mois.split("-"))
    total = a * 12 + m - 1 + n
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def _racines(texte: str) -> frozenset:
    return frozenset(re.sub(r"(ations?|s|x|es?|er|ees?)$", "", w) if len(w) > 4 else w
                     for w in texte.split() if w not in MOTS_VIDES)


def dedoublonner(mots: list[dict], fin: str) -> list[dict]:
    """Google compte ensemble certaines variantes : même historique sur 24 mois = une seule formulation.
    Sous 100 recherches par mois, les paliers se ressemblent trop : il faut aussi les mêmes mots."""
    debut, an = decaler(fin, -23), decaler(fin, -11)
    groupes: OrderedDict = OrderedDict()
    for r in mots:
        recent = tuple(sorted((k, v) for k, v in r["m"].items() if debut <= k <= fin))
        grand = sum(v for k, v in recent if k >= an) / 12 >= 100
        groupes.setdefault((recent, None if grand else _racines(r["keyword_norm"])), []).append(r)
    return [max(g, key=lambda r: (len(r["m"]), -len(r["keyword"]), r["keyword"])) for g in groupes.values()]


def moyenne(m: dict, debut: str) -> float | None:
    """Moyenne mensuelle sur 12 mois ; None si un mois manque."""
    v = [m.get(decaler(debut, i)) for i in range(12)]
    return None if None in v else sum(v) / 12


def evolution(apres: float, avant: float) -> float | None:
    return (apres / avant - 1) * 100 if avant else None


def sous_themes_automatiques(retenus: list[dict], theme: dict) -> list[list[str]]:
    """Hors du français, aucun motif n'est écrit d'avance : les sous-thèmes sont les mots les plus cherchés avec le thème."""
    propres = {w for m in theme["mots"] for w in m.split()}
    poids: dict[str, float] = defaultdict(float)
    emplois: dict[str, int] = defaultdict(int)
    for u in retenus:
        for w in set(u["keyword_norm"].split()):
            if len(w) >= (3 if w.isascii() else 2) and w not in STOPWORDS | MOTS_COURANTS and not w.isdigit() and not any(w.startswith(p) for p in propres):
                poids[w] += u["a"]
                emplois[w] += 1
    mots = [w for w in sorted(poids, key=lambda w: (-poids[w], w)) if emplois[w] >= 2][:6]
    return [[f"mot-{i}", f"Avec « {w} »", rf"(^| ){_litteral(w)}( |$)"] for i, w in enumerate(mots, 1)]


def calculer(theme: dict, lignes: dict) -> dict:
    mots = []
    for r in lignes["mots"]:
        serie = {a: int(float(b)) for a, b in (x.split(":") for x in (r["serie"] or "").split())}
        if serie:
            mots.append({**r, "m": serie})
    if len(mots) < MIN_FORMULATIONS:
        raise Arret(f"seulement {len(mots)} formulation(s) avec un historique sur ce thème ; il en faut au moins "
                    f"{MIN_FORMULATIONS}. Élargissez les mots ou collectez davantage")
    fin = max(max(r["m"]) for r in mots)
    cette, avant = decaler(fin, -11), decaler(fin, -23)
    uniques = dedoublonner(mots, fin)
    for u in uniques:
        u["a"], u["p"] = moyenne(u["m"], cette), moyenne(u["m"], avant)
    comparables = [u for u in uniques if u["a"] is not None and u["p"] is not None]
    if not comparables:
        raise Arret("aucune formulation n'a deux années complètes d'historique : évolution impossible à mesurer")

    # Anomalies : volume au moins triplé en un an, 1 000 recherches par mois ou plus ET au moins 1 % du thème.
    # Un seul terme de ce type fausserait les totaux ; il est écarté et signalé dans le rapport.
    total = sum(u["a"] for u in comparables)
    base = total
    ecartes: list[dict] = []
    for u in sorted(comparables, key=lambda u: -u["a"]):
        if u["a"] >= 3 * max(u["p"], 1) and u["a"] >= max(1000, 0.01 * base):
            ecartes.append(u)
            base -= u["a"]
    exclus = {u["keyword_norm"] for u in ecartes}
    retenus = [u for u in comparables if u["keyword_norm"] not in exclus]
    if not retenus:
        raise Arret("toutes les formulations comparables ont un volume anormal : rapport impossible")

    # Le thème tapé seul (« licenciement ») et le thème précisé (« préavis licenciement ») ne racontent pas la même chose.
    racines = tuple(w for m in theme["mots"] for w in m.split())
    est_seul = lambda u: all(w.startswith(racines) for w in u["keyword_norm"].split() if w not in MOTS_VIDES)  # noqa: E731
    precis = [u for u in retenus if not est_seul(u)]
    a_precis, p_precis = 12 * sum(u["a"] for u in precis), 12 * sum(u["p"] for u in precis)
    seuls = sorted((u for u in comparables if est_seul(u)), key=lambda u: -u["a"])
    precises = {"n": len(precis), "total": a_precis, "avant": p_precis, "evolution": evolution(a_precis, p_precis),
                "baisse": sum(u["a"] < u["p"] for u in precis)}
    seul = {"mot": seuls[0]["keyword"], "avant": seuls[0]["p"], "apres": seuls[0]["a"],
            "evolution": evolution(seuls[0]["a"], seuls[0]["p"]), "ecarte": seuls[0]["keyword_norm"] in exclus} if seuls else None

    # Périmètre constant : le plus d'années complètes possible (5 au plus), avec assez de formulations.
    for ans in (5, 4, 3, 2):
        mois = [decaler(fin, i - ans * 12 + 1) for i in range(ans * 12)]
        constants = [u for u in uniques if u["keyword_norm"] not in exclus and all(x in u["m"] for x in mois)]
        if len(constants) >= max(MIN_FORMULATIONS, 0.4 * len(retenus)) or ans == 2:
            break
    serie = OrderedDict((x, sum(u["m"][x] for u in constants)) for x in mois)
    v = list(serie.values())
    rupture = next((i for i in range(1, len(v)) if v[i - 1] and v[i] / v[i - 1] >= 1.8), None)
    annees = []
    for i in range(ans):
        s = sum(v[i * 12:i * 12 + 12])
        touchee = rupture is not None and rupture // 12 in (i, i - 1)
        annees.append({"annee": mois[i * 12 + 11][:4], "total": s,
                       "evolution": None if i == 0 or touchee else evolution(s, annees[-1]["total"]),
                       "note": "Première année" if i == 0 else "Non comparable" if touchee else None})
    if rupture is not None and rupture // 12 == 0:
        annees[0]["note"] = "Non comparable"

    saison = scenarios = None
    if ans >= 3:
        indices = defaultdict(list)
        for i in range((ans - 3) * 12, ans * 12):
            an = v[i // 12 * 12:i // 12 * 12 + 12]
            indices[int(mois[i][5:])].append(v[i] / (sum(an) / 12) * 100 if sum(an) else 0)
        saison = [round(sum(indices[m]) / 3) for m in range(1, 13)]
        trois = sum(saison[int(x[5:]) - 1] for x in mois[-3:])
        if trois:
            tendance = annees[-1]["evolution"]
            scenarios = {"stabilisation": sum(v[-3:]) / trois * 1200, "mois": [mois[-3], mois[-1]],
                         "poursuite": annees[-1]["total"] * (1 + tendance / 100) if tendance is not None else None}

    # Sous-thèmes : chaque formulation dans un seul, le premier dont le motif correspond.
    langue = lignes["collecte"].get("langue") or "fr"
    if langue != "fr":
        theme = {**theme, "sous_themes": sous_themes_automatiques(retenus, theme)}
    groupes = {cle: {"cle": cle, "nom": nom, "a": 0.0, "p": 0.0, "clic": [], "mots": []}
               for cle, nom, _ in theme["sous_themes"]}
    groupes["autres"] = {"cle": "autres", "nom": "Autres formulations", "a": 0.0, "p": 0.0, "clic": [], "mots": []}
    for u in retenus:
        cle = next((c for c, _, x in theme["sous_themes"] if re.search(x, u["keyword_norm"])), "autres")
        g = groupes[cle]
        g["a"] += u["a"]
        g["p"] += u["p"]
        g["mots"].append(u)
        if u["cpc"]:
            g["clic"].append((float(u["cpc"]), u["a"]))
    somme_a, somme_p = sum(u["a"] for u in retenus), sum(u["p"] for u in retenus)
    sous = []
    for g in sorted(groupes.values(), key=lambda g: -g["a"]):
        if not g["mots"]:
            continue
        poids = sum(a for _, a in g["clic"])
        sous.append({"cle": g["cle"], "nom": g["nom"], "n": len(g["mots"]), "mois": g["a"], "part": g["a"] / somme_a * 100,
                     "evolution": evolution(g["a"], g["p"]),
                     "clic": sum(c * a for c, a in g["clic"]) / poids if poids else None,
                     "tete": [{"mot": u["keyword"], "mois": u["a"], "evolution": evolution(u["a"], u["p"])}
                              for u in sorted(g["mots"], key=lambda u: -u["a"])[:3]]})

    def pic(u):
        m = max((x for x in u["m"] if x >= cette), key=lambda x: u["m"][x])
        return {"mois": m, "volume": u["m"][m], "dernier": u["m"][fin]}
    hausses = [{"mot": u["keyword"], "avant": u["p"], "apres": u["a"], "pic": pic(u),
                "ponctuel": u["m"][pic(u)["mois"]] >= 5 * u["a"] or not u["p"], "ecarte": u["keyword_norm"] in exclus}
               for u in sorted(comparables, key=lambda u: -(u["a"] - u["p"]))
               if u["a"] >= 100 and u["a"] >= 1.2 * u["p"]][:7]

    res = {"theme": {k: theme[k] for k in ("cle", "nom", "sujet", "branche", "mots")},
           "secteur": {k: v for k, v in theme["secteur"].items() if k != "sous_themes"},
           "pays": lignes.get("pays") or LIEUX_CONNUS[FRANCE], "langue": langue,
           "collecte": lignes["collecte"], "fin": fin, "debut": mois[0], "formulations": len(mots), "uniques": len(uniques),
           "comparables": len(retenus), "constantes": len(constants), "serie": serie,
           "rupture": mois[rupture] if rupture is not None else None, "annees": annees, "saison": saison,
           "scenarios": scenarios, "sous_themes": sous,
           "precises": precises, "seul": seul,
           "ensemble": {"mois": somme_a, "evolution": evolution(somme_a, somme_p)}, "hausses": hausses,
           "ecartes": [{"mot": u["keyword"], "avant": u["p"], "apres": u["a"]} for u in ecartes]}
    res["territoires"] = territoires(lignes.get("territoires") or [], exclus)
    res["visibilite"] = visibilite(lignes)
    res["client"] = client(lignes.get("client"))
    res["conseil"] = conseil(theme, retenus, lignes, fin) if langue == "fr" else None
    return res


OUTILS = r"(^| )(modele|exemple|lettre|simul|calcul|formulaire|cerfa|pdf|word)"
# Ces mots signalent un métier, une rémunération ou une réputation, pas une demande de conseil.
HORS_CONSEIL = r"(^| )(salaire|remuneration|convention|avis|formation|stage|metier|emploi|recrutement|disciplin|collaborat|secret|definition)"


def conseil(theme: dict, retenus: list[dict], lignes: dict, fin: str) -> dict:
    """Ce que demande chaque recherche du thème (information, outil, professionnel), puis les recherches de
    professionnel dans toute la branche. Les deux ensembles ne s'additionnent pas : la branche dépasse le thème."""
    pro = theme["secteur"].get("professionnels")
    pro = f"(^| )({pro})" if pro else None

    def demande(u):
        k = u["keyword_norm"]
        if pro and re.search(pro, k) and not re.search(HORS_CONSEIL, k):
            return "conseil"
        return "outil" if re.search(OUTILS, k) else "information"

    def bilan(us, total):
        a, p = sum(u["a"] for u in us), sum(u["p"] for u in us)
        return {"n": len(us), "mois": a, "part": a / total * 100 if total else 0, "evolution": evolution(a, p),
                "tete": [{"mot": u["keyword"], "mois": u["a"]} for u in sorted(us, key=lambda u: -u["a"])[:3]]}

    total = sum(u["a"] for u in retenus)
    types = {t: bilan([u for u in retenus if demande(u) == t], total) for t in ("information", "outil", "conseil")}
    branche = []
    for r in lignes.get("conseil") or []:
        serie = {a: int(float(b)) for a, b in (x.split(":") for x in (r["serie"] or "").split())}
        if serie and not re.search(HORS_CONSEIL, r["keyword_norm"]):
            branche.append({**r, "m": serie})
    branche = dedoublonner(branche, fin)
    # Un seul mois au moins cinq fois au-dessus du mois médian fausserait la tendance : il est ramené à ce mois médian et signalé.
    pics = []
    annuel = sum(v for u in branche for k, v in u["m"].items() if k >= decaler(fin, -11))
    for u in branche:
        for debut in (decaler(fin, -23), decaler(fin, -11)):
            mois = [x for x in (decaler(debut, i) for i in range(12)) if x in u["m"]]
            milieu = sorted(u["m"][x] for x in mois)[len(mois) // 2] if mois else 0
            for x in mois:
                if milieu and u["m"][x] >= 5 * milieu and u["m"][x] - milieu >= 0.01 * annuel:
                    pics.append({"mot": u["keyword"], "mois": x, "volume": u["m"][x]})
                    u["m"] = {**u["m"], x: milieu}
    branche = [{**u, "a": moyenne(u["m"], decaler(fin, -11)), "p": moyenne(u["m"], decaler(fin, -23))} for u in branche]
    branche = [u for u in branche if u["a"] is not None and u["p"] is not None]
    villes = {re.sub(r"^(tribunal judiciaire|conseil de prud hommes) (de la|de l|de|du|des|d) ", "", normalize(v)) for v in lignes.get("villes") or []}
    ville = "( )(" + "|".join(map(_litteral, sorted(villes, key=lambda v: (-len(v), v)))) + ")$" if villes else None

    def precision(u):
        k = u["keyword_norm"]
        if re.search(r"(^| )(gratuit|aides? )", k):
            return "gratuit"
        if re.search(r"(^| )(prix|tarif|cout|honoraire)", k):
            return "prix"
        return "ville" if ville and re.search(ville, k) else "general"

    somme = sum(u["a"] for u in branche)
    return {"mesure": bool(pro), "types": types, "branche": None if not somme else {
        **bilan(branche, somme), "pics": pics, "groupes": {g: bilan([u for u in branche if precision(u) == g], somme) for g in ("general", "ville", "gratuit", "prix")}}}


def client(collecte: dict | None) -> dict | None:
    """Les expressions des internautes. Deux formulations que Google compte ensemble gardent chacune leur ligne : aucun total n'est donc affiché."""
    if not collecte or not collecte["expressions"]:
        return None
    x = collecte["expressions"]
    termes = OrderedDict()
    for e in x:
        termes[e["terme_pro"]] = termes.get(e["terme_pro"], 0) + 1
    # Les mots du vécu d'abord, même moins recherchés que les questions : c'est là que l'écart avec le terme professionnel se voit.
    vecu = [e for e in x if e["registre"] != "question"]
    # Puis les questions, une par terme professionnel à tour de rôle : sinon le terme le plus cherché prend toutes les places.
    rang: dict = defaultdict(int)
    questions = []
    for e in (e for e in x if e["registre"] == "question"):
        questions.append((rang[e["terme_pro"]], len(questions), e))
        rang[e["terme_pro"]] += 1
    choix = vecu[:11] + [e for *_, e in sorted(questions, key=lambda y: y[:2])][:16 - min(11, len(vecu))]
    return {**{k: collecte[k] for k in ("jour", "pages", "candidates", "verifiees")}, "gardees": len(x), "vecu": len(vecu),
            "sans_theme": sum(not e["contient_theme"] for e in x), "questions": list(collecte.get("questions") or [])[:8],
            "termes": sorted(([t, n] for t, n in termes.items() if t), key=lambda y: (-y[1], y[0])),
            "expressions": sorted(choix, key=lambda e: (-(e["volume"] or 0), e["expression"]))}


def territoires(lignes: list[dict], exclus: set) -> dict | None:
    """La formulation la plus recherchée du thème parmi celles mesurées par département."""
    par_mot = defaultdict(list)
    for r in lignes:
        if r["type_territoire"] == "departement" and r["population"] and r["keyword_norm"] not in exclus:
            par_mot[r["keyword_norm"]].append(r)
    if not par_mot:
        return None
    choisi = max(par_mot, key=lambda k: sum(float(r["volume"] or 0) for r in par_mot[k]))
    taux = lambda r: float(r["volume"] or 0) / int(r["population"]) * 1e5  # noqa: E731
    deps = sorted(par_mot[choisi], key=lambda r: (-taux(r), r["territoire"]))
    volume, population = sum(float(r["volume"] or 0) for r in deps), sum(int(r["population"]) for r in deps)
    if not volume or len(deps) < 12:
        return None
    villes = sorted((r for r in lignes if r["type_territoire"] == "ville" and r["keyword_norm"] == choisi and r["population"]
                     and int(r["population"]) >= 200000), key=lambda r: -taux(r))
    ligne = lambda r: {"nom": r["territoire"], "taux": taux(r), "part_volume": float(r["volume"] or 0) / volume * 100,  # noqa: E731
                       "part_population": int(r["population"]) / population * 100}
    peuples = [r for r in deps if int(r["population"]) >= 1000000]
    return {"mot": deps[0]["keyword"], "nombre": len(deps), "moyenne": volume / population * 1e5,
            "premiers": [ligne(r) for r in deps[:12]], "villes": [ligne(r) for r in villes[:3]],
            "bas": [ligne(r) for r in sorted(peuples, key=taux)[:3]]}


def visibilite(lignes: dict) -> dict | None:
    if not lignes.get("requetes") or not lignes.get("releves"):
        return None
    texte = {r["requete_id"]: r["texte"] for r in lignes["requetes"]}
    releves = lignes["releves"]
    reponses = {}
    for r in releves:  # une réponse par recherche et par surface, la plus récente
        if r["ia_presente"] in (True, "true"):
            cle = (r["requete_id"], r["type_releve"])
            if cle not in reponses or r["jour"] >= reponses[cle]["jour"]:
                reponses[cle] = {"requete": texte[r["requete_id"]], "surface": "Mode IA" if r["type_releve"] == "mode_ia" else "Aperçu IA",
                                 "jour": r["jour"], "extrait": extrait(r["texte"])}
    code = str(lignes["requetes"][0]["location_code"])
    lieu = (lignes.get("lieux") or {str(k): v for k, v in LIEUX_CONNUS.items()}).get(code)
    nom_lieu = f"lieu {code}" if not lieu else lieu["nom"] if lieu["categorie"] != "pays" else (
        "France entière" if code == str(FRANCE) else "tout le pays")
    sites = [{"site": s["site"], "famille": s["famille"], "google": int(s["google"]), "ia": int(s["ia"])} for s in lignes["sites"]]
    return {"etude": lignes["requetes"][0]["etude_id"], "lieu": nom_lieu, "recherches": list(texte.values()),
            "passages": len({r["passage_id"] for r in releves}), "jours": [min(r["jour"] for r in releves), max(r["jour"] for r in releves)],
            "sites": sites, "reponses": [reponses[k] for k in sorted(reponses, key=lambda k: (list(texte).index(k[0]), k[1]))]}


def extrait(texte: str | None, longueur: int = 220) -> str:
    """Début de la réponse de l'IA en texte simple, pour le tableau de contrôle à remplir."""
    t = re.sub(r"\u2060[^\u2060\n\[]*(?=\[\[\d+\]\])", "", texte or "")
    t = re.sub(r"\[(Highlight (start|end)|(Début|Fin) de la mise en surbrillance)\]", " ", t)
    t = re.sub(r"\[\[\d+\]\]\([^)]*\)", "", t)
    t = re.sub(r"(?<=\w)\[[^\]]+\]\([^)]*\)", "", t)  # lien répété juste après son propre texte
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"[*#`_|\u2060\u200b]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r" ([.,])(?=\s|$)", r"\1", t)
    return t if len(t) <= longueur else t[:longueur].rsplit(" ", 1)[0] + "…"


# --------------------------------------------------------------------------- #
# Fabrication
# --------------------------------------------------------------------------- #
def corriger_signets(chemin: Path) -> None:
    """La bibliothèque docx donne le même numéro à tous les signets, ce que Word tolère mal ; retire aussi les dossiers du zip."""
    with zipfile.ZipFile(chemin) as z:
        contenu = [(n, z.read(n)) for n in z.namelist() if not n.endswith("/")]
    with zipfile.ZipFile(chemin, "w", zipfile.ZIP_DEFLATED) as z:
        for nom, octets in contenu:
            if nom == "word/document.xml":
                xml = octets.decode("utf-8")
                for balise in ("Start", "End"):
                    n = itertools.count(1)
                    xml = re.sub(rf"<w:bookmark{balise}\b[^>]*>",
                                 lambda m: re.sub(r'w:id="[^"]*"', f'w:id="{next(n)}"', m[0]), xml)
                octets = xml.encode("utf-8")
            z.writestr(nom, octets)


def executer(cmd: list[str]) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
    except FileNotFoundError:
        raise Arret(f"programme absent : {cmd[0]}") from None
    if r.returncode:
        raise Arret(f"{Path(cmd[0]).name} a échoué : {(r.stderr or r.stdout).strip()[-400:]}")
    return r.stdout


def convertir_pdf(docx: Path) -> Path:
    with tempfile.TemporaryDirectory() as profil:
        executer([shutil.which("soffice") or "soffice", f"-env:UserInstallation=file://{profil}", "--headless",
                  "--convert-to", "pdf", "--outdir", str(docx.parent), str(docx)])
    pdf = docx.with_suffix(".pdf")
    if not pdf.exists():
        raise Arret("LibreOffice n'a pas produit le PDF")
    polices = executer(["pdffonts", str(pdf)])
    if manquantes := [p for p in ("Carlito", "Caladea") if p not in polices]:
        raise Arret(f"police(s) absente(s) de la machine : {', '.join(manquantes)} ; la mise en page serait déformée")
    return pdf


def pages_du_sommaire(pdf: Path, titres: list[list[str]]) -> tuple[dict, int]:
    pages = executer(["pdftotext", "-layout", str(pdf), "-"]).split("\f")[:-1]
    net = lambda s: re.sub(r"\s+", " ", s).strip()  # noqa: E731
    trouve = {}
    debut = next(i for i, p in enumerate(pages) if "Sommaire" in map(str.strip, p.splitlines())) + 1
    for titre, ident in titres:
        for i, page in enumerate(pages[debut:], debut + 1):  # couverture, résumé et sommaire exclus
            # Un titre long occupe deux lignes.
            li = [x.strip() for x in page.splitlines() if x.strip()]
            if net(titre) in {net(x) for x in li} | {net(f"{x} {y}") for x, y in zip(li, li[1:])}:
                trouve[ident] = i
                break
    return trouve, len(pages)


def fabriquer(donnees: dict | None, dossier: Path, nom: str, secteur: dict | None = None) -> dict:
    """Deux passes : la première donne les numéros de page, la seconde les écrit dans le sommaire."""
    dossier.mkdir(parents=True, exist_ok=True)
    entree, docx = dossier / "donnees.json", dossier / f"{nom}.docx"
    pages: dict = {}
    for passe in (1, 2):
        progress("Mise en page", passe, 2, force=True)
        entree.write_text(json.dumps({"donnees": donnees, "pages": pages, "secteur": secteur or definir_secteur(None)}, ensure_ascii=False, indent=1), encoding="utf-8")
        infos = json.loads(executer(["node", str(DOSSIER / "generer.js"), str(entree), str(docx)]).splitlines()[-1])
        corriger_signets(docx)
        pages, total = pages_du_sommaire(convertir_pdf(docx), infos["titres"])
    if len(pages) != len(infos["titres"]):
        raise Arret("sommaire incomplet : un titre est introuvable dans le PDF")
    print(f"Titre : {infos['titre']}")
    return {"pages": total, "droit": infos["droit"], "fichiers": [docx.name, docx.with_suffix(".pdf").name]}


def deposer(dossier: Path, prefixe: str, meta: dict) -> str:
    from google.cloud import storage
    bucket = storage.Client(project=PROJECT).bucket(BUCKET)
    types = {".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".pdf": "application/pdf"}
    for f in meta["fichiers"]:
        bucket.blob(prefixe + f).upload_from_filename(str(dossier / f), content_type=types[Path(f).suffix])
    # En dernier : la console n'affiche que les rapports dont la fiche existe.
    bucket.blob(prefixe + "rapport.json").upload_from_string(json.dumps(meta, ensure_ascii=False), content_type="application/json")
    return f"gs://{BUCKET}/{prefixe}"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--theme")
    p.add_argument("--mots", help="mots à rechercher, séparés par des points-virgules (défaut : le thème)")
    p.add_argument("--secteur", default="Droit", help="secteur des données et vocabulaire du rapport")
    p.add_argument("--location", type=int, default=FRANCE, help="code du pays (2250 = France)")
    p.add_argument("--etude", help="étude de visibilité (défaut : la plus récente sur ce thème)")
    p.add_argument("--modele", action="store_true", help="modèle vierge, sans données")
    p.add_argument("--id", default=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    p.add_argument("--lignes", type=Path, help="lignes déjà lues (JSON), au lieu de BigQuery")
    p.add_argument("--local", action="store_true", help="ne rien déposer dans le bucket")
    a = p.parse_args()
    if not a.modele and not a.theme:
        p.error("--theme ou --modele")
    try:
        secteur = definir_secteur(a.secteur)
        if a.modele:
            theme, donnees = {"cle": "modele", "nom": "Modèle vierge"}, None
            nom = "Vantedge-Modele-de-rapport" + ("" if secteur["cle"] == "droit" else f"-{secteur['cle']}")
        else:
            theme = definir_theme(a.theme, a.mots, a.secteur)
            nom = f"Vantedge-Rapport-{theme['cle']}"
            lignes = json.loads(a.lignes.read_text(encoding="utf-8")) if a.lignes else lire(theme, a.etude, a.location)
            donnees = calculer(theme, lignes)
            donnees["genere_le"] = date.today().isoformat()
        dossier = ROOT / "resultats" / "rapports" / theme["cle"] / a.id
        meta = {"id": a.id, "theme": theme["cle"], "nom": theme["nom"],
                "cree_le": datetime.now(timezone.utc).isoformat(timespec="seconds"), "secteur": secteur["nom"],
                **fabriquer(donnees, dossier, nom, secteur)}
        if donnees:
            meta.update(pays=donnees["pays"], langue=donnees["langue"], fin=donnees["fin"], formulations=donnees["comparables"], recherches=round(donnees["ensemble"]["mois"]),
                        evolution=round(donnees["ensemble"]["evolution"] or 0, 1),
                        etude=(donnees["visibilite"] or {}).get("etude"), ecartes=[e["mot"] for e in donnees["ecartes"]])
        (dossier / "rapport.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        progress("Dépôt des fichiers", 1, 1)
        ou = str(dossier) if a.local else deposer(dossier, f"rapports/{theme['cle']}/{a.id}/", meta)
    except Arret as exc:
        print(f"Arrêt : {exc}.", file=sys.stderr)
        return 2
    print(f"Rapport prêt : {meta['nom']}, {meta['pages']} pages, dans {ou}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
