# keyword_360 — Vue 360° d'un mot-clé avec DataForSEO

Script Python (bibliothèque standard uniquement, aucune dépendance) qui part d'**un seul mot-clé**
et cartographie tout son champ lexical.

## Installation

```bash
pip install -r requirements.txt   # seulement utile pour le stockage Google Cloud
export DATAFORSEO_LOGIN="votre_login"
export DATAFORSEO_PASSWORD="votre_mot_de_passe_api"
```

## Stockage dans un bucket Google Cloud Storage

```bash
gcloud auth application-default login          # ou : export GOOGLE_APPLICATION_CREDENTIALS=cle.json
python3 keyword_360.py "chaussures de running"
```

Par défaut : projet **test-barometre-juridique**, bucket **minibase** (multi-région US).
`--no-gcs` pour rester en local, `--gcs-bucket` / `--gcp-project` pour changer de cible.

Chaque exécution est rangée dans un dossier horodaté (rien n'est écrasé) :

```
gs://minibase/keyword_360/chaussures-de-running/20261205-143000/
    raw.json  analysis.json  keywords.csv  report.md
```

- La connexion au bucket est vérifiée **avant** les appels DataForSEO (pas de dépense si l'accès échoue).
- `raw.json` est envoyé **dès la fin de la collecte**, avant l'analyse : les données payées sont à l'abri.
- Retraiter une collecte stockée sans repayer :
  `python3 keyword_360.py "chaussures de running" --from-raw gs://minibase/keyword_360/chaussures-de-running/20261205-143000/raw.json`
- Variables d'environnement possibles à la place des options : `GCS_BUCKET`, `GCS_PREFIX`, `GOOGLE_CLOUD_PROJECT`.
- Droits nécessaires pour le compte utilisé : rôle **Storage Object User** (ou Creator + Viewer) sur le bucket.

## Chargement dans BigQuery (`keyword_360_bq.py`)

```bash
pip install -r requirements.txt
python3 keyword_360_bq.py gs://minibase/keyword_360/avocat-droit-du-travail/20261205-190602/
```

```bash
python3 keyword_360_bq.py --all
```

Charge une ou plusieurs exécutions (dossier GCS ou local) dans le dataset **`test-barometre-juridique.keyword_360`**
(multi-région US, comme le bucket). Dataset et tables sont créés au premier lancement.

| Table | Grain | Contenu |
|---|---|---|
| `runs` | 1 ligne / exécution | mot-clé, paramètres, coût API, totaux, dossier GCS |
| `keywords` | 1 ligne / mot-clé | volume, CPC, concurrence, KD, intention (en français) + origine (`dataforseo` / `regle`), question, modificateurs, sources, facette |
| `facets` | 1 ligne / facette | rang, nb de mots-clés, volume cumulé, mot-clé principal |
| `lexical_terms` | 1 ligne / terme | unigrammes et bigrammes du champ lexical, poids, rang |
| `serp_results` | 1 ligne / résultat | SERP Google du mot-clé : résultats organiques et pack local (domaine, titre, URL, note) |

- Toutes les tables partagent `run_key` (`<mot-cle>/<horodatage>`), `seed` et `collected_at`. Elles sont
  partitionnées par jour de collecte et clusterisées par `seed`.
- Les lignes sont d'abord écrites en NDJSON dans `gs://minibase/keyword_360/<mot-cle>/<horodatage>/bq/`, puis
  chargées (`LOAD DATA`) et insérées dans une transaction qui supprime d'abord les lignes du même run :
  **recharger une exécution ne crée jamais de doublons**.
- `--sql-only` prépare les NDJSON et affiche le SQL sans l'exécuter (à coller dans la console BigQuery).
- Options : `--dataset`, `--project`, `--location`, `--bucket`, `--prefix` (ou `BQ_DATASET`, `BQ_LOCATION`…).
- Droits : *BigQuery Data Editor* + *BigQuery Job User* sur le projet, lecture/écriture sur le bucket.

Exemple : les facettes les plus recherchées de la dernière exécution d'un mot-clé

```sql
SELECT facet, keyword_count, total_search_volume, top_keyword
FROM `test-barometre-juridique.keyword_360.facets`
WHERE run_key = (SELECT run_key FROM `test-barometre-juridique.keyword_360.runs`
                 WHERE seed = 'avocat droit du travail' ORDER BY collected_at DESC LIMIT 1)
ORDER BY facet_rank;
```

## Utilisation

```bash
python3 keyword_360.py "chaussures de running"
```

```bash
python3 keyword_360.py "crédit immobilier" --depth 3 --expand 10 --min-volume 20
```

| Option | Défaut | Rôle |
|---|---|---|
| `--location` | 2250 (France) | `location_code` DataForSEO (2056 Belgique, 2756 Suisse, 2124 Canada…) |
| `--lang` | fr | `language_code` |
| `--depth` | 2 | profondeur du graphe *related_keywords* (0-4). Plus c'est profond, plus c'est large et cher |
| `--limit` | 500 | résultats max par endpoint Labs |
| `--expand` | 0 | relance *keyword_suggestions* sur les N mots-clés les plus recherchés (2e niveau) |
| `--min-volume` | 0 | écarte les mots-clés dont le volume connu est inférieur |
| `--from-raw` | — | retraite un `raw.json` déjà téléchargé (local ou `gs://…`), sans appel API ni frais |
| `--gcs-bucket` | minibase | bucket où stocker les résultats |
| `--no-gcs` | — | désactive l'envoi au bucket |
| `--gcs-prefix` | keyword_360 | dossier racine dans le bucket |
| `--gcp-project` | test-barometre-juridique | projet Google Cloud |

## Sources interrogées

1. `dataforseo_labs/google/related_keywords` : recherches associées, en graphe
2. `dataforseo_labs/google/keyword_suggestions` : longue traîne contenant le mot-clé
3. `dataforseo_labs/google/keyword_ideas` : mots-clés proches sans forcément contenir le mot-clé
4. `serp/google/organic` : « Autres questions posées » et « Recherches associées »
5. `serp/google/autocomplete` : suggestions de Google Suggest

## Résultats (`resultats/<mot-cle>/<horodatage>/`, et dans le bucket si activé)

- `report.md` : synthèse (intentions, champ lexical, questions, facettes thématiques)
- `keywords.csv` : tous les mots-clés (séparateur `;`, s'ouvre directement dans Excel)
- `analysis.json` : la même chose en JSON
- `raw.json` : les réponses brutes de l'API, pour retraiter sans payer à nouveau
