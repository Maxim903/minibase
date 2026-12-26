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

# Famille A : univers de mots-clés (`univers_mots_cles.py`)

Construit l'univers de mots-clés à partir des notions **actives** du référentiel `referentiel.notions`,
saisi dans la console (onglet *Notions*) ; la colonne `requete`, si renseignée, remplace le libellé envoyé à DataForSEO
(collectes 1 à 5 du document « Données DataForSEO à collecter »).

| # | Collecte | Endpoint | Mode |
|---|---|---|---|
| A1 | Formulations de chaque notion | Labs : Keyword Suggestions, Related Keywords, Keyword Ideas | live, 1 tâche par endpoint et par notion |
| A2 | Suggestions de recherche | SERP : Google Autocomplete | file standard (0,0006 $/tâche) |
| A4 | Volumes, CPC, 12 mois | Keywords Data : Google Ads Search Volume | file standard, 1 000 mots-clés/tâche (0,06 $) |
| A3 | Intention de recherche | Labs : Search Intent | live, 1 000 mots-clés/tâche |
| A5 | Historique mensuel | Labs : Historical Keyword Data | live, 700 mots-clés/tâche |
| A6 | Volumes par département et grande ville | Keywords Data : Google Ads Search Volume | file standard, 1 tâche par zone (0,06 $) |

A1 et A2 forment l'univers dédoublonné ; A4 (le moins cher par mot-clé) le couvre en entier ; A3 et A5
ne portent que sur les mots-clés dont le volume atteint `--min-volume` (10 par défaut).
A6 mesure les `--geo-top` mots-clés retenus les plus recherchés (1 000 par défaut) dans chaque zone de
`referentiel.zones_dataforseo` : `--geo departements` (96 départements, ≈ 5,8 $) ou
`--geo departements_villes` (+ 39 villes de plus de 100 000 habitants, ≈ 8,1 $). Défaut en ligne de
commande : `--geo aucune` ; la console propose `departements_villes`. Seul Google Ads donne des volumes
infranationaux : les endpoints Labs (A1, A3, A5) ne connaissent que la France entière.

```bash
python3 univers_mots_cles.py --max-notions 300 --dry-run
```

```bash
python3 univers_mots_cles.py --max-notions 300 --max-cost 25
```

- **Sélection des notions** : `--max-notions N`, `--match 'licenciement|rupture'`, `--notion-ids id1,id2`,
  ou `--notions-csv fichier.csv` (colonnes `id_notion`, `libelle_notion`) au lieu de la table BigQuery.
  Le libellé est nettoyé avant envoi (« Faute inexcusable de l'employeur (recours) » → « faute inexcusable de l'employeur »).
- **Budget** : `--dry-run` affiche l'estimation ; `--max-cost` (25 $ par défaut) bloque toute étape qui ferait dépasser le plafond.
- **Tout est conservé** : chaque réponse brute est écrite dans `gs://minibase/univers_mots_cles/<run_id>/{a1..a6}/` (et en local).
- **Reprise** : `--run-id <run_id>` reprend une collecte interrompue sans repayer, tâches en file comprises.
- Autres options : `--limit` (100), `--related-depth` (1), `--ads-locations 2250,1006094` (plusieurs zones), `--live`, `--steps a1,a2`.

## Chargement dans BigQuery (`univers_mots_cles_bq.py`)

```bash
python3 univers_mots_cles_bq.py gs://minibase/univers_mots_cles/20261206-101500
```

```bash
python3 univers_mots_cles_bq.py --all
```

Accepte un dossier de collecte GCS, un dossier local ou un simple `run_id` ; `--all` charge toutes les
collectes terminées du bucket. `--sql-only` prépare les NDJSON et affiche le SQL sans l'exécuter.
Options : `--dataset`, `--project`, `--location`, `--bucket`, `--prefix`.

### Tables (`test-barometre-juridique.univers_mots_cles`)

| Table | Grain | Contenu |
|---|---|---|
| `runs` | collecte | paramètres, nombres, coût par étape |
| `notions` | notion | mot-clé envoyé, nb de mots-clés, nb de liens forts, **volume de la demande** (liens forts) |
| `keywords` | mot-clé | univers fusionné : volume et CPC Google Ads, difficulté, intention, sources, notions, `in_scope` |
| `keyword_notions` | mot-clé × notion × source | `contains_seed` = lien fort (le mot-clé contient les termes de la notion) |
| `autocomplete` | suggestion | A2, rang et pertinence |
| `search_intent` | mot-clé | A3, probabilité et intentions secondaires |
| `ads_volumes` | mot-clé × zone | A4 (France) et A6 (départements, villes), CPC, enchères, 12 derniers mois |
| `historical_volumes` | mot-clé × mois | A5, série mensuelle (depuis mi-2020 environ) |

Toutes les tables portent `run_id` et `collected_at` (partition par jour) : chaque collecte s'ajoute aux
précédentes, recharger une collecte ne crée pas de doublons.

Les liens venant de *Keyword Ideas* sont souvent larges (« arrêt maladie » pour « faute inexcusable ») :
filtrer sur `contains_seed` pour mesurer la demande propre à une notion.

La vue `volumes_territoires` (recréée à chaque chargement) donne, par mot-clé, le volume estimé de chaque
département, tribunal judiciaire, conseil de prud'hommes, cour d'appel, tribunal administratif, cour
administrative d'appel et grande ville. Pour les juridictions, le volume de chaque département est réparti
entre les ressorts au prorata de la population des communes rattachées (vue
`referentiel.parts_departement_juridiction`) ; les grandes villes sont des mesures directes, déjà
comprises dans leur département : ne pas les additionner.

# Référentiels territoriaux (`referentiels_territoires.py`)

Construit et charge dans `test-barometre-juridique.referentiel` :

| Objet | Contenu | Source |
|---|---|---|
| `communes` | 34 969 communes : population, département, région ; TJ, tribunal de proximité, CPH, cour d'appel ; TA, CAA | geo.api.gouv.fr ; ministère de la Justice (data.gouv.fr, « compétences territoriales », dernier fichier) ; code de justice administrative R221-3 et R221-7 |
| `zones_dataforseo` | zones Google Ads interrogées par A6 : 96 départements et 39 villes de plus de 100 000 habitants (`actif`) | DataForSEO, `keywords_data/google_ads/locations` (gratuit) |
| `parts_departement_juridiction` (vue) | part de la population de chaque département dans chaque ressort | `communes` |

```bash
python3 referentiels_territoires.py --check
```

```bash
python3 referentiels_territoires.py --load
```

Contrôles avant tout chargement : couverture des communes, cohérence du fichier ministériel (il a déjà été
publié avec des lignes mélangées : au-delà de 3 % de communes hors du département de leur tribunal, rien
n'est chargé), un TJ par cour d'appel, rattachement des zones Google. Les ressorts administratifs sont
comparés à l'annuaire service-public ; la table légale prévaut (l'annuaire rattache l'Indre, le Gers, les
Hautes-Pyrénées et le Vaucluse selon la région). Paris, Lyon et Marseille sont regroupés à partir de leurs
arrondissements. Outre-mer : Google traite les DOM comme des pays, ils n'ont donc pas de zone A6.

# radar — Les marchés où la demande existe déjà

`radar.py` part des chiffres et non d'un mot : DataForSEO Labs (`top_searches`) liste les recherches les plus demandées d'un pays,
filtrées par prix du clic (3 $), concurrence publicitaire (40 sur 100) et volume (200 à 10 000 recherches par mois : au-delà, surtout des marques). Environ 0,13 $ pour 1 000 recherches.

```bash
python3 radar.py --dry-run                # coût maximal, gratuit
python3 radar.py --max-cost 0.5 --load    # recherche et chargement dans BigQuery
```

Tables `univers_mots_cles.radar_runs` et `univers_mots_cles.radar`, créées à la première recherche. L'onglet « Radar » de la console les
réunit avec les collectes existantes, regroupe les recherches par marché et note chaque marché sur 100 (`console/lib/radar.js`).

`radar_sites.py` liste ensuite les sites présents dans Google sur les recherches d'un marché (annonces, boutiques, trafic estimé), pour
environ 0,05 $ par marché. Tables `radar_sites_runs` et `radar_sites` ; le type de site est déduit à la lecture (`console/lib/sites.js`).

```bash
python3 radar_sites.py --marche "Travaux" --recherches "serrurier ; plombier" --dry-run
```

`radar_offres.py` étudie ensuite des sites précis : mots-clés avec position, présentation de l'offre et prix écrits sur leurs pages, pour
environ 0,03 $ par site. Tables `radar_offres`, `radar_offres_mots`, `radar_offres_prix`. Les ventes affichées dans l'onglet sont des hypothèses.

```bash
python3 radar_offres.py --sites "axonaut.com ; obat.fr" --dry-run
```

# mots_client — Les mots des internautes, par pays et par thème

Trouve comment les internautes d'un pays nomment un problème dont ils ignorent le terme professionnel, sans référentiel de départ :

1. les termes professionnels du thème sont cherchés dans Google ;
2. DataForSEO Labs donne toutes les autres recherches qui mènent aux mêmes pages ;
3. une IA (via DataForSEO) et l'équipe proposent des expressions, que Google complète ;
4. Google Ads donne les volumes ; une proposition de l'IA sans volume est abandonnée ;
5. une expression est gardée si elle est dite comme les internautes parlent (première personne, mot familier, question) et mène à une
   page étudiée ; à défaut de page connue, au moins 3 des 10 premières pages de Google doivent porter sur le thème.

```bash
python3 mots_client.py --theme licenciement --dry-run            # coût maximal, gratuit
python3 mots_client.py --theme licenciement --max-cost 1 --load  # collecte et chargement dans BigQuery
```

Tables `univers_mots_cles.mots_client_runs` et `univers_mots_cles.mots_client`, créées à la première collecte. Le rapport du
thème lit la dernière collecte. Le terme professionnel associé à chaque expression est à valider par un spécialiste.

# Relevés de visibilité Vantedge (`releves_visibilite.py`)

Relève, pour une liste figée de recherches et un lieu, **qui apparaît sur Google et qui l'IA cite** :
résultats naturels, cabinets locaux, questions associées, aperçus IA, Mode IA et sources citées.

- **Étude** : recherches, lieu et appareils, figés à la création. **Passage** : une vague datée de toute l'étude.
  Une réponse de l'IA varie d'un jour à l'autre : prévoir trois passages à des dates différentes.
- Un passage n'en écrase jamais un autre. Les réponses brutes sont dans
  `gs://minibase-eu/vantedge_etudes/<etude>/<passage>/`.

## Mise en service (une fois)

Bucket dans l'UE, distinct de `minibase` (États-Unis) : BigQuery exige que fichiers et tables soient au même endroit,
et l'emplacement ne se change plus ensuite. Pour Paris, remplacer `eu` par `europe-west9` et définir
`VANTEDGE_LOCATION=europe-west9`.

```bash
gcloud storage buckets create gs://minibase-eu --project=test-barometre-juridique --location=eu --uniform-bucket-level-access
```

Donner au compte de service des collectes (celui du secret `GCP_SA_KEY` de GitHub) les droits sur ce bucket :

```bash
gcloud storage buckets add-iam-policy-binding gs://minibase-eu --member=serviceAccount:console-collectes@test-barometre-juridique.iam.gserviceaccount.com --role=roles/storage.objectUser
```

Autre nom de bucket : variable `VANTEDGE_BUCKET` (en local, ou variable de dépôt GitHub).

## Utilisation

```bash
python3 releves_visibilite.py --etude travail-lyon --location 1006410 --domaine "droit du travail" --requetes-csv requetes.csv --dry-run
```

Sans `--dry-run`, la même commande crée l'étude et fait le premier passage. Pour les suivants :

```bash
python3 releves_visibilite.py --etude travail-lyon
```

```bash
python3 releves_visibilite_bq.py travail-lyon
```

- **Recherches** : `--requetes-csv` (colonne `texte`, et au choix `domaine`, `theme`, `sous_theme`, `validee_le`),
  `--requetes "recherche | thème ; autre recherche"`, ou `--collecte <run_id> --filtre 'licenciement|rupture' --top 100` pour reprendre les
  recherches les plus demandées d'une collecte famille A.
- **Coût** : au plus 0,48 $ environ par passage pour 100 recherches sur ordinateur et mobile. `--max-cost` (5 $) bloque
  avant toute dépense. `--passage <AAAAMMJJ-HHMMSS>` termine un passage interrompu sans repayer.
- **Avant/après** : `--phase avant` puis `--phase apres` sur la même étude.

## Tables (`test-barometre-juridique.vantedge_etudes`, UE)

| Objet | Grain |
|---|---|
| `etudes`, `requetes` | étude ; recherche d'une étude |
| `releves` | appel à l'API : date, appareil, tâche DataForSEO, présence de l'IA, fichier brut |
| `resultats` | site affiché par Google |
| `reponses_ia`, `sources_ia` | réponse de l'IA ; source citée |
| `sites` | site et sa famille, entretenue par l'équipe |
| `visibilite_familles` (vue) | part des dix premiers résultats par famille de sites |
| `presence_ia` (vue) | fréquence d'affichage de l'IA par recherche |
| `citations` (vue) | « cité dans 2 relevés sur 3 », par recherche et par site |
| `ecart_citation` (vue) | sites bien classés mais non cités, et l'inverse |

Les nouveaux sites entrent dans `sites` avec une famille seulement **proposée** (`verifie_le` vide). À confirmer ou
corriger à la main ; le chargement ne modifie jamais une ligne existante :

Le plus simple : onglet *Visibilité* de la console, panneau « Classer les sites ». En SQL :

```sql
UPDATE `test-barometre-juridique.vantedge_etudes.sites`
SET famille = 'média', verifie_le = CURRENT_DATE() WHERE site = 'exemple.fr';
```

Tests (fausse API, aucun appel payant) : `python3 -m unittest discover tests`

# Console web (`console/`)

Interface hébergée sur Vercel pour lancer les actions ci-dessus (analyse d'un mot-clé, estimation et
collecte de la famille A, rechargements BigQuery) et suivre leur exécution en direct. Les scripts
tournent sur GitHub Actions (`.github/workflows/console.yml`, via `run_action.py`).
Mise en service et sécurité : voir [`console/README.md`](console/README.md).
