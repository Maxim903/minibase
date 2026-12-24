"""
bq_utils.py — Chargement générique NDJSON (GCS) -> BigQuery, sans doublons.

Un schéma de tables est décrit en Python ; build_load_sql() produit un script SQL qui :
  1. crée le dataset et les tables s'ils n'existent pas (partition par jour de `collected_at`) ;
  2. charge les fichiers NDJSON de GCS dans des tables temporaires (LOAD DATA) ;
  3. dans une transaction, supprime les lignes des exécutions concernées puis insère les nouvelles ;
  4. renvoie le nombre de lignes par table pour ces exécutions.
run_sql() l'exécute avec google-cloud-bigquery.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

Column = tuple[str, str, str]  # (nom, type BigQuery, description)


def sql_str(s: str) -> str:
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def bq_ts(value: str | None) -> str | None:
    """Horodatage ISO -> format accepté par le chargement JSON de BigQuery (UTC)."""
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f+00:00")


def to_int(v):
    return None if v is None or v == "" else int(round(float(v)))


def to_float(v):
    return None if v is None or v == "" else float(v)


def check_columns(tables: dict[str, dict], rows: dict[str, list[dict]]) -> None:
    for table, items in rows.items():
        expected = [c for c, _, _ in tables[table]["columns"]]
        for r in items:
            if list(r) != expected:
                raise AssertionError(f"{table} : colonnes {list(r)} ≠ schéma {expected}")


def to_ndjson(items: list[dict]) -> bytes:
    return ("\n".join(json.dumps(r, ensure_ascii=False) for r in items) + "\n").encode("utf-8")


def build_load_sql(project: str, dataset: str, location: str, dataset_description: str,
                   tables: dict[str, dict], key_column: str, keys: list[str],
                   uris: dict[str, list[str]], generator: str, partition: str = "collected_at") -> str:
    """
    tables : {nom: {"description": str, "columns": [Column], "cluster": [str]}}
    Chaque table doit avoir la colonne `partition` (TIMESTAMP, `collected_at` par défaut) et `key_column`.
    uris   : {nom: [gs://…ndjson]} ; une table sans fichier est seulement vidée pour ces clés.
    """
    ds = f"`{project}.{dataset}`"
    out = [f"-- Généré par {generator} le {datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} UTC",
           f"-- {key_column} : {', '.join(keys)}", "",
           f"CREATE SCHEMA IF NOT EXISTS {ds}",
           f"  OPTIONS (location = {sql_str(location)}, description = {sql_str(dataset_description)});",
           ""]
    for name, t in tables.items():
        cols = ",\n".join(f"  {c} {typ} OPTIONS (description = {sql_str(d)})"
                          for c, typ, d in t["columns"])
        out += [f"CREATE TABLE IF NOT EXISTS {ds}.{name} (\n{cols}\n)",
                f"PARTITION BY DATE({partition})",
                f"CLUSTER BY {', '.join(t['cluster'])}",
                f"OPTIONS (description = {sql_str(t['description'])});"]
        # Colonnes apparues après la création de la table : les anciennes lignes restent vides.
        out += [f"ALTER TABLE {ds}.{name} ADD COLUMN IF NOT EXISTS {c} {typ} OPTIONS (description = {sql_str(d)});"
                for c, typ, d in t["columns"] if c in t.get("added", ())] + [""]

    for name, t in tables.items():
        if not uris.get(name):
            continue
        cols = ", ".join(f"{c} {typ}" for c, typ, _ in t["columns"])
        uri_list = ", ".join(sql_str(u) for u in uris[name])
        out += [f"LOAD DATA INTO TEMP TABLE _stg_{name} ({cols})",
                f"  FROM FILES (format = 'JSON', uris = [{uri_list}]);", ""]

    key_list = ", ".join(sql_str(k) for k in keys)
    out += ["BEGIN TRANSACTION;"]
    for name, t in tables.items():
        cols = ", ".join(c for c, _, _ in t["columns"])
        out.append(f"DELETE FROM {ds}.{name} WHERE {key_column} IN ({key_list});")
        if uris.get(name):
            out.append(f"INSERT INTO {ds}.{name} ({cols}) SELECT {cols} FROM _stg_{name};")
    out += ["COMMIT TRANSACTION;", ""]

    counts = "\nUNION ALL ".join(
        f"SELECT {sql_str(n)} AS table_name, COUNT(*) AS rows_for_these_runs "
        f"FROM {ds}.{n} WHERE {key_column} IN ({key_list})" for n in tables)
    out += [counts + ";", ""]
    return "\n".join(out)


def run_sql(sql: str, project: str, location: str) -> list[tuple[str, int]]:
    """Exécute le script et renvoie le comptage final (table, lignes)."""
    try:
        from google.cloud import bigquery
    except ImportError:
        raise SystemExit("Exécution BigQuery : installez `pip install google-cloud-bigquery` "
                         "(ou utilisez --sql-only et lancez le SQL dans la console).")
    client = bigquery.Client(project=project, location=location)
    job = client.query(sql)
    job.result()
    # Le comptage est la dernière instruction SELECT du script.
    last = next(j for j in client.list_jobs(parent_job=job.job_id)
                if getattr(j, "statement_type", None) == "SELECT")
    return [(row.table_name, row.rows_for_these_runs) for row in last.result()]
