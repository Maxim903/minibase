#!/usr/bin/env python3
"""
mots_client.py — Les mots des internautes d'un pays sur un thème : comment ils nomment un problème dont ils ignorent le terme professionnel.

  python3 mots_client.py --theme licenciement --dry-run
  python3 mots_client.py --theme licenciement --max-cost 1 --load

Aucun référentiel n'existe pour ces mots : ils sont trouvés, puis vérifiés, avec DataForSEO.
  C1 termes        termes professionnels du thème -> dix premières pages de Google
  C2 pages         toutes les recherches qui mènent à ces pages sans employer le mot du thème (DataForSEO Labs)
  C3 propositions  expressions proposées par une IA et par l'équipe : des hypothèses, jamais des résultats
  C4 suggestions   ce que Google complète à partir de ces propositions
  C5 volumes       recherches mensuelles Google Ads ; une proposition de l'IA sans volume est abandonnée
  C6 preuve        une expression trouvée en C2 est déjà prouvée : elle mène à une page du thème. Les autres sont cherchées
                   dans Google et gardées si au moins PREUVE_MIN des dix premières pages parlent du thème.
Une expression n'est retenue que si elle est dite comme les internautes parlent : première personne, mot familier ou question.
Le terme professionnel le plus proche est celui dont les résultats Google contiennent la même page.
Fichiers : gs://minibase/mots_client/<theme>/<run_id>/ ; tables univers_mots_cles.mots_client et mots_client_runs.
Une collecte interrompue se reprend avec --run-id : les réponses déjà payées sont relues.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter as Compte
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import bq_utils
from keyword_360 import STOPWORDS, normalize
from progress import Counter
from rapport_theme import MOTS_COURANTS, THEMES, Arret, definir_theme, motif
from univers_mots_cles import ApiFatal, BudgetExceeded, DataForSEO, Store, ads_keyword, fatal_status, now_iso

PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "test-barometre-juridique")
BUCKET = os.getenv("GCS_BUCKET", "minibase")
DATASET = "univers_mots_cles"
PREUVE_MIN = 3          # pages du thème parmi les dix premières
RANG_MAX = 20           # C2 : la page doit être dans les vingt premiers résultats
MOTS_PAR_PAGE = 300     # les expressions des internautes sont peu cherchées : il faut descendre dans la liste
SUGGESTIONS = 20        # C4 : propositions complétées par Google
WORKERS = 8
PRIX = {"serp": 0.004, "labs_task": 0.012, "labs_item": 0.00012, "suggestion": 0.002, "volumes": 0.09,
        "ia": 0.05}     # ia : plafond prudent par question, le coût réel est de l'ordre du centime

# Première personne : signe le plus sûr que la recherche vient de celui qui vit le problème.
PERSONNE = {
    "fr": "je j me m moi mon ma mes nous notre nos", "en": "i my me we our", "es": "yo mi mis me nos nuestro",
    "de": "ich mein meine meinem meinen mich mir wir uns", "it": "io mio mia miei mi noi", "pt": "eu meu minha me nos",
    "nl": "ik mijn mij me wij ons",
}
# Mots familiers du français, en début de mot (textes normalisés). Ailleurs, première personne et questions suffisent.
FAMILIER = {"fr": r"(^| )(vir(e|es|ee|ees|er)|patron\w*|boss|chef|boulot|job|taf|boite|degag\w+|jet(e|er|ee)|a la porte|dehors|renvoy\w+|chass(e|er|ee)|"
                  r"touch(e|er|es)|thunes?|fric|galere|arnaqu\w+|proprio\w*|se barrer|foutre|foutu\w*)( |$)"}
QUESTION = {
    "fr": r"(^(qui|quel|quels|quelle|quelles|que) |(^| )(comment|combien|pourquoi|quand|peut (on|il|elle)|puis je|ai je|t on|est ce|c est quoi)( |$))",
    "en": r"(^| )(how|what|why|when|can)( |$)", "es": r"(^| )(como|cuanto|cuando|puedo|puede|que hacer)( |$)",
    "de": r"(^| )(wie|was|wann|warum|kann|darf)( |$)", "it": r"(^| )(come|cosa|quanto|quando|posso|puo)( |$)",
    "pt": r"(^| )(como|quanto|quando|posso|pode)( |$)", "nl": r"(^| )(hoe|wat|wanneer|waarom|kan|mag)( |$)",
}
RECHERCHE = {"depth": 10, "resolve_goto_urls": True}  # sans cette option, Google masque l'adresse des pages
SERP = "serp/google/organic/live/advanced"
LABS = "dataforseo_labs/google/ranked_keywords/live"
SUGGEST = "serp/google/autocomplete/live/advanced"
ADS = "keywords_data/google_ads/search_volume/live"
IA = "ai_optimization/gemini/llm_responses"


# --------------------------------------------------------------------------- #
# Règles (sans réseau)
# --------------------------------------------------------------------------- #
def liste(texte: str | None) -> list[str]:
    vus: dict[str, str] = {}
    for m in (texte or "").split(";"):
        m = re.sub(r"\s+", " ", m).strip()
        if normalize(m):
            vus.setdefault(normalize(m), m)
    return list(vus.values())


def utiles(norm: str) -> list[str]:
    return [w for w in norm.split() if len(w) > 2 and w not in STOPWORDS | MOTS_COURANTS and not w.isdigit()]


# Mots de la question elle-même : ils ne disent rien du sujet.
OUTILS = set("""qui que quoi quel quels quelle quelles comment combien pourquoi quand peut puis est cest etre ton faire
how what why when can como cuanto cuando puedo puede hacer wie was wann warum kann darf come cosa quanto quando posso puo pode hoe wat wanneer waarom kan mag""".split())


def sujet(norm: str) -> list[str]:
    return [w for w in utiles(norm) if w not in OUTILS]


def registre(norm: str, langue: str) -> str | None:
    """vecu (première personne), familier, question, ou None : formulation neutre ou professionnelle."""
    langue = langue[:2]
    if len(utiles(norm)) == 0:
        return None
    if set(norm.split()) & set(PERSONNE.get(langue, "").split()):
        return "vecu"
    if langue in FAMILIER and re.search(FAMILIER[langue], norm):
        return "familier"
    # « Quelle indemnité » seul est trop vague : une question doit porter sur deux mots utiles au moins.
    return "question" if langue in QUESTION and re.search(QUESTION[langue], norm) and len(sujet(norm)) >= 2 else None


def pages_du_theme(items: list[dict], rx: str) -> int:
    return sum(bool(re.search(rx, normalize(f"{i.get('title') or ''}"))) for i in items)


def organiques(resultat: list[dict]) -> list[dict]:
    items = [i for r in resultat or [] for i in r.get("items") or [] if i.get("type") == "organic" and i.get("url")]
    return items[:10]


def masquee(url: str) -> bool:
    """Google remplace parfois l'adresse d'une page par une redirection illisible (google.com/goto)."""
    return bool(re.match(r"https?://(www\.)?google\.[a-z.]+/(goto|url)\b", url))


def site(item: dict) -> str | None:
    """Vrai site d'un résultat ; si son adresse est masquée, celui que Google affiche au-dessus du titre."""
    if not masquee(item["url"]):
        return re.sub(r"^https?://(www\.)?", "", item["url"]).split("/")[0]
    m = re.match(r"(?:https?://)?(?:www\.)?([\w-]+(?:\.[\w-]+)+)", item.get("breadcrumb") or "")
    return m[1] if m else None


def reperes(item: dict) -> set[str]:
    """Ce qui identifie une page d'une recherche à l'autre : son adresse, ou son site et le début de son titre."""
    s, titre = site(item), normalize(item.get("title") or "")[:40]
    return ({item["url"]} if not masquee(item["url"]) else set()) | ({f"{s} {titre}"} if s and titre else set())


def questions(resultat: list[dict]) -> list[str]:
    return [q["title"] for r in resultat or [] for i in r.get("items") or [] if i.get("type") == "people_also_ask"
            for q in i.get("items") or [] if q.get("title")]


def terme_proche(pages: list[set[str]], termes: dict[str, set[str]]) -> tuple[str | None, int]:
    """Le terme professionnel dont les résultats Google partagent le plus de pages avec l'expression."""
    communs = {t: sum(bool(p & u) for p in pages) for t, u in termes.items()}
    meilleur = max(communs, key=communs.get, default=None)
    return (meilleur, communs[meilleur]) if meilleur and communs[meilleur] else (None, 0)


def lire_propositions(texte: str) -> list[str]:
    """Tableau JSON de textes dans la réponse de l'IA ; tout le reste est ignoré."""
    m = re.search(r"\[.*\]", texte or "", re.S)
    try:
        valeurs = json.loads(m[0]) if m else []
    except ValueError:
        return []
    propres = (re.sub(r"\s+", " ", v).strip() for v in valeurs if isinstance(v, str))
    return [v for v in propres if v and len(v) <= 80 and len(v.split()) <= 10][:60]


def candidats(sources: dict[str, list[dict]], theme: dict, langue: str) -> dict[str, dict]:
    """Fusionne les sources : {"texte", "volume", et pour une page "page", "rang", "terme"}. Une question qui contient le mot
    du thème est écartée : elle figure déjà dans la collecte ordinaire. Les phrases de l'équipe sont toujours étudiées."""
    rx, out = motif(theme["mots"]), {}
    for source, valeurs in sources.items():
        for v in valeurs:
            kw, norm = ads_keyword(v["texte"]), normalize(v["texte"])
            if not kw or not norm or not utiles(norm):
                continue
            reg, contient = registre(norm, langue), bool(re.search(rx, norm))
            if source != "equipe" and (reg is None or contient and reg == "question"):
                continue
            c = out.setdefault(norm, {"expression": kw, "norm": norm, "registre": reg or "equipe", "contient_theme": contient, "sources": [],
                                      "volume": None, "page_url": None, "page_rang": None, "terme_pro": None,
                                      "pages_communes": None, "pages_theme": None, "pages_vues": None, "site_premier": None})
            if source not in c["sources"]:
                c["sources"].append(source)
            if v.get("volume") is not None:
                c["volume"] = max(v["volume"], c["volume"] or 0)
            if v.get("page") and v["rang"] < (c["page_rang"] or 999):
                c.update(page_url=v["page"], page_rang=v["rang"], terme_pro=v["terme"])
    return out


def a_verifier(cands: dict[str, dict], nombre: int) -> list[dict]:
    """Expressions sans page connue : celles de l'équipe, puis les plus cherchées. Une hypothèse de l'IA sans volume est abandonnée."""
    x = [c for c in cands.values() if not c["page_url"] and (c["volume"] or set(c["sources"]) - {"ia"})]
    return sorted(x, key=lambda c: ("equipe" not in c["sources"], -(c["volume"] or 0), c["registre"] == "question", c["norm"]))[:nombre]


def sans_variantes(gardees: list[dict]) -> list[dict]:
    """« Se faire virer » et « comment se faire virer » disent la même chose : la plus cherchée reste, puis la plus courte."""
    vus: dict = {}
    for x in sorted(gardees, key=lambda x: (-(x["volume"] or 0), len(x["expression"]), x["norm"])):
        vus.setdefault(frozenset(re.sub(r"(ees?|es?|s|er)$", "", w) if len(w) > 3 else w for w in sujet(x["norm"])) or x["norm"], x)
    return list(vus.values())


def estimer(termes: int, pages: int, verifications: int, ia: bool, termes_connus: bool) -> dict:
    lignes = [["C1 termes professionnels dans Google", termes, termes * PRIX["serp"]],
              ["C2 recherches qui mènent aux mêmes pages", pages, pages * (PRIX["labs_task"] + MOTS_PAR_PAGE * PRIX["labs_item"])],
              ["C3 questions à l'IA", (1 if termes_connus else 2) if ia else 0, ((1 if termes_connus else 2) if ia else 0) * PRIX["ia"]],
              ["C4 suggestions de Google", SUGGESTIONS, SUGGESTIONS * PRIX["suggestion"]],
              ["C5 volumes Google Ads", 1, PRIX["volumes"]],
              ["C6 preuve dans Google, au plus", verifications, verifications * PRIX["serp"]]]
    return {"rows": lignes, "total": round(sum(x[2] for x in lignes), 4)}


# --------------------------------------------------------------------------- #
# Collecte
# --------------------------------------------------------------------------- #
class Collecte:
    def __init__(self, api: DataForSEO, store: Store, lieu: int, langue: str):
        self.api, self.store, self.base = api, store, {"location_code": lieu, "language_code": langue}
        self.erreurs: list[str] = []
        self.laissees = 0

    @staticmethod
    def prix(endpoint: str) -> float:
        return {SERP: PRIX["serp"], LABS: PRIX["labs_task"] + MOTS_PAR_PAGE * PRIX["labs_item"], SUGGEST: PRIX["suggestion"],
                ADS: PRIX["volumes"]}.get(endpoint, PRIX["ia"])

    def appel(self, nom: str, endpoint: str, tache: dict, lieu: bool = True) -> list[dict]:
        """Une tâche payante, relue du stockage si elle a déjà réussi. Une erreur isolée n'arrête pas la collecte."""
        deja = self.store.read(f"{nom}.json")
        if not deja and nom.startswith("preuve/"):  # nom employé par les premières collectes (24 décembre 2026)
            deja = self.store.read(f"{nom.replace('preuve/', 'c6/')}.json")
        if deja and deja.get("status_code") in (20000, 40102):
            return deja["result"]
        try:
            t = self.api.live(endpoint, {**(self.base if lieu else {}), **tache}, self.prix(endpoint))
        except (ApiFatal, BudgetExceeded):
            raise
        except RuntimeError as exc:
            self.erreurs.append(f"{nom} : {exc}")
            return []
        if fatal_status(t.get("status_code")):
            raise ApiFatal(f"{t.get('status_message')} ({t.get('status_code')} sur {endpoint})")
        self.store.write(f"{nom}.json", {"collected_at": now_iso(), "status_code": t.get("status_code"), "cost": t.get("cost"),
                                         "data": t.get("data"), "result": t.get("result") or []})
        if t.get("status_code") not in (20000, 40102):  # 40102 : aucun résultat
            self.erreurs.append(f"{nom} : {t.get('status_code')} {t.get('status_message')}")
        return t.get("result") or []

    def serie(self, phase: str, part: int, taches: list[tuple[str, str, dict]], facultatif: bool = False) -> list[list[dict]]:
        """facultatif : au plafond de dépense, les tâches restantes sont laissées de côté au lieu d'arrêter la collecte."""
        c = Counter(phase, len(taches), part=part, parts=6)

        def un(t):
            try:
                r = self.appel(*t)
            except BudgetExceeded:
                if not facultatif:
                    raise
                self.laissees += 1
                r = []
            c.tick(cost=round(self.api.spent, 2))
            return r
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            return list(pool.map(un, taches))

    def demander(self, nom: str, question: str) -> list[str]:
        """Pose une question à l'IA (500 caractères au plus). Le modèle est choisi dans la liste gratuite de DataForSEO."""
        try:
            modeles = [m["model_name"] for r in [self.api.get(f"{IA}/models").get("result") or []] for m in r]
        except RuntimeError as exc:
            self.erreurs.append(f"{nom} : {exc}")
            return []
        rapides = [m for m in modeles if re.fullmatch(r"gemini-[\d.]+-flash", m)] or [m for m in modeles if "flash" in m]
        if not rapides:
            self.erreurs.append(f"{nom} : aucun modèle d'IA disponible")
            return []
        modele = max(rapides, key=lambda m: [int(x) for x in re.search(r"[\d.]+", m)[0].strip(".").split(".")])
        r = self.appel(nom, f"{IA}/live", {"user_prompt": question[:500], "model_name": modele, "max_output_tokens": 4096}, lieu=False)
        texte = "".join(s.get("text") or "" for x in r for i in x.get("items") or [] for s in i.get("sections") or [])
        if r and not (out := lire_propositions(texte)):
            self.erreurs.append(f"{nom} : réponse de l'IA illisible")
        return out if r else []


def collecter(c: Collecte, theme: dict, a) -> dict:
    rx, langue = motif(theme["mots"]), a.lang
    contexte = f"Thème : {theme['nom'][:80]}. Secteur : {theme['secteur']['nom'][:40]}. Langue des recherches : {langue}."
    json_seul = "Réponds seulement par un tableau JSON de textes."
    termes = termes_du_theme(theme, a)
    if not termes:
        termes = c.demander("ia/termes", f"{contexte} Donne les 8 termes techniques que les professionnels emploient pour ce thème, "
                            f"en 1 à 4 mots chacun. {json_seul}")[:8] if a.ia else []
        termes = liste(";".join([theme["nom"], *termes]))
    nom = lambda i, t: f"{i:03d}-{re.sub(r'[^a-z0-9]+', '-', normalize(t))[:50].strip('-') or 'x'}"  # noqa: E731

    res = c.serie("Termes professionnels dans Google", 1, [(f"termes/{nom(i, t)}", SERP, {"keyword": t, **RECHERCHE}) for i, t in enumerate(termes)])
    par_terme = {t: organiques(r) for t, r in zip(termes, res)}
    if not any(par_terme.values()):
        raise Arret("Google n'a renvoyé aucune page pour les termes professionnels : " + " ; ".join(c.erreurs[:2] or termes))
    # Pages du thème, les plus présentes d'abord : une page générale ramènerait des recherches étrangères au sujet.
    poids: Compte = Compte()
    for items in par_terme.values():
        for rang, i in enumerate(items):
            if not masquee(i["url"]) and (re.search(rx, normalize(i.get("title") or "")) or i in items[:3]):
                poids[i["url"]] += 11 - rang
    pages = [u for u, _ in sorted(poids.items(), key=lambda x: (-x[1], x[0])) if re.sub(r"https?://[^/]+", "", u).strip("/")][:a.pages]

    if not pages:
        c.erreurs.append("Google a masqué l'adresse de toutes les pages : la source principale n'a rien donné")
    filtres = ["ranked_serp_element.serp_item.rank_group", "<=", RANG_MAX]
    res = c.serie("Recherches qui mènent aux mêmes pages", 2, [(f"c2/{hash_stable(u)}", LABS, {
        "target": u, "limit": MOTS_PAR_PAGE, "item_types": ["organic"], "order_by": ["keyword_data.keyword_info.search_volume,desc"],
        "filters": [filtres, *(x for m in theme["mots"][:3] for x in ("and", ["keyword_data.keyword", "not_like", f"%{m}%"]))]})
        for u in pages])
    terme_de = {u: min((t for t in termes if any(i["url"] == u for i in par_terme[t])),
                       key=lambda t: next(n for n, i in enumerate(par_terme[t]) if i["url"] == u)) for u in pages}
    sources: dict[str, list] = {"equipe": [{"texte": p} for p in liste(a.phrases)], "pages": [], "ia": [], "suggestions": []}
    for u, r in zip(pages, res):
        for i in (i for x in r for i in x.get("items") or []):
            kd, rang = i.get("keyword_data") or {}, ((i.get("ranked_serp_element") or {}).get("serp_item") or {}).get("rank_group")
            if kd.get("keyword") and rang:
                sources["pages"].append({"texte": kd["keyword"], "volume": (kd.get("keyword_info") or {}).get("search_volume"),
                                         "page": u, "rang": rang, "terme": terme_de[u]})

    if a.ia:
        Counter("Propositions de l'IA", 1, part=3, parts=6)
        sources["ia"] = [{"texte": p} for p in c.demander("ia/expressions",
            f"{contexte} Écris 40 recherches Google courtes (2 à 6 mots) que taperait une personne qui vit ce problème et ignore le terme "
            f"technique. Mots simples et familiers, souvent à la première personne. N'emploie pas : {', '.join(theme['mots'])[:60]}. {json_seul}")]
    # Les phrases de l'équipe d'abord, puis celles de l'IA : Google les complète avec ce que les gens tapent vraiment.
    graines = liste(";".join(p["texte"] for p in sources["equipe"] + sources["ia"]))[:SUGGESTIONS]
    if graines:
        res = c.serie("Suggestions de Google", 4, [(f"c4/{nom(i, g)}", SUGGEST, {"keyword": g}) for i, g in enumerate(graines)])
        sources["suggestions"] = [{"texte": i["suggestion"]} for r in res for x in r for i in x.get("items") or [] if i.get("suggestion")]

    cands = candidats(sources, theme, langue)
    if not cands:
        raise Arret("aucune expression d'internaute trouvée : ajoutez des phrases ou des termes professionnels")
    # Volumes : Labs les donne pour les expressions trouvées par une page. Google Ads mesure les autres, en un appel.
    Counter("Volumes Google Ads", 1, part=5, parts=6)
    mesures = {normalize(r.get("keyword") or ""): r.get("search_volume") for f in c.store.list("c5") for r in (c.store.read(f"c5/{f}") or {}).get("result") or []}
    lot = sorted(x["expression"] for x in cands.values() if x["volume"] is None and x["norm"] not in mesures)[:1000]
    if lot:
        try:
            mesures.update({normalize(r.get("keyword") or ""): r.get("search_volume") for r in c.appel(f"c5/{hash_stable(str(lot))}", ADS, {"keywords": lot})})
        except BudgetExceeded:
            c.erreurs.append(f"plafond atteint : volume de {len(lot)} expression(s) non mesuré")
    for x in cands.values():
        if x["volume"] is None:
            x["volume"] = mesures.get(x["norm"])

    choisies = a_verifier(cands, a.verifications)
    res = c.serie("Preuve dans Google", 6, [(f"preuve/{nom(0, x['norm'])[4:]}-{hash_stable(x['norm'])}", SERP, {"keyword": x["expression"], **RECHERCHE}) for x in choisies], facultatif=True)
    urls_termes = {t: set().union(*(reperes(i) for i in items)) for t, items in par_terme.items()}
    gardees, toutes_questions = [x for x in cands.values() if x["page_url"]], Compte()
    for x, r in zip(choisies, res):
        items = organiques(r)
        x["pages_theme"], x["pages_vues"] = pages_du_theme(items, rx), len(items)
        x["terme_pro"], x["pages_communes"] = terme_proche([reperes(i) for i in items], urls_termes)
        x["site_premier"] = site(items[0]) if items else None
        if x["pages_theme"] >= PREUVE_MIN:
            gardees.append(x)
            toutes_questions.update(set(questions(r)))
    if c.laissees:
        c.erreurs.append(f"plafond atteint : {c.laissees} vérification(s) laissée(s) de côté")
    gardees = sans_variantes(gardees)
    return {"termes": termes, "pages": len(pages), "candidates": len(cands), "verifiees": sum(bool(x["pages_vues"]) for x in choisies), "gardees": gardees,
            "questions": [[q, n] for q, n in sorted(toutes_questions.items(), key=lambda x: (-x[1], x[0]))[:20]]}


def hash_stable(texte: str) -> int:
    import zlib
    return zlib.crc32(texte.encode())


def termes_du_theme(theme: dict, a) -> list[str]:
    connus = THEMES.get(theme["cle"], {}).get("termes", []) if theme["secteur"]["cle"] == "droit" and a.lang == "fr" else []
    return liste(a.termes)[:12] or connus


# --------------------------------------------------------------------------- #
# BigQuery
# --------------------------------------------------------------------------- #
CLE = [("run_key", "STRING", "<theme>/<run_id>"), ("collected_at", "TIMESTAMP", "Fin de la collecte (UTC)")]
TABLES = {
    "mots_client_runs": {"description": "Collectes des mots des internautes, par pays et par thème, une ligne par collecte (mots_client.py).", "cluster": ["run_key"], "columns": [
        *CLE, ("theme", "STRING", "Identifiant du thème"), ("theme_nom", "STRING", "Nom du thème"), ("secteur", "STRING", "Secteur"),
        ("location_code", "INT64", "Code du pays"), ("language_code", "STRING", "Langue"), ("termes", "ARRAY<STRING>", "Termes professionnels"),
        ("pages", "INT64", "Pages professionnelles étudiées"), ("candidates", "INT64", "Expressions trouvées"),
        ("verifiees", "INT64", "Expressions vérifiées dans Google"), ("gardees", "INT64", "Expressions gardées"),
        ("questions", "ARRAY<STRING>", "Questions affichées par Google pour les expressions gardées"),
        ("cout", "FLOAT64", "Coût DataForSEO ($)"), ("gcs_uri", "STRING", "Fichiers d'origine")]},
    "mots_client": {"description": "Expressions du public vérifiées dans Google. Le rapprochement avec le terme professionnel est à valider par un spécialiste.",
                    "cluster": ["run_key"], "added": ("page_url", "page_rang"), "columns": [
        *CLE, ("expression", "STRING", "Ce que tapent les internautes"), ("expression_norm", "STRING", "Forme normalisée"),
        ("registre", "STRING", "vecu (première personne), familier, question ou equipe"), ("volume", "INT64", "Recherches par mois, vide si Google n'en publie pas"),
        ("terme_pro", "STRING", "Terme professionnel dont les résultats Google sont les plus proches"),
        ("pages_communes", "INT64", "Pages communes avec ce terme"), ("pages_theme", "INT64", "Pages du thème parmi les dix premières"),
        ("pages_vues", "INT64", "Résultats observés"), ("site_premier", "STRING", "Premier site affiché"),
        ("page_url", "STRING", "Page du thème à laquelle mène l'expression"), ("page_rang", "INT64", "Rang de cette page dans Google"),
        ("contient_theme", "BOOL", "Contient déjà le mot du thème"), ("sources", "ARRAY<STRING>", "pages, suggestions, ia, equipe")]},
}


def charger(store: Store, cle: str, theme: dict, a, r: dict, cout: float) -> None:
    quand = bq_utils.bq_ts(r["collected_at"])
    tete = {"run_key": cle, "collected_at": quand}
    rows = {
        "mots_client_runs": [{**tete, "theme": theme["cle"], "theme_nom": theme["nom"], "secteur": theme["secteur"]["nom"], "location_code": a.location,
                              "language_code": a.lang, "termes": r["termes"], "pages": r["pages"], "candidates": r["candidates"], "verifiees": r["verifiees"],
                              "gardees": len(r["gardees"]), "questions": [q for q, _ in r["questions"]], "cout": round(cout, 4), "gcs_uri": store.uri}],
        "mots_client": [{**tete, "expression": x["expression"], "expression_norm": x["norm"], "registre": x["registre"], "volume": x["volume"],
                         "terme_pro": x["terme_pro"], "pages_communes": x["pages_communes"], "pages_theme": x["pages_theme"], "pages_vues": x["pages_vues"],
                         "site_premier": x["site_premier"], "page_url": x["page_url"], "page_rang": x["page_rang"], "contient_theme": x["contient_theme"], "sources": x["sources"]} for x in r["gardees"]]}
    bq_utils.check_columns(TABLES, rows)
    uris = {t: [store.upload(f"bq/{t}.ndjson", bq_utils.to_ndjson(v), "application/x-ndjson")] for t, v in rows.items() if v}
    sql = bq_utils.build_load_sql(PROJECT, DATASET, "US", "Univers de mots-clés", TABLES, "run_key", [cle], uris, "mots_client.py")
    for t, n in bq_utils.run_sql(sql, PROJECT, "US"):
        print(f"  {t:<20} {n} lignes")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--theme", required=True)
    p.add_argument("--mots", help="mots du thème, séparés par des points-virgules (défaut : le thème)")
    p.add_argument("--termes", help="termes professionnels, séparés par des points-virgules")
    p.add_argument("--phrases", help="phrases entendues en rendez-vous, séparées par des points-virgules")
    p.add_argument("--secteur", default="Droit")
    p.add_argument("--location", type=int, default=2250)
    p.add_argument("--lang", default="fr")
    p.add_argument("--pages", type=int, default=10)
    p.add_argument("--verifications", type=int, default=40)
    p.add_argument("--sans-ia", dest="ia", action="store_false")
    p.add_argument("--max-cost", type=float, default=1.0)
    p.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--load", action="store_true", help="charger dans BigQuery")
    p.add_argument("--no-gcs", action="store_true")
    a = p.parse_args()
    try:
        theme = definir_theme(a.theme, a.mots, a.secteur)
        connus = termes_du_theme(theme, a)
        est = {**estimer(len(connus) or (9 if a.ia else 1), a.pages, a.verifications, a.ia, bool(connus)), "termes": connus}
        racine_locale = Path("resultats/mots_client") / theme["cle"]
        if a.dry_run:
            (racine_locale / a.run_id).mkdir(parents=True, exist_ok=True)
            (racine_locale / a.run_id / "estimate.json").write_text(json.dumps(est, ensure_ascii=False), encoding="utf-8")
            print(*(f"  {n:<45} {q:>4}  {c:.3f} $" for n, q, c in est["rows"]), sep="\n")
            print(f"Coût maximal : {est['total']:.2f} $ (aucun appel payant)")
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
        store = Store(racine_locale, a.run_id, bucket, f"mots_client/{theme['cle']}")
        deja = (store.read("cout.json") or {}).get("total", 0.0)
        api = DataForSEO(login, mdp, a.max_cost, deja)
        c = Collecte(api, store, a.location, a.lang)
        try:
            r = collecter(c, theme, a)
        finally:
            store.write("cout.json", {"total": round(api.spent, 4)})
        r.update(collected_at=now_iso(), theme=theme["cle"], cout=round(api.spent, 4), erreurs=c.erreurs)
        store.write("mots_client.json", r)
        print(f"✔ {len(r['gardees'])} expressions gardées sur {r['candidates']} trouvées, {r['verifiees']} vérifiées une à une · {api.spent:.3f} $")
        for e in c.erreurs[:5]:
            print(f"  ⚠ {e}")
        if a.load:
            charger(store, f"{theme['cle']}/{a.run_id}", theme, a, r, api.spent)
    except (Arret, ApiFatal, BudgetExceeded) as exc:
        sys.exit(f"⛔ {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
