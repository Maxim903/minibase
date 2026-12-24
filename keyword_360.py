#!/usr/bin/env python3
"""
keyword_360.py — Explore le champ lexical complet autour d'un mot-clé via DataForSEO.

Pipeline 100 % déterministe :
  1. Collecte multi-sources (DataForSEO Labs + SERP Google)
       - related_keywords     : graphe des "recherches associées" (profondeur réglable)
       - keyword_suggestions  : requêtes longue traîne contenant le mot-clé
       - keyword_ideas        : idées sémantiquement proches (même sans le mot-clé)
       - SERP organique       : "Autres questions posées" (PAA) + "Recherches associées"
       - autocomplete         : suggestions Google Suggest
  2. Expansion optionnelle : on relance keyword_suggestions sur les N meilleurs mots-clés
  3. Normalisation + déduplication (accents, casse, espaces), fusion des sources
  4. Classification par règles : questions, modificateurs commerciaux/info/locaux
  5. Regroupement en facettes thématiques (token discriminant le plus fréquent)
  6. Extraction du vocabulaire (unigrammes / bigrammes) = champ lexical
  7. Export CSV + JSON + rapport Markdown

Usage :
  export DATAFORSEO_LOGIN=...  DATAFORSEO_PASSWORD=...
  python keyword_360.py "chaussures de running"
  python keyword_360.py "crédit immobilier" --depth 2 --expand 10 --out resultats/
  python keyword_360.py "yoga" --from-raw resultats/yoga/raw.json   # retraitement sans appel API

Stockage Google Cloud Storage (optionnel, nécessite `pip install google-cloud-storage`) :
  python keyword_360.py "yoga"                 # bucket par défaut : minibase (projet test-barometre-juridique)
  python keyword_360.py "yoga" --no-gcs        # local uniquement
    -> gs://minibase/keyword_360/yoga/20261205-143000/{raw.json, analysis.json, keywords.csv, report.md}
  python keyword_360.py "yoga" --from-raw gs://minibase/keyword_360/yoga/20261205-143000/raw.json
  Authentification : identifiants par défaut de Google (gcloud auth application-default login,
  ou GOOGLE_APPLICATION_CREDENTIALS=/chemin/cle-compte-de-service.json).
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from lieux import langue_google, verifier_labs
from progress import progress

API_BASE = "https://api.dataforseo.com/v3"

# Stockage par défaut (surchargeable par options ou variables d'environnement).
# Le bucket est en multi-région "US" : l'emplacement n'a pas à être indiqué pour y écrire.
DEFAULT_GCP_PROJECT = "test-barometre-juridique"
DEFAULT_GCS_BUCKET = "minibase"

# --------------------------------------------------------------------------- #
# Lexique (français + quelques équivalents anglais). Modifiable librement.
# --------------------------------------------------------------------------- #
STOPWORDS = set("""
le la les l un une des du de d au aux a à et ou en pour par sur sous avec sans dans
ce cet cette ces mon ma mes ton ta tes son sa ses notre nos votre vos leur leurs
qui que quoi dont est sont il elle ils elles on je tu nous vous se s y ne pas plus
the a an of to for in on with and or is are how what why
""".split())

QUESTION_WORDS = ["comment", "pourquoi", "quel", "quelle", "quels", "quelles", "quoi",
                  "combien", "ou", "quand", "qui", "est ce", "faut il", "peut on",
                  "how", "what", "why", "when", "where", "which", "who", "can", "does"]

MODIFIERS = {
    "commercial": ["prix", "tarif", "cout", "pas cher", "promo", "solde", "acheter", "achat",
                   "meilleur", "meilleure", "meilleurs", "top", "comparatif", "avis", "test",
                   "vs", "ou acheter", "devis", "offre", "reduction", "code promo", "best", "buy",
                   "cheap", "price", "review"],
    "informationnel": ["definition", "c est quoi", "signification", "guide", "tuto", "tutoriel",
                       "exemple", "astuce", "conseil", "idee", "histoire", "avantage",
                       "inconvenient", "difference", "fonctionnement", "liste"],
    "local": ["pres de moi", "a proximite", "paris", "lyon", "marseille", "toulouse", "bordeaux",
              "lille", "nantes", "near me", "magasin", "boutique"],
    "navigationnel": ["login", "connexion", "site officiel", "contact", "telephone", "adresse",
                      "horaires", "app", "application"],
}


# --------------------------------------------------------------------------- #
# Utilitaires texte
# --------------------------------------------------------------------------- #
def _non_latine(c: str) -> bool:
    return ord(c) >= 0x370 and unicodedata.category(c)[0] == "L" and not unicodedata.name(c, "LATIN").startswith("LATIN")


def normalize(text: str) -> str:
    """Minuscules, sans accents, ponctuation -> espace, espaces compactés.
    Les autres alphabets (arabe, cyrillique, japonais…) sont conservés : sans cela, leurs mots-clés disparaîtraient."""
    text = unicodedata.normalize("NFKD", text.lower())
    if any(map(_non_latine, text)):
        garde, latine = [], False
        for c in text:
            if unicodedata.combining(c) and latine:
                continue  # accent d'une lettre latine
            if not unicodedata.combining(c):
                latine = not _non_latine(c)
            garde.append(c if unicodedata.category(c)[0] in "LMN" else " ")
        return re.sub(r"\s+", " ", unicodedata.normalize("NFC", "".join(garde))).strip()
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def tokens(text: str) -> list[str]:
    return [t for t in normalize(text).split() if t not in STOPWORDS and len(t) > 1]


def contains_phrase(norm_kw: str, phrase: str) -> bool:
    return re.search(rf"(^| ){re.escape(phrase)}( |$)", norm_kw) is not None


def slug_of(text: str) -> str:
    """Nom de dossier : lettres latines et chiffres ; empreinte stable pour les autres alphabets."""
    n = normalize(text)
    return n.replace(" ", "-") if n.isascii() and n else "mot-" + hashlib.sha1((n or text).encode()).hexdigest()[:10]


def light_stem(tok: str) -> str:
    """Racinisation minimale (pluriels) pour regrouper chaussure/chaussures."""
    for suf in ("aux", "s", "x"):
        if len(tok) > 4 and tok.endswith(suf):
            return tok[: -len(suf)] + ("al" if suf == "aux" else "")
    return tok


# --------------------------------------------------------------------------- #
# Client DataForSEO
# --------------------------------------------------------------------------- #
class DataForSEO:
    def __init__(self, login: str, password: str, verbose: bool = True):
        token = base64.b64encode(f"{login}:{password}".encode()).decode()
        self.headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}
        self.verbose = verbose
        self.total_cost = 0.0

    def post(self, endpoint: str, task: dict, retries: int = 3) -> list[dict]:
        url = f"{API_BASE}/{endpoint}"
        data = json.dumps([task]).encode()
        for attempt in range(1, retries + 1):
            try:
                req = urllib.request.Request(url, data=data, headers=self.headers, method="POST")
                with urllib.request.urlopen(req, timeout=120) as resp:
                    payload = json.loads(resp.read().decode())
                break
            except (urllib.error.URLError, TimeoutError) as exc:
                if attempt == retries:
                    raise RuntimeError(f"{endpoint}: échec réseau ({exc})") from exc
                time.sleep(2 ** attempt)

        self.total_cost += payload.get("cost") or 0
        tasks = payload.get("tasks") or []
        if not tasks:
            raise RuntimeError(f"{endpoint}: réponse vide ({payload.get('status_message')})")
        t = tasks[0]
        if t.get("status_code") != 20000:
            raise RuntimeError(f"{endpoint}: {t.get('status_code')} {t.get('status_message')}")
        if self.verbose:
            print(f"  ✓ {endpoint}  (coût {t.get('cost', 0):.4f} $)", file=sys.stderr)
        return t.get("result") or []


# --------------------------------------------------------------------------- #
# Collecte
# --------------------------------------------------------------------------- #
def collect(api: DataForSEO, seed: str, loc: int, lang: str, depth: int, limit: int,
            expand: int, serp_loc: int | None = None) -> dict:
    # Labs ne connaît que les pays ; les résultats Google et les suggestions acceptent aussi une ville.
    serp = {"location_code": serp_loc or loc, "language_code": langue_google(lang)}
    base = {"location_code": loc, "language_code": lang}
    raw: dict = {"seed": seed, "location_code": loc, "language_code": lang, "serp_location_code": serp_loc}

    calls = {
        "related_keywords": ("dataforseo_labs/google/related_keywords/live",
                             {**base, "keyword": seed, "depth": depth, "limit": limit,
                              "include_seed_keyword": True}),
        "keyword_suggestions": ("dataforseo_labs/google/keyword_suggestions/live",
                                {**base, "keyword": seed, "limit": limit,
                                 "include_seed_keyword": True}),
        "keyword_ideas": ("dataforseo_labs/google/keyword_ideas/live",
                          {**base, "keywords": [seed], "limit": limit}),
        "serp": ("serp/google/organic/live/advanced",
                 {**serp, "keyword": seed, "depth": 20}),
        "autocomplete": ("serp/google/autocomplete/live/advanced",
                         {**serp, "keyword": seed}),
    }
    total = len(calls) + max(0, expand)
    for i, (name, (endpoint, task)) in enumerate(calls.items()):
        progress("Appels DataForSEO", i, total, cost=round(api.total_cost, 4))
        try:
            raw[name] = api.post(endpoint, task)
        except RuntimeError as exc:
            print(f"  ✗ {exc}", file=sys.stderr)
            raw[name] = []

    raw["expansion"] = {}
    if expand > 0:
        first = extract(raw)
        top = sorted((k for k in first.values() if k["norm"] != normalize(seed)),
                     key=lambda k: k["search_volume"] or 0, reverse=True)[:expand]
        print(f"→ Expansion sur {len(top)} mots-clés", file=sys.stderr)
        for i, kw in enumerate(top):
            progress("Expansion sur les meilleurs mots-clés", len(calls) + i, len(calls) + len(top))
            try:
                raw["expansion"][kw["keyword"]] = api.post(
                    "dataforseo_labs/google/keyword_suggestions/live",
                    {**base, "keyword": kw["keyword"], "limit": max(50, limit // 4)})
            except RuntimeError as exc:
                print(f"  ✗ {exc}", file=sys.stderr)
    return raw


# --------------------------------------------------------------------------- #
# Extraction + fusion
# --------------------------------------------------------------------------- #
def _labs_record(kd: dict) -> dict:
    """Aplatit un objet keyword_data (format DataForSEO Labs)."""
    info = kd.get("keyword_info") or {}
    props = kd.get("keyword_properties") or {}
    intent = kd.get("search_intent_info") or {}
    return {
        "keyword": kd.get("keyword", ""),
        "search_volume": info.get("search_volume"),
        "cpc": info.get("cpc"),
        "competition": info.get("competition"),
        "keyword_difficulty": props.get("keyword_difficulty"),
        "main_intent": intent.get("main_intent"),
    }


def extract(raw: dict) -> dict[str, dict]:
    store: dict[str, dict] = {}

    def add(rec: dict, source: str):
        kw = (rec.get("keyword") or "").strip()
        if not kw:
            return
        key = normalize(kw)
        if not key:
            return
        cur = store.setdefault(key, {"keyword": kw, "norm": key, "sources": set(),
                                     "search_volume": None, "cpc": None, "competition": None,
                                     "keyword_difficulty": None, "main_intent": None})
        cur["sources"].add(source)
        for f in ("search_volume", "cpc", "competition", "keyword_difficulty", "main_intent"):
            if cur[f] is None and rec.get(f) is not None:
                cur[f] = rec[f]

    for res in raw.get("related_keywords") or []:
        for it in res.get("items") or []:
            add(_labs_record(it.get("keyword_data") or {}), "related")
            for rk in it.get("related_keywords") or []:
                add({"keyword": rk}, "related")

    for name, src in (("keyword_suggestions", "suggestions"), ("keyword_ideas", "ideas")):
        for res in raw.get(name) or []:
            for it in res.get("items") or []:
                add(_labs_record(it), src)

    for kw, results in (raw.get("expansion") or {}).items():
        for res in results:
            for it in res.get("items") or []:
                add(_labs_record(it), "expansion")

    for res in raw.get("serp") or []:
        for it in res.get("items") or []:
            if it.get("type") == "people_also_ask":
                for q in it.get("items") or []:
                    add({"keyword": q.get("title")}, "paa")
            elif it.get("type") == "related_searches":
                for s in it.get("items") or []:
                    add({"keyword": s if isinstance(s, str) else s.get("title")}, "serp_related")

    for res in raw.get("autocomplete") or []:
        for it in res.get("items") or []:
            add({"keyword": it.get("suggestion")}, "autocomplete")

    return store


# --------------------------------------------------------------------------- #
# Analyse déterministe
# --------------------------------------------------------------------------- #
def classify(rec: dict) -> None:
    n = rec["norm"]
    rec["is_question"] = rec["keyword"].strip().endswith("?") or any(
        n.startswith(q + " ") or (q in ("est ce", "faut il", "peut on") and contains_phrase(n, q))
        for q in QUESTION_WORDS)
    rec["modifiers"] = sorted(cat for cat, words in MODIFIERS.items()
                              if any(contains_phrase(n, w) for w in words))
    if not rec["main_intent"]:
        if rec["modifiers"]:
            rec["main_intent"] = rec["modifiers"][0] + " (règle)"
        elif rec["is_question"]:
            rec["main_intent"] = "informationnel (règle)"


def build_facets(records: list[dict], seed: str, min_size: int = 2) -> dict[str, list[dict]]:
    """
    Regroupe chaque mot-clé sous le token « discriminant » (hors mots du seed)
    le plus fréquent dans le corpus. Méthode gloutonne, stable et reproductible.
    """
    seed_stems = {light_stem(t) for t in tokens(seed)}
    stems_of = {r["norm"]: [s for s in dict.fromkeys(light_stem(t) for t in tokens(r["keyword"]))
                            if s not in seed_stems] for r in records}
    df = Counter(s for stems in stems_of.values() for s in stems)
    surface: dict[str, Counter] = defaultdict(Counter)  # racine -> formes réelles
    for r in records:
        for t in tokens(r["keyword"]):
            surface[light_stem(t)][t] += 1

    facets: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        stems = stems_of[r["norm"]]
        if not stems:
            facets["(cœur : mot-clé seul)"].append(r)
            continue
        best = max(stems, key=lambda s: (df[s], s))  # tie-break alphabétique => déterministe
        facets[surface[best].most_common(1)[0][0]].append(r)

    out, divers = {}, []
    for name, items in facets.items():
        if len(items) >= min_size or name.startswith("("):
            out[name] = items
        else:
            divers.extend(items)
    if divers:
        out["(divers)"] = divers
    for items in out.values():
        items.sort(key=lambda r: (-(r["search_volume"] or 0), r["norm"]))
    for name, items in out.items():
        for r in items:
            r["facet"] = name
    return dict(sorted(out.items(), key=lambda kv: -sum(r["search_volume"] or 0 for r in kv[1])))


def lexical_field(records: list[dict], seed: str, top: int = 60) -> dict[str, list]:
    seed_tok = set(tokens(seed))
    uni, bi = Counter(), Counter()
    for r in records:
        w = max(1, r["search_volume"] or 1) ** 0.5  # pondération douce par le volume
        toks = tokens(r["keyword"])
        for t in set(toks) - seed_tok:
            uni[t] += w
        for a, b in set(zip(toks, toks[1:])):
            if not ({a, b} <= seed_tok):
                bi[f"{a} {b}"] += w
    return {"unigrams": [(t, round(s, 1)) for t, s in uni.most_common(top)],
            "bigrams": [(t, round(s, 1)) for t, s in bi.most_common(top)]}


# --------------------------------------------------------------------------- #
# Exports
# --------------------------------------------------------------------------- #
FIELDS = ["keyword", "facet", "search_volume", "cpc", "competition", "keyword_difficulty",
          "main_intent", "is_question", "modifiers", "sources"]


def export(out_dir: Path, seed: str, raw: dict, records: list[dict], facets: dict,
           lex: dict, cost: float) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "raw.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1))

    with open(out_dir / "keywords.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, delimiter=";")
        w.writeheader()
        for r in records:
            w.writerow({k: (", ".join(sorted(r[k])) if isinstance(r[k], (set, list)) else r[k])
                        for k in FIELDS})

    serial = [{k: (sorted(r[k]) if isinstance(r[k], set) else r[k]) for k in FIELDS}
              for r in records]
    (out_dir / "analysis.json").write_text(json.dumps({
        "seed": seed, "total_keywords": len(records), "api_cost_usd": round(cost, 4),
        "facets": {n: [r["keyword"] for r in items] for n, items in facets.items()},
        "lexical_field": lex, "keywords": serial}, ensure_ascii=False, indent=1))

    vol = lambda r: r["search_volume"] or 0  # noqa: E731
    fmt = lambda n: f"{n:,}".replace(",", "\u202f")  # noqa: E731
    L = [f"# Vue 360° : « {seed} »", "",
         f"- Mots-clés uniques : **{len(records)}**",
         f"- Volume cumulé : **{fmt(sum(vol(r) for r in records))}** recherches/mois",
         f"- Facettes thématiques : **{len(facets)}**",
         f"- Coût API : {cost:.4f} $", ""]

    src = Counter(s for r in records for s in r["sources"])
    L += ["## Sources", "", *(f"- {s} : {n}" for s, n in src.most_common()), ""]

    intents = Counter((r["main_intent"] or "inconnu").replace(" (règle)", "") for r in records)
    L += ["## Intentions de recherche", "", *(f"- {i} : {n}" for i, n in intents.most_common()), ""]

    L += ["## Champ lexical (termes associés pondérés)", "",
          ", ".join(t for t, _ in lex["unigrams"][:40]), "",
          "**Expressions :** " + ", ".join(t for t, _ in lex["bigrams"][:30]), ""]

    questions = sorted((r for r in records if r["is_question"]), key=lambda r: -vol(r))
    L += [f"## Questions des internautes ({len(questions)})", "",
          *(f"- {r['keyword']}" + (f" — {vol(r)}" if vol(r) else "") for r in questions[:50]), ""]

    L += ["## Facettes thématiques", ""]
    for name, items in facets.items():
        L += [f"### {name} — {len(items)} mots-clés, {fmt(sum(vol(r) for r in items))} rech./mois",
              "",
              "| Mot-clé | Volume | KD | CPC | Intention |", "|---|---:|---:|---:|---|"]
        for r in items[:25]:
            L.append(f"| {r['keyword']} | {r['search_volume'] or ''} | "
                     f"{r['keyword_difficulty'] or ''} | {r['cpc'] or ''} | {r['main_intent'] or ''} |")
        if len(items) > 25:
            L.append(f"| … +{len(items) - 25} autres (voir keywords.csv) | | | | |")
        L.append("")
    (out_dir / "report.md").write_text("\n".join(L), encoding="utf-8")


# --------------------------------------------------------------------------- #
# Google Cloud Storage
# --------------------------------------------------------------------------- #
CONTENT_TYPES = {".json": "application/json", ".csv": "text/csv; charset=utf-8",
                 ".md": "text/markdown; charset=utf-8"}


def gcs_client(project: str | None):
    """
    Client GCS avec les identifiants Google par défaut. S'il n'y en a pas (ex. session cloud
    où un proxy ajoute lui-même l'en-tête Authorization), on passe en mode anonyme.
    """
    from google.auth.exceptions import DefaultCredentialsError
    from google.cloud import storage
    try:
        return storage.Client(project=project)
    except DefaultCredentialsError:
        from google.auth.credentials import AnonymousCredentials
        print("  (pas d'identifiants Google locaux : authentification déléguée au proxy)",
              file=sys.stderr)
        return storage.Client(project=project, credentials=AnonymousCredentials())


class GCSStore:
    """Envoie les fichiers d'une exécution dans gs://<bucket>/<prefix>/<mot-cle>/<horodatage>/."""

    def __init__(self, bucket: str, prefix: str, slug: str, run_id: str, project: str | None):
        try:
            from google.cloud import storage
        except ImportError:
            sys.exit("Stockage GCS demandé : installez la librairie avec "
                     "`pip install google-cloud-storage`.")
        bucket = bucket.removeprefix("gs://").strip("/")
        self.bucket = gcs_client(project).bucket(bucket)
        self.base = "/".join(x for x in (prefix.strip("/"), slug, run_id) if x)
        self.uri = f"gs://{bucket}/{self.base}/"

    def upload_text(self, name: str, text: str | bytes) -> str:
        data = text.encode("utf-8") if isinstance(text, str) else text
        blob = self.bucket.blob(f"{self.base}/{name}")
        blob.upload_from_string(data,
                                content_type=CONTENT_TYPES.get(Path(name).suffix, "text/plain"))
        print(f"  ☁ {self.uri}{name}", file=sys.stderr)
        return self.uri + name

    def upload_dir(self, folder: Path) -> None:
        for f in sorted(folder.iterdir()):
            if f.is_file():
                self.upload_text(f.name, f.read_bytes())


def read_raw(path: str, project: str | None) -> dict:
    """Lit un raw.json local ou gs://bucket/chemin/raw.json."""
    if not path.startswith("gs://"):
        return json.loads(Path(path).read_text())
    try:
        from google.cloud import storage
    except ImportError:
        sys.exit("Lecture gs:// : installez `pip install google-cloud-storage`.")
    bucket, _, name = path.removeprefix("gs://").partition("/")
    return json.loads(gcs_client(project).bucket(bucket).blob(name).download_as_text())


# --------------------------------------------------------------------------- #
def main() -> None:
    p = argparse.ArgumentParser(description="Vue 360° d'un mot-clé via DataForSEO")
    p.add_argument("keyword", help="mot-clé de départ")
    p.add_argument("--location", type=int, default=2250, help="location_code (2250 = France)")
    p.add_argument("--lang", default="fr", help="language_code (fr, en, …)")
    p.add_argument("--ville", type=int, help="lieu des résultats Google et des suggestions (défaut : le pays)")
    p.add_argument("--secteur", default="Droit", help="secteur d'activité, pour classer l'analyse")
    p.add_argument("--depth", type=int, default=2, choices=range(0, 5),
                   help="profondeur du graphe related_keywords (0-4, coût croissant)")
    p.add_argument("--limit", type=int, default=500, help="résultats max par endpoint Labs")
    p.add_argument("--expand", type=int, default=0,
                   help="relancer keyword_suggestions sur les N meilleurs mots-clés")
    p.add_argument("--min-volume", type=int, default=0,
                   help="ignorer les mots-clés avec un volume connu inférieur")
    p.add_argument("--out", default="resultats", help="dossier de sortie")
    p.add_argument("--from-raw",
                   help="retraiter un raw.json existant (chemin local ou gs://…) sans appeler l'API")
    p.add_argument("--gcs-bucket", default=os.getenv("GCS_BUCKET", DEFAULT_GCS_BUCKET),
                   help=f"bucket Google Cloud Storage (défaut : {DEFAULT_GCS_BUCKET}, ou env GCS_BUCKET)")
    p.add_argument("--no-gcs", action="store_true",
                   help="ne rien envoyer dans le bucket (résultats en local uniquement)")
    p.add_argument("--gcs-prefix", default=os.getenv("GCS_PREFIX", "keyword_360"),
                   help="dossier racine dans le bucket (défaut : keyword_360)")
    p.add_argument("--gcp-project", default=os.getenv("GOOGLE_CLOUD_PROJECT", DEFAULT_GCP_PROJECT),
                   help=f"projet Google Cloud (défaut : {DEFAULT_GCP_PROJECT})")
    p.add_argument("--run-id", help="horodatage imposé (AAAAMMJJ-HHMMSS) ; défaut : maintenant, en UTC")
    a = p.parse_args()

    seed = a.keyword.strip()
    slug = slug_of(seed)
    run_id = a.run_id or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
        sys.exit("--run-id : lettres, chiffres, - et _ uniquement")
    out_dir = Path(a.out) / slug / run_id
    cost = 0.0

    # Connexion au bucket AVANT de payer des appels API : on échoue tôt si l'accès est refusé.
    gcs = GCSStore(a.gcs_bucket, a.gcs_prefix, slug, run_id, a.gcp_project) if a.gcs_bucket and not a.no_gcs else None

    if a.from_raw:
        raw = read_raw(a.from_raw, a.gcp_project)
    else:
        login, pwd = os.getenv("DATAFORSEO_LOGIN"), os.getenv("DATAFORSEO_PASSWORD")
        if not (login and pwd):
            sys.exit("Définissez DATAFORSEO_LOGIN et DATAFORSEO_PASSWORD.")
        verifier_labs(a.location, a.lang)
        api = DataForSEO(login, pwd)
        print(f"→ Collecte pour « {seed} »", file=sys.stderr)
        raw = collect(api, seed, a.location, a.lang, a.depth, a.limit, a.expand, a.ville)
        cost = api.total_cost
        raw["run"] = {"run_id": run_id, "collected_at": datetime.now(timezone.utc).isoformat(),
                      "secteur": a.secteur, "depth": a.depth, "limit": a.limit, "expand": a.expand,
                      "api_cost_usd": round(cost, 4)}
        # Les réponses brutes (payantes) partent dans le bucket tout de suite.
        if gcs:
            gcs.upload_text("raw.json", json.dumps(raw, ensure_ascii=False, indent=1))

    records = list(extract(raw).values())
    if a.min_volume:
        records = [r for r in records
                   if r["search_volume"] is None or r["search_volume"] >= a.min_volume]
    for r in records:
        classify(r)
    facets = build_facets(records, seed)
    lex = lexical_field(records, seed)
    records.sort(key=lambda r: (r["facet"] or "", -(r["search_volume"] or 0), r["norm"]))

    export(out_dir, seed, raw, records, facets, lex, cost)
    if gcs:
        gcs.upload_dir(out_dir)
    print(f"\n✔ {len(records)} mots-clés, {len(facets)} facettes → {out_dir}/", file=sys.stderr)
    if gcs:
        print(f"  ☁ copie dans {gcs.uri}", file=sys.stderr)
    print(f"  report.md · keywords.csv · analysis.json · raw.json  (coût {cost:.4f} $)",
          file=sys.stderr)


if __name__ == "__main__":
    main()
