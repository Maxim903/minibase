#!/usr/bin/env python3
"""
radar_offres.py — Radar des marchés : ce que vend un site, à quel prix, et les mots-clés sur lesquels il se positionne.

  python3 radar_offres.py --sites "axonaut.com ; obat.fr" --dry-run
  python3 radar_offres.py --sites "axonaut.com ; obat.fr" --max-cost 0.5 --load

Pour chaque site, au plus 0,04 $ :
  1. mots     DataForSEO Labs (ranked_keywords) : ses mots-clés dans Google, avec position et visites estimées
  2. pages    sa page d'accueil, puis jusqu'à deux pages « tarifs », « offres » ou « boutique » trouvées dans ses liens
Les prix sont relevés tels qu'ils sont écrits, avec leur phrase : rien n'est inventé. Un prix absent reste absent.
Les ventes ne sont pas calculées ici : ce sont des hypothèses, réglables à l'écran (console/public/radar.js).
Fichiers : gs://minibase/radar_offres/<run_id>/ ; tables univers_mots_cles.radar_offres, radar_offres_mots et radar_offres_prix.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import bq_utils
from keyword_360 import normalize
from mots_client import PRIX, Collecte, liste
from progress import Counter
from radar import Arret
from radar_sites import domaine
from univers_mots_cles import ApiFatal, BudgetExceeded, DataForSEO, Store, now_iso

PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "test-barometre-juridique")
BUCKET = os.getenv("GCS_BUCKET", "minibase")
DATASET = "univers_mots_cles"
MOTS, PAGE = "dataforseo_labs/google/ranked_keywords/live", "on_page/content_parsing/live"
MOTS_MAX, SITES_MAX, PRIX_MAX = 100, 20, 30
PRIX_PAGE = 0.0015      # page lue avec JavaScript ; environ dix fois moins sans
PAGES_MAX = 6           # lectures au plus par site : trois pages, chacune relue une fois avec JavaScript

# Liens à suivre, du plus parlant au moins parlant.
LIENS = [(3, r"\b(tarifs?|prix|pricing|prices?|plans?|abonnements?|formules?|nos offres|offres?|packages)\b"),
         (1, r"\b(boutique|shop|store|produits?|products?|services?|prestations?|catalogue|collections?)\b")]
LIENS_NON = r"\b(plan du site|sitemap|blog|actualites?|articles?|guides?|fiches?|glossaire|emplois?|jobs?|careers?|recrutement|carriere|login|connexion|compte|cgv|cgu|mentions|privacy|confidentialite|presse|partenaires?|aide|help|support|livraison|signup|sign up|inscription|register|terms|legal|updates|application)\b"

NOMBRE = r"\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:[.,]\d{1,2})?|\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:[.,]\d{1,2})?"
MONTANT = re.compile(rf"(?<![\d.,])(?:(?P<a>{NOMBRE})\s*(?P<da>€|euros?\b|eur\b|£|gbp\b|\$|usd\b|chf\b)(?P<c>\d{{2}}(?!\d))?|(?P<db>€|£|\$|chf)\s*(?P<b>{NOMBRE}))", re.I)
DEVISES = {"€": "EUR", "£": "GBP", "$": "USD", "chf": "CHF", "gbp": "GBP", "usd": "USD"}
# Montants qui ne sont pas un prix de vente.
PAS_UN_PRIX = re.compile(r"chiffre d.affaires|\bca\b|capital|amende|penalite|economi|gagne|levee|leve |millions?|milliards?|remise de|reduction|rembours|subvention|\baides?\b|plafond|seuil"
                         r"|salaire|livraison|frais de port|des \d+ ?(?:€|euros)? d.achat|parrain|cadeau|bon d.achat|\bsave\b|turnover|\bfine\b|delivery|shipping|cashback|bonus|credit d.impot|par (?:client|filleul|ami)\b|facture de|jusqu.a|up to")
PERIODES = [("mois", r"(?:/|par|per|a)\s*(?:mois|month|mo)\b|\bmensuel|monthly|\bpcm\b"), ("an", r"(?:/|par|per|a)\s*(?:an|annee|year|yr)\b|\bannuel|yearly|annually"),
            ("heure", r"(?:/|par|per|de l)\s*.?(?:h|heure|hour)\b"), ("jour", r"(?:/|par|per)\s*(?:jour|day)\b")]
SIGNES = {
    "essai gratuit": r"essai gratuit|essayer gratuitement|jours? (?:gratuits?|offerts?)|free trial|try (?:it )?(?:for )?free",
    "version gratuite": r"version gratuite|100 ?% gratuit|gratuit a vie|plan gratuit|offre gratuite|free (?:plan|forever)",
    "sur devis": r"sur devis|devis (?:gratuit|personnalise|en ligne)|demander un devis|get a quote|free quote|request a quote",
    "démonstration": r"demander une demo|reserver une demo|book a demo|request a demo",
    "sans engagement": r"sans engagement|no contract|cancel any ?time|resiliable a tout moment",
    "paiement en plusieurs fois": r"\d ?x sans frais|plusieurs fois|klarna|alma\b|clearpay|pay in \d",
    "satisfait ou remboursé": r"satisfait ou rembourse|money.back",
    "livraison": r"livraison (?:gratuite|offerte|rapide|en \d+)|free delivery|free shipping|next day delivery",
    "avis affichés": r"trustpilot|avis verifies|avis google|\d[.,]\d ?/ ?5",
}


class CollecteOffres(Collecte):
    @staticmethod
    def prix(endpoint: str) -> float:
        return PRIX_PAGE if endpoint == PAGE else PRIX["labs_task"] + MOTS_MAX * PRIX["labs_item"]


def estimer(sites: int) -> dict:
    lignes = [["Mots-clés de chaque site", sites, sites * CollecteOffres.prix(MOTS)], ["Pages lues, au plus", sites * PAGES_MAX, sites * PAGES_MAX * PRIX_PAGE]]
    return {"rows": lignes, "total": round(sum(x[2] for x in lignes), 4)}


# ----------------------------------------------------------------------------
# Lecture d'une page
# ----------------------------------------------------------------------------
def texte_page(i: dict) -> str:
    """Texte de la page, titres marqués « # » : version mise en forme si elle est fournie, sinon rebâtie depuis les blocs."""
    c = i.get("page_content") or {}
    md = i.get("page_as_markdown") or c.get("page_as_markdown")
    if md and md.strip():
        return md
    out: list[str] = []

    def bloc(b) -> None:
        if not isinstance(b, dict):
            return
        if b.get("h_title"):
            out.append(f"{'#' * min(6, max(1, b.get('level') or 2))} {b['h_title']}")
        for partie in ("primary_content", "secondary_content"):
            out.extend(x["text"] for x in b.get(partie) or [] if isinstance(x, dict) and x.get("text"))
        for tableau in b.get("table_content") or []:
            for partie in ("header", "body", "footer"):
                for rang in tableau.get(partie) or []:
                    out.append(" | ".join(x.get("text") or "" for x in rang.get("row_cells") or []))

    for cle in ("header", "main_topic", "secondary_topic"):  # le pied de page n'apprend rien sur l'offre
        for b in c.get(cle) if isinstance(c.get(cle), list) else [c.get(cle)]:
            bloc(b)
    return "\n".join(out)


def page_lue(resultat: list[dict]) -> dict | None:
    """Première page d'une réponse, si le site a bien répondu avec du texte."""
    for r in resultat or []:
        for i in r.get("items") or []:
            if (i.get("status_code") or 0) in range(200, 300) and len((texte := texte_page(i)).strip()) > 80:
                return {**i, "texte": texte}
    return None


def prix_page(page: dict) -> list[dict]:
    """Prix déclarés par le site à Google (fiches produit), puis prix écrits dans le texte."""
    out = []
    for o in (page.get("page_content") or {}).get("offers") or []:
        m = re.search(NOMBRE, str(o.get("price") or "")) if isinstance(o, dict) else None  # parfois un texte : « 1 299,00 € »
        v = nombre(m[0]) if m else None
        if v and 0 < v < 100000:
            out.append({"offre": o.get("name"), "prix": v, "devise": str(o.get("price_currency") or "EUR").upper(), "periode": None, "taxe": None, "a_partir": False, "phrase": "Prix déclaré dans la fiche de la page"})
    ecrits = relever_prix(page["texte"])
    return [x for x in out if x["prix"] not in {y["prix"] for y in ecrits}] + ecrits


def liens(page: dict, base: str, dom: str, langue: str) -> list[str]:
    """Jusqu'à deux pages du même site qui parlent d'offre ou de prix."""
    trouves: dict[str, tuple] = {}

    def noter(url, ancre):
        try:
            url = urljoin(base, url.strip()).split("#")[0].split("?")[0]
            u = urlsplit(url)
            hote = (u.hostname or "").removeprefix("www.")
        except (AttributeError, ValueError):
            return  # lien mal écrit par le site, par exemple « https://[adresse] »
        if u.scheme not in ("http", "https") or not (hote == dom or hote.endswith("." + dom)) or u.path in ("", "/") or re.search(r"\.(pdf|jpe?g|png|zip|webp)$", u.path, re.I):
            return
        texte = normalize(f"{u.path} {ancre or ''}")
        if re.search(LIENS_NON, texte):
            return
        points = next((n for n, m in LIENS if re.search(m, texte)), 0)
        autre = re.match(r"/([a-z]{2})(?:-[a-z]{2})?/", u.path + "/", re.I)
        if points and not (autre and autre[1].lower() != langue[:2] and autre[1].lower() in {"en", "es", "de", "it", "pt", "nl", "fr", "us", "uk", "gb"} and not (langue[:2] == "en" and autre[1].lower() in {"uk", "gb", "us"})):
            cle = url.rstrip("/")
            trouves[cle] = min(trouves.get(cle, (9, 9, 9)), (-points, not u.path.startswith(f"/{langue[:2]}/"), len(u.path))) + (url,)

    def parcourir(x):
        if isinstance(x, dict):
            if x.get("url"):
                noter(x["url"], x.get("anchor_text") or x.get("text"))
            for v in x.values():
                parcourir(v)
        elif isinstance(x, list):
            for v in x:
                parcourir(v)

    parcourir(page.get("page_content"))
    for ancre, url in re.findall(r"\[([^\]\n]{0,120})\]\(([^)\s]+)", page["texte"]):
        noter(url, ancre)
    return [v[-1] for v in sorted(trouves.values())][:2]


def propre(t: str) -> str:
    t = re.sub(r"~~[^~]*~~", " ", t).replace("|", " · ")  # ancien prix barré ; cellules de tableau séparées
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    return re.sub(r"\s+", " ", re.sub(r"[*_`#>~]+|\\", " ", t)).strip(" -–·:")


def nombre(t: str, centimes: str | None = None) -> float:
    t = re.sub(r"[ \u00a0\u202f]", "", t)
    t = t.replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", t) else t.replace(",", ".")
    return float(f"{t}.{centimes}") if centimes and "." not in t else float(t)


def nom_de_carte(lignes: list[str], n: int) -> str | None:
    """« Pro », deux lignes au-dessus de « 32 € » : nom de formule écrit sans être un titre."""
    for brute in reversed(lignes[max(0, n - 4):n]):
        t = propre(brute)
        if re.match(r"\s*#{1,6}\s", brute) or MONTANT.search(t):
            return None
        if 2 <= len(t) and len(t.split()) <= 3 and re.match(r"[A-ZÀ-Ý]", t) and not re.search(r"\d|%|mensuel|annuel|populaire|recommande|nouveau|monthly|yearly|popular|partir|from|panier|cart", plat(t)):
            return t
    return None


def relever_prix(markdown: str) -> list[dict]:
    """Chaque prix écrit dans la page, avec le titre qui le précède, sa période et la phrase d'origine."""
    trouves, titre, vus = [], None, {}
    lignes = [x for x in (markdown or "").replace("\\n", "\n").split("\n") if x.strip()]
    for n, brute in enumerate(lignes):
        ligne = propre(brute)
        if re.match(r"\s*#{1,6}\s", brute) and not MONTANT.search(ligne):
            titre = ligne[:90] or titre
            continue
        # « 29 » puis « €/mois » sur la ligne suivante : fréquent dans les grilles de tarifs.
        suite = propre(lignes[n + 1]) if n + 1 < len(lignes) else ""
        texte = f"{ligne} {suite}" if re.fullmatch(r"\D{0,25}\d[\d .,\u00a0\u202f]*", ligne) and re.match(r"(€|£|euros?\b)", suite) else ligne
        montants = list(MONTANT.finditer(texte))
        for k, m in enumerate(montants):
            fin = montants[k + 1].start() if k + 1 < len(montants) else len(texte)
            debut = montants[k - 1].end() if k else 0
            apres = f"{texte[m.end():fin][:50]} {suite[:40] if fin == len(texte) and len(texte) - m.end() < 25 and not MONTANT.search(suite) else ''}"
            avant, apres = plat(texte[max(debut, m.start() - 60):m.start()]), plat(apres)
            valeur = nombre(m["a"] or m["b"], m["c"])
            if not 0 < valeur < 100000 or re.search(r"=\s*$", avant) or PAS_UN_PRIX.search(f"{avant} {apres[:30]}") or re.match(r"\s*(k|m|md|millions?|%)\b", apres):
                continue
            devise = (m["da"] or m["db"]).lower()
            periode = next((p for p, motif in PERIODES if re.search(motif, apres[:55])), None)
            taxe = "HT" if re.search(r"\bht\b|ex\.? vat|\+ ?vat", apres) else "TTC" if re.search(r"\bttc\b|inc\.? vat", apres) else None
            # Dans une carte produit, le nom est sur la même ligne ; sinon c'est le dernier titre lu.
            devant = propre(texte[debut:m.start()]).strip(" -–·:,")
            phrase_entiere = len(devant.split()) > 9 or re.search(r"[.?!] |\b(?:de|a|coute|partir|from|at|of|is|puis)$", plat(devant))
            if re.fullmatch(r"[\W\d]*(?:paiement |facture |soit )?\w*(?:annuel|mensuel)\w*(?: de)?\W*", plat(devant)):
                periode = periode or ("an" if "annuel" in plat(devant) else "mois")
            nom = devant if len(devant) >= 8 and not phrase_entiere else nom_de_carte(lignes, n) or titre
            # Le même montant revient souvent dans un tableau, puis dans les questions fréquentes : une fois suffit.
            if (valeur, periode) in vus and (periode or normalize(nom or "") in vus[valeur, periode]) or not periode and any(v == valeur and p for v, p in vus):
                continue
            vus.setdefault((valeur, periode), set()).add(normalize(nom or ""))
            trouves.append({"offre": nom, "prix": valeur, "devise": DEVISES.get(devise, "EUR"), "periode": periode, "taxe": taxe,
                            "a_partir": bool(re.search(r"partir de|des\s*$|from\s*$|starting", avant)), "phrase": (f"{texte} {suite[:60]}" if len(texte) < 15 else texte[max(0, m.start() - 80):m.end() + 60]).strip()})
    return trouves


def plat(t: str) -> str:
    """Minuscules sans accents, ponctuation gardée : « /mois », « l’année »."""
    return "".join(c for c in unicodedata.normalize("NFKD", t.lower()) if not unicodedata.combining(c)).replace("’", "'")


def presentation(markdown: str) -> tuple[str | None, str | None, list[str]]:
    """Titre principal, première vraie phrase, et titres de parties : ce que le site dit vendre."""
    titres, phrase = [], None
    for brute in (markdown or "").replace("\\n", "\n").split("\n"):
        t = propre(brute)
        if not t or re.search(r"cookie|consent|javascript|navigateur|browser", plat(t)):
            continue
        if re.match(r"\s*#{1,6}\s", brute):
            if 3 <= len(t) <= 140 and t not in titres:
                titres.append(t)
        elif phrase is None and titres and len(t) >= 50 and len(t.split()) >= 8:
            phrase = t[:300]
    return (titres[0] if titres else None), phrase, titres[1:13]


# ----------------------------------------------------------------------------
# Un site
# ----------------------------------------------------------------------------
def mots_du_site(resultat: list[dict]) -> tuple[dict, list[dict]]:
    r = (resultat or [{}])[0] or {}
    m = r.get("metrics") or {}
    total = {"mots_total": r.get("total_count"), "visites": bq_utils.to_float((m.get("organic") or {}).get("etv")),
             "visites_pub": bq_utils.to_float((m.get("paid") or {}).get("etv")), "mots_pub": (m.get("paid") or {}).get("count")}
    mots = []
    for i in r.get("items") or []:
        k, s = i.get("keyword_data") or {}, (i.get("ranked_serp_element") or {}).get("serp_item") or {}
        info = k.get("keyword_info") or {}
        if k.get("keyword"):
            mots.append({"mot": k["keyword"], "volume": info.get("search_volume"), "cpc": bq_utils.to_float(info.get("cpc")), "rang": s.get("rank_group"),
                         "visites": bq_utils.to_float(s.get("etv")), "publicite": s.get("type") == "paid",
                         "intention": (k.get("search_intent_info") or {}).get("main_intent"), "url": s.get("url")})
    return total, mots


def etudier(c: Collecte, dom: str) -> dict:
    # Rangé par nom de site : ajouter un site à la liste ne mélange pas les réponses déjà payées.
    base = f"sites/{dom}"
    total, mots = mots_du_site(c.appel(f"{base}/mots", MOTS, {"target": dom, "limit": MOTS_MAX, "item_types": ["organic", "paid"],
                                                               "order_by": ["ranked_serp_element.serp_item.etv,desc"]}))
    langue = c.base["language_code"]

    def lire(nom: str, url: str, js: bool) -> dict | None:
        return page_lue(c.appel(f"{base}/{nom}{'_js' if js else ''}", PAGE, {"url": url, "markdown_view": True, "accept_language": langue, "disable_cookie_popup": True,
                                                                           **({"enable_javascript": True} if js else {})}, lieu=False))

    accueil_url = f"https://{dom}/"
    accueil = lire("accueil", accueil_url, False)
    if not accueil:
        accueil_url = f"https://www.{dom}/" if dom.count(".") == 1 else accueil_url
        accueil = lire("accueil_www", accueil_url, True)
    pages, prix = [], []
    if accueil:
        pages.append((accueil_url, accueil))
        for k, url in enumerate(liens(accueil, accueil_url, dom, langue)):
            p = lire(f"offre{k}", url, False)
            if not p or not prix_page(p):
                p = lire(f"offre{k}", url, True) or p  # les grilles de tarifs s'affichent souvent avec JavaScript
            if p:
                pages.append((url, p))
    # Les pages de tarifs d'abord : c'est leur prix qui décrit l'offre. L'accueil complète.
    for url, p in pages[1:] + pages[:1]:
        for x in prix_page(p):
            if (x["prix"], x["periode"], x["offre"]) not in {(y["prix"], y["periode"], y["offre"]) for y in prix}:
                prix.append({**x, "page": url})
    texte = plat("\n".join(p["texte"] for _, p in pages))
    titre, phrase, parties = presentation(accueil["texte"]) if accueil else (None, None, [])
    return {"site": dom, **total, "titre": titre, "presentation": phrase, "parties": parties, "signes": [s for s, m in SIGNES.items() if re.search(m, texte)],
            "pages": [u for u, _ in pages], "mots": mots, "prix": [{"ordre": n, **x} for n, x in enumerate(prix[:PRIX_MAX])]}


CLE = [("run_key", "STRING", "Identifiant de l'étude"), ("collected_at", "TIMESTAMP", "Fin de l'étude (UTC)"), ("location_code", "INT64", "Code du pays"), ("site", "STRING", "Domaine étudié")]
TABLES = {
    "radar_offres": {"description": "Offre d'un site : une ligne par site étudié (radar_offres.py).", "cluster": ["site"], "columns": [
        *CLE, ("mots_total", "INT64", "Mots-clés du site dans Google"), ("visites", "FLOAT64", "Visites par mois estimées, résultats naturels"),
        ("visites_pub", "FLOAT64", "Visites par mois estimées, annonces"), ("mots_pub", "INT64", "Mots-clés avec annonce"),
        ("titre", "STRING", "Titre principal de l'accueil"), ("presentation", "STRING", "Première phrase de présentation"), ("parties", "ARRAY<STRING>", "Titres des parties de l'accueil"),
        ("signes", "ARRAY<STRING>", "Conditions affichées : essai gratuit, sur devis…"), ("pages", "ARRAY<STRING>", "Pages lues"), ("cout", "FLOAT64", "Coût de toute l'étude ($)")]},
    "radar_offres_mots": {"description": "Mots-clés sur lesquels un site se positionne (radar_offres.py).", "cluster": ["site"], "columns": [
        *CLE, ("mot", "STRING", "Mot-clé"), ("volume", "INT64", "Recherches par mois"), ("cpc", "FLOAT64", "Prix du clic ($)"), ("rang", "INT64", "Position dans Google"),
        ("visites", "FLOAT64", "Visites par mois estimées"), ("publicite", "BOOL", "Annonce payante"), ("intention", "STRING", "Intention principale"), ("url", "STRING", "Page affichée")]},
    "radar_offres_prix": {"description": "Prix écrits sur les pages d'un site (radar_offres.py).", "cluster": ["site"], "columns": [
        *CLE, ("ordre", "INT64", "Rang d'apparition, pages de tarifs d'abord"), ("offre", "STRING", "Titre ou produit"), ("prix", "FLOAT64", "Montant"), ("devise", "STRING", "Devise"), ("periode", "STRING", "mois, an, heure, jour ; vide pour un achat"),
        ("taxe", "STRING", "HT ou TTC si c'est écrit"), ("a_partir", "BOOL", "« À partir de »"), ("phrase", "STRING", "Texte d'origine"), ("page", "STRING", "Page lue")]},
}


def lignes_bq(run_id: str, location: int, r: dict) -> dict[str, list[dict]]:
    rows: dict[str, list[dict]] = {t: [] for t in TABLES}
    for s in r["sites"]:
        tete = {"run_key": run_id, "collected_at": bq_utils.bq_ts(r["collected_at"]), "location_code": location, "site": s["site"]}
        rows["radar_offres"].append({**tete, **{k: v for k, v in s.items() if k not in ("site", "mots", "prix")}, "cout": r["cout"]})
        rows["radar_offres_mots"] += [{**tete, **m} for m in s["mots"]]
        rows["radar_offres_prix"] += [{**tete, **p} for p in s["prix"]]
    bq_utils.check_columns(TABLES, rows)
    return rows


def charger(store: Store, run_id: str, location: int, r: dict) -> None:
    uris = {t: [store.upload(f"bq/{t}.ndjson", bq_utils.to_ndjson(v), "application/x-ndjson")] for t, v in lignes_bq(run_id, location, r).items() if v}
    sql = bq_utils.build_load_sql(PROJECT, DATASET, "US", "Univers de mots-clés", TABLES, "run_key", [run_id], uris, "radar_offres.py")
    for t, n in bq_utils.run_sql(sql, PROJECT, "US"):
        print(f"  {t:<20} {n} lignes")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sites", required=True, help="sites à étudier, séparés par des points-virgules")
    p.add_argument("--location", type=int, default=2250)
    p.add_argument("--lang", default="fr")
    p.add_argument("--max-cost", type=float, default=0.5)
    p.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--load", action="store_true", help="charger dans BigQuery")
    p.add_argument("--no-gcs", action="store_true")
    a = p.parse_args(argv)
    try:
        saisis = liste(a.sites)
        sites = list(dict.fromkeys(d for s in saisis if (d := domaine(s))))
        if not sites:
            raise Arret("indiquez au moins un site, par exemple axonaut.com")
        if len(sites) > SITES_MAX:
            raise Arret(f"{len(sites)} sites demandés, {SITES_MAX} au plus par étude")
        est = estimer(len(sites))
        print(f"Coût maximal estimé : {est['total']:.3f} $ pour {len(sites)} site(s)")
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
        store = Store(Path("resultats/radar_offres"), a.run_id, bucket, "radar_offres")
        reglages = {"location": a.location, "lang": a.lang}
        if (anciens := store.read("reglages.json")) and anciens != reglages:
            raise Arret(f"l'étude {a.run_id} a été faite pour un autre pays ou une autre langue : remettez les mêmes, ou laissez l'identifiant vide")
        store.write("reglages.json", reglages)
        api = DataForSEO(login, mdp, a.max_cost, (store.read("cout.json") or {}).get("total", 0.0))
        c, compte = CollecteOffres(api, store, a.location, a.lang), Counter("Sites étudiés", len(sites))

        def un(x: str) -> dict | None:
            try:
                s = etudier(c, x)
            except (ApiFatal, BudgetExceeded):
                raise
            except Exception as exc:  # une page inattendue ne doit pas faire perdre l'étude des autres sites
                c.erreurs.append(f"{x} : page inattendue, site laissé de côté ({type(exc).__name__} : {exc})")
                s = None
            compte.tick(cost=round(api.spent, 3))
            return s

        try:
            with ThreadPoolExecutor(4) as pool:
                etudes = [s for s in pool.map(un, sites) if s]
        finally:
            store.write("cout.json", {"total": round(api.spent, 4)})
        utiles = [s for s in etudes if s["mots"] or s["pages"]]
        if not utiles:
            raise Arret("aucun site n'a pu être lu" + (f" : {c.erreurs[0]}" if c.erreurs else ""))
        r = {"collected_at": now_iso(), "cout": round(api.spent, 4), "sites": utiles, "muets": [s["site"] for s in etudes if not s["pages"]], "erreurs": c.erreurs}
        store.write("offres.json", r)
        print(f"✔ {len(utiles)} sites étudiés, dont {sum(bool(s['prix']) for s in utiles)} avec un prix affiché · {api.spent:.3f} $")
        for e in c.erreurs:
            print(f"  ⚠ {e}")
        if a.load:
            charger(store, a.run_id, a.location, r)
    except (Arret, ApiFatal, BudgetExceeded) as exc:
        sys.exit(f"⛔ {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
