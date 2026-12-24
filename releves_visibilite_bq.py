#!/usr/bin/env python3
"""
releves_visibilite_bq.py — Charge les relevés de visibilité (releves_visibilite.py) dans BigQuery.

Entrée : <etude>/<passage>, <etude> (tous ses passages terminés) ou --all.
Sortie : jeu de données `vantedge_etudes`, dans l'UE.

  etudes       une étude : offre, lieu, appareils, période couverte
  requetes     une recherche d'une étude, avec son domaine et son thème
  releves      un appel à l'API : date, appareil, identifiant de tâche, présence de l'IA, fichier brut
  resultats    un site affiché par Google
  reponses_ia  une réponse de l'IA (aperçu ou Mode IA)
  sources_ia   une source citée par l'IA
  sites        un site et sa famille : table entretenue par l'équipe, jamais écrasée

Vues : visibilite_familles, presence_ia, citations, ecart_citation.

Recharger un passage remplace ses propres lignes et ne touche pas aux autres passages. Les sites
nouveaux sont ajoutés à `sites` avec une famille proposée ; verifie_le reste vide jusqu'à relecture.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from bq_utils import bq_ts, build_load_sql, check_columns, run_sql, sql_str, to_float, to_int, to_ndjson
from keyword_360 import DEFAULT_GCP_PROJECT, gcs_client
from progress import progress, track
from releves_visibilite import (DEFAULT_BUCKET, DEFAULT_LOCATION, DEFAULT_OUT, DEFAULT_PREFIX, ID_RE, TYPES, ai_answer,
                                build_jobs, releve_le, releve_ok, serp_rows)
from univers_mots_cles import Store, log

DEFAULT_DATASET = "vantedge_etudes"
DATASET_DESCRIPTION = "Études Vantedge : visibilité sur Google et dans les réponses de l'IA (DataForSEO)"

ETUDE = [("etude_id", "STRING", "Identifiant de l'étude"),
         ("creee_le", "TIMESTAMP", "Création de l'étude (UTC) : la liste de recherches est figée à cette date")]
RELEVE = [("releve_id", "STRING", "Identifiant du relevé : étude/passage/type/recherche_appareil"),
          ("passage_id", "STRING", "Passage : étude/AAAAMMJJ-HHMMSS"),
          ("releve_le", "TIMESTAMP", "Date et heure de consultation de Google (UTC)")]

TABLES_ETUDE: dict[str, dict] = {
    "etudes": {"description": "Une ligne par étude", "cluster": ["etude_id"], "columns": ETUDE + [
        ("client_no", "STRING", "Numéro de client (jamais de nom)"),
        ("offre", "STRING", "synthese, etude, diagnostic ou suivi"),
        ("domaine", "STRING", "Domaine au sein du secteur"),
        ("location_code", "INT64", "Lieu des relevés (code DataForSEO)"),
        ("langue", "STRING", "Langue"),
        ("appareils", "ARRAY<STRING>", "Appareils simulés"),
        ("profondeur", "INT64", "Nombre de résultats Google demandés"),
        ("nb_requetes", "INT64", "Nombre de recherches"),
        ("secteur", "STRING", "Secteur d'activité (vide = Droit)")],
        "added": ["secteur"]},
    "requetes": {"description": "Une ligne par recherche d'une étude", "cluster": ["etude_id", "requete_id"],
                 "columns": ETUDE + [
        ("requete_id", "STRING", "Identifiant de la recherche, identique d'une étude à l'autre"),
        ("ordre", "INT64", "Position dans la liste de l'étude"),
        ("texte", "STRING", "Texte exact de la recherche"),
        ("domaine", "STRING", "Domaine juridique"), ("theme", "STRING", "Thème"),
        ("sous_theme", "STRING", "Sous-thème"),
        ("validee_le", "DATE", "Date de validation du thème par un juriste (vide = non validé)")]},
}
TABLES_RELEVE: dict[str, dict] = {
    "releves": {"description": "Une ligne par appel à l'API", "cluster": ["passage_id", "requete_id"],
                "columns": RELEVE + [
        ("etude_id", "STRING", "Étude"), ("phase", "STRING", "avant, apres, ou vide"),
        ("requete_id", "STRING", "Recherche"), ("location_code", "INT64", "Lieu demandé"),
        ("langue", "STRING", "Langue demandée"), ("appareil", "STRING", "ordinateur ou mobile"),
        ("type_releve", "STRING", "google ou mode_ia"),
        ("task_id", "STRING", "Identifiant de la tâche DataForSEO"),
        ("statut_code", "INT64", "Code renvoyé par DataForSEO"),
        ("valable", "BOOL", "Faux si l'appel a échoué : à exclure des calculs"),
        ("ia_presente", "BOOL", "Une réponse de l'IA s'affiche (vide si le relevé n'est pas valable)"),
        ("cout", "FLOAT64", "Coût (USD)"), ("chemin_json", "STRING", "Réponse brute complète")]},
    "resultats": {"description": "Une ligne par site affiché dans Google", "cluster": ["passage_id", "site"],
                  "columns": RELEVE + [
        ("type", "STRING", "organic, featured_snippet, local_pack ou people_also_ask"),
        ("rank_group", "INT64", "Rang parmi les résultats du même type"),
        ("rank_absolute", "INT64", "Rang dans la page"),
        ("site", "STRING", "Domaine, sans www"), ("url", "STRING", "Adresse"), ("titre", "STRING", "Titre"),
        ("question", "STRING", "Question associée (people_also_ask)")]},
    "reponses_ia": {"description": "Une ligne par réponse de l'IA", "cluster": ["passage_id"], "columns": RELEVE + [
        ("origine", "STRING", "apercu ou mode_ia"), ("texte", "STRING", "Texte complet de la réponse"),
        ("nb_sources", "INT64", "Nombre de sources citées")]},
    "sources_ia": {"description": "Une ligne par source citée par l'IA", "cluster": ["passage_id", "site"],
                   "columns": RELEVE + [
        ("origine", "STRING", "apercu ou mode_ia"), ("ordre", "INT64", "Ordre de citation"),
        ("site", "STRING", "Domaine, sans www"), ("url", "STRING", "Adresse"), ("titre", "STRING", "Titre")]},
}

# Familles proposées à l'ajout d'un site ; une personne les confirme (verifie_le) ou les corrige.
ANNUAIRES = ("avocat.fr", "pagesjaunes.fr", "justifit.fr", "alexia.fr")
PUBLICS = ("service-public.fr", "justice.fr", "conseil-etat.fr", "courdecassation.fr", "defenseurdesdroits.fr")


def famille_sql(col: str = "site") -> str:
    def dans(sites) -> str:
        return " OR ".join(f"{col} = {sql_str(s)} OR ENDS_WITH({col}, {sql_str('.' + s)})" for s in sites)
    return (f"CASE WHEN {col} = 'gouv.fr' OR ENDS_WITH({col}, '.gouv.fr') OR REGEXP_CONTAINS({col}, r'(^|\.)(gov|gob|gouv|govt|admin)(\.[a-z]{{2}})?$') OR {dans(PUBLICS)} THEN 'site public' "
            f"WHEN {dans(ANNUAIRES)} THEN 'annuaire' WHEN REGEXP_CONTAINS({col}, r'avocat') THEN 'cabinet' END")


def sites_sql(ds: str, passages: list[str]) -> str:
    keys = ", ".join(sql_str(p) for p in passages)
    return f"""CREATE TABLE IF NOT EXISTS {ds}.sites (
  site STRING NOT NULL OPTIONS (description = 'Domaine, sans www'),
  famille STRING OPTIONS (description = 'cabinet, professionnel, annuaire, site public, média ou autre'),
  nom STRING, ville STRING,
  verifie_le DATE OPTIONS (description = 'Date de vérification humaine (vide = famille seulement proposée)'))
OPTIONS (description = 'Famille de chaque site, entretenue par l\\'équipe : le chargement ajoute, il ne modifie jamais');
MERGE {ds}.sites t
USING (SELECT site FROM {ds}.resultats WHERE passage_id IN ({keys}) AND site IS NOT NULL
       UNION DISTINCT SELECT site FROM {ds}.sources_ia WHERE passage_id IN ({keys})) s
ON t.site = s.site
WHEN NOT MATCHED THEN INSERT (site, famille) VALUES (s.site, {famille_sql('s.site')});"""


# Vues : seuls les relevés valables comptent. {ds} = jeu de données.
VIEWS = {
    "visibilite_familles": ("Part des dix premiers résultats naturels tenue par chaque famille de sites", """
SELECT v.etude_id, v.passage_id, v.phase, v.appareil, COALESCE(s.famille, 'à classer') AS famille,
       COUNT(*) AS resultats, COUNT(DISTINCT r.site) AS sites, COUNT(DISTINCT v.requete_id) AS recherches,
       COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY v.passage_id, v.appareil) AS part,
       COUNTIF(s.verifie_le IS NULL) AS resultats_famille_non_verifiee
FROM {ds}.resultats r
JOIN {ds}.releves v USING (releve_id)
LEFT JOIN {ds}.sites s ON s.site = r.site
WHERE v.valable AND r.type = 'organic' AND r.rank_group <= 10
GROUP BY v.etude_id, v.passage_id, v.phase, v.appareil, famille"""),
    "presence_ia": ("Par recherche : nombre de relevés où une réponse de l'IA s'affiche", """
SELECT v.etude_id, v.phase, v.requete_id, ANY_VALUE(q.texte) AS texte, ANY_VALUE(q.theme) AS theme,
       IF(v.type_releve = 'google', 'apercu', 'mode_ia') AS origine, v.appareil,
       COUNT(DISTINCT v.passage_id) AS passages, COUNT(*) AS releves, COUNTIF(v.ia_presente) AS avec_ia,
       COUNTIF(v.ia_presente) / COUNT(*) AS frequence
FROM {ds}.releves v
LEFT JOIN {ds}.requetes q ON q.etude_id = v.etude_id AND q.requete_id = v.requete_id
WHERE v.valable
GROUP BY v.etude_id, v.phase, v.requete_id, origine, v.appareil"""),
    "citations": ("Par recherche et par site : « cité dans 2 relevés sur 3 »", """
WITH totaux AS (
  SELECT etude_id, phase, requete_id, type_releve, appareil, COUNT(*) AS releves
  FROM {ds}.releves WHERE valable GROUP BY 1, 2, 3, 4, 5),
cites AS (
  SELECT v.etude_id, v.phase, v.requete_id, v.type_releve, v.appareil, c.site,
         COUNT(DISTINCT c.releve_id) AS cite_dans, MIN(c.ordre) AS meilleur_ordre
  FROM {ds}.sources_ia c JOIN {ds}.releves v USING (releve_id)
  WHERE v.valable GROUP BY 1, 2, 3, 4, 5, 6)
SELECT c.etude_id, c.phase, c.requete_id, q.texte, q.theme, IF(c.type_releve = 'google', 'apercu', 'mode_ia') AS origine,
       c.appareil, c.site, COALESCE(s.famille, 'à classer') AS famille, c.cite_dans, t.releves, c.meilleur_ordre,
       FORMAT('cité dans %d relevé%s sur %d', c.cite_dans, IF(c.cite_dans > 1, 's', ''), t.releves) AS libelle
FROM cites c
JOIN totaux t ON t.etude_id = c.etude_id AND t.requete_id = c.requete_id AND t.type_releve = c.type_releve
  AND t.appareil = c.appareil AND IFNULL(t.phase, '') = IFNULL(c.phase, '')
LEFT JOIN {ds}.requetes q ON q.etude_id = c.etude_id AND q.requete_id = c.requete_id
LEFT JOIN {ds}.sites s ON s.site = c.site"""),
    "ecart_citation": ("Sites bien classés mais non cités par l'aperçu IA, et l'inverse (relevés où l'aperçu s'affiche)", """
WITH base AS (
  SELECT releve_id, etude_id, phase, appareil, requete_id FROM {ds}.releves
  WHERE valable AND type_releve = 'google' AND ia_presente),
classes AS (
  SELECT releve_id, site, MIN(rank_group) AS rang FROM {ds}.resultats
  WHERE type = 'organic' AND rank_group <= 10 AND site IS NOT NULL GROUP BY 1, 2),
cites AS (SELECT releve_id, site, MIN(ordre) AS ordre FROM {ds}.sources_ia WHERE origine = 'apercu' GROUP BY 1, 2),
paires AS (
  SELECT releve_id, site, k.rang, c.ordre FROM classes k FULL OUTER JOIN cites c USING (releve_id, site))
SELECT b.etude_id, b.phase, b.appareil, p.site, COALESCE(ANY_VALUE(s.famille), 'à classer') AS famille,
       COUNTIF(p.rang IS NOT NULL AND p.ordre IS NOT NULL) AS classe_et_cite,
       COUNTIF(p.ordre IS NULL) AS classe_non_cite, COUNTIF(p.rang IS NULL) AS cite_non_classe,
       COUNT(DISTINCT b.requete_id) AS recherches, AVG(p.rang) AS rang_moyen
FROM paires p JOIN base b USING (releve_id)
LEFT JOIN {ds}.sites s ON s.site = p.site
GROUP BY b.etude_id, b.phase, b.appareil, p.site"""),
}


def views_sql(ds: str) -> str:
    return "\n".join(f"CREATE OR REPLACE VIEW {ds}.{name} OPTIONS (description = {sql_str(desc)}) AS"
                     f"{sql.replace('{ds}', ds)};" for name, (desc, sql) in VIEWS.items())


# --------------------------------------------------------------------------- #
# Lignes
# --------------------------------------------------------------------------- #
def etude_rows(etude: dict) -> dict[str, list[dict]]:
    base = {"etude_id": etude["etude_id"], "creee_le": bq_ts(etude["creee_le"])}
    return {"etudes": [{**base, **{k: etude[k] for k in ("client_no", "offre", "domaine", "location_code", "langue",
                                                         "appareils", "profondeur")},
                        "nb_requetes": len(etude["requetes"]), "secteur": etude.get("secteur") or "Droit"}],
            "requetes": [{**base, **{k: r[k] for k in ("requete_id", "ordre", "texte", "domaine", "theme",
                                                       "sous_theme", "validee_le")}} for r in etude["requetes"]]}


def passage_rows(store: Store, etude: dict, manifest: dict) -> dict[str, list[dict]]:
    rows: dict[str, list[dict]] = {t: [] for t in TABLES_RELEVE}
    passage_id = f"{etude['etude_id']}/{manifest['passage']}"
    jobs = build_jobs(etude)
    for typ, name in track([(t, n) for t in TYPES for n in jobs[t]], f"Lecture des relevés {passage_id}"):
        doc = store.read(f"{typ}/{name}.json")
        if not doc:
            continue
        rid, appareil = name.split("_")
        ok = releve_ok(doc)
        ia = ai_answer(doc) if ok else None
        base = {"releve_id": f"{passage_id}/{typ}/{name}", "passage_id": passage_id, "releve_le": bq_ts(releve_le(doc))}
        rows["releves"].append({
            **base, "etude_id": etude["etude_id"],
            "phase": manifest["phase"] if manifest.get("phase") in ("avant", "apres") else None,
            "requete_id": rid, "location_code": etude["location_code"], "langue": etude["langue"],
            "appareil": appareil, "type_releve": typ, "task_id": doc.get("task_id"),
            "statut_code": to_int(doc.get("status_code")), "valable": ok, "ia_presente": bool(ia) if ok else None,
            "cout": to_float(doc.get("cost")), "chemin_json": f"{store.uri}{typ}/{name}.json"})
        if ok and typ == "google":
            rows["resultats"] += [{**base, **r, "rank_group": to_int(r["rank_group"]),
                                   "rank_absolute": to_int(r["rank_absolute"])} for r in serp_rows(doc)]
        if ia:
            origine = "apercu" if typ == "google" else "mode_ia"
            rows["reponses_ia"].append({**base, "origine": origine, "texte": ia["texte"],
                                        "nb_sources": len(ia["sources"])})
            rows["sources_ia"] += [{**base, "origine": origine, **s} for s in ia["sources"]]
    return rows


# --------------------------------------------------------------------------- #
def list_passages(client, bucket: str, prefix: str, etude: str = "") -> list[str]:
    root = prefix.strip("/") + "/"
    rx = re.compile(rf"{re.escape(root)}([^/]+/[^/]+)/manifest\.json")
    return sorted(m[1] for b in client.list_blobs(bucket, prefix=root + (f"{etude}/" if etude else ""))
                  if (m := rx.fullmatch(b.name)))


def main() -> None:
    p = argparse.ArgumentParser(description="Charge les relevés de visibilité dans BigQuery")
    p.add_argument("cibles", nargs="*", help="<etude>/<passage>, ou <etude> pour tous ses passages")
    p.add_argument("--all", action="store_true", help="tous les passages terminés de toutes les études")
    p.add_argument("--project", default=os.getenv("GOOGLE_CLOUD_PROJECT", DEFAULT_GCP_PROJECT))
    p.add_argument("--dataset", default=os.getenv("VANTEDGE_DATASET") or DEFAULT_DATASET)
    p.add_argument("--bq-location", default=os.getenv("VANTEDGE_LOCATION") or DEFAULT_LOCATION)
    p.add_argument("--bucket", default=os.getenv("VANTEDGE_BUCKET") or DEFAULT_BUCKET)
    p.add_argument("--prefix", default=DEFAULT_PREFIX)
    p.add_argument("--out", default=DEFAULT_OUT, help="cache local des fichiers lus")
    p.add_argument("--sql-only", action="store_true", help="préparer les NDJSON et afficher le SQL sans l'exécuter")
    a = p.parse_args()
    if not a.cibles and not a.all:
        p.error("indiquez une étude, un passage, ou --all")

    bucket_name = a.bucket.removeprefix("gs://").strip("/")
    client = gcs_client(a.project)
    cibles = list_passages(client, bucket_name, a.prefix) if a.all else []
    for c in a.cibles:
        etude, _, passage = c.strip("/").partition("/")
        if not ID_RE.fullmatch(etude) or passage and not re.fullmatch(r"\d{8}-\d{6}", passage):
            p.error(f"cible invalide : {c}")
        cibles += [f"{etude}/{passage}"] if passage else list_passages(client, bucket_name, a.prefix, etude)

    bucket, prefix = client.bucket(bucket_name), a.prefix.strip("/")
    uris: dict[str, list[str]] = {t: [] for t in (*TABLES_ETUDE, *TABLES_RELEVE)}
    etudes: dict[str, dict] = {}
    passages: list[str] = []

    def deposit(store: Store, tables: dict, rows: dict) -> None:
        check_columns(tables, rows)
        for table, items in rows.items():
            if items:
                uris[table].append(store.upload(f"bq/{table}.ndjson", to_ndjson(items), "application/x-ndjson"))

    for c in dict.fromkeys(cibles):
        etude_id, passage = c.split("/")
        store = Store(Path(a.out) / etude_id, passage, bucket, f"{prefix}/{etude_id}")
        manifest = store.read("manifest.json")
        if not manifest or not manifest.get("finished_at"):
            log(f"  ✗ {c} : passage absent ou inachevé (terminez-le avec --etude {etude_id} --passage {passage})")
            continue
        if etude_id not in etudes:
            root = Store(Path(a.out), etude_id, bucket, prefix)
            etudes[etude_id] = root.read("etude.json")
            deposit(root, TABLES_ETUDE, etude_rows(etudes[etude_id]))
        rows = passage_rows(store, etudes[etude_id], manifest)
        deposit(store, TABLES_RELEVE, rows)
        passages.append(c)
        log(f"  ☁ {c} : " + ", ".join(f"{t} {len(r)}" for t, r in rows.items()))
    if not passages:
        sys.exit("Aucun passage chargeable.")

    ds = f"`{a.project}.{a.dataset}`"
    common = (a.project, a.dataset, a.bq_location, DATASET_DESCRIPTION)
    gen = "releves_visibilite_bq.py"
    scripts = [build_load_sql(*common, TABLES_ETUDE, "etude_id", list(etudes), uris, gen, partition="creee_le"),
               build_load_sql(*common, TABLES_RELEVE, "passage_id", passages, uris, gen, partition="releve_le")]
    suite = sites_sql(ds, passages) + "\n" + views_sql(ds)
    if a.sql_only:
        print("\n".join([*scripts, suite]))
        return
    progress("Chargement dans BigQuery", force=True)
    counts = [c for sql in scripts for c in run_sql(sql, a.project, a.bq_location)]
    from google.cloud import bigquery
    bigquery.Client(project=a.project, location=a.bq_location).query(suite).result()
    log(f"\n✔ {len(passages)} passage(s) chargé(s) dans {a.project}.{a.dataset}")
    for table, n in counts:
        log(f"  {table:<20} {n:>8} lignes")


if __name__ == "__main__":
    main()
