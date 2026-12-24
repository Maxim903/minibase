# Console des collectes (Vercel + GitHub Actions)

Interface web, protégée par mot de passe, pour lancer les scripts du dépôt et suivre leur exécution.

```
Navigateur ──► Vercel (console/)  ──API GitHub──►  GitHub Actions (.github/workflows/console.yml)
                 mot de passe,                        run_action.py → keyword_360.py, univers_mots_cles.py…
                 formulaires, registre                → GCS (bucket minibase) → BigQuery
```

Vercel ne peut pas exécuter les collectes lui-même : ses fonctions s'arrêtent au bout de quelques
minutes, alors qu'une collecte de la famille A peut durer plus d'une heure. La console déclenche donc
le workflow `console` de GitHub Actions (jusqu'à 6 h par exécution) et affiche son avancement.

## Actions disponibles

Définies dans `console/actions.json` (source unique : formulaires, validation côté console et côté
`run_action.py`). Ajouter une action = l'ajouter dans ce fichier et dans `plan()` de `run_action.py`.

| Action | Scripts lancés |
|---|---|
| Mot-clé 360° : analyser un mot-clé | `keyword_360.py`, puis `keyword_360_bq.py` |
| Mot-clé 360° : recharger dans BigQuery | `keyword_360_bq.py` |
| Famille A : estimer le coût | `univers_mots_cles.py --dry-run` |
| Famille A : lancer / reprendre la collecte | `univers_mots_cles.py`, puis `univers_mots_cles_bq.py` |
| Famille A : recharger dans BigQuery | `univers_mots_cles_bq.py` |
| Vantedge : estimer un passage | `releves_visibilite.py --dry-run` |
| Vantedge : lancer / reprendre un passage | `releves_visibilite.py`, puis `releves_visibilite_bq.py` |
| Vantedge : recharger dans BigQuery | `releves_visibilite_bq.py` |
| Rapports : rapport sur un thème, modèle vierge | `rapport_theme.py` (onglet « Rapports », voir `rapports/README.md`) |
| Référentiels : pays et villes DataForSEO | `lieux.py --load` (onglet « Pays et villes ») |
| Référentiels : référentiels territoriaux | `referentiels_territoires.py` (`verifier`, `charger` ou `inspecter`) |

Le résumé de chaque exécution (paramètres, coût, rapport) est sur la page GitHub de l'exécution, et
les fichiers produits y sont téléchargeables 30 jours.

## Mise en service

### 1. GitHub

1. Le fichier `.github/workflows/console.yml` doit être présent **sur la branche par défaut** du dépôt :
   GitHub refuse de lancer un workflow qui n'y figure pas.
2. Secrets du dépôt (*Settings › Secrets and variables › Actions*) :
   - `DATAFORSEO_LOGIN`, `DATAFORSEO_PASSWORD`
   - `GCP_SA_KEY` : clé JSON d'un compte de service Google Cloud du projet `test-barometre-juridique`,
     avec les rôles *Storage Object User* sur le bucket `minibase`, *BigQuery Data Editor* et
     *BigQuery Job User* sur le projet.
3. Jeton pour la console : *Settings › Developer settings › Fine-grained tokens*, limité au dépôt
   `minibase`, permission **Actions : Read and write** (Metadata : read est ajouté d'office).

### 2. Vercel

1. *Add New › Project*, importer le dépôt, **Root Directory : `console`**, Framework : *Other*.
2. Variables d'environnement :

| Variable | Valeur |
|---|---|
| `ADMIN_PASSWORD` | mot de passe de la console |
| `SESSION_SECRET` | 32 caractères aléatoires ou plus (`openssl rand -hex 32`) |
| `GITHUB_TOKEN` | le jeton fine-grained ci-dessus |
| `GITHUB_REPO` | `Maxim903/minibase` |
| `GITHUB_REF` | branche dont le code est exécuté (ex. `claude/optimistic-einstein-jdh4ru`) |
| `GITHUB_WORKFLOW` | facultatif, `console.yml` par défaut |
| `GCP_SA_KEY` | tableau de bord : clé JSON d'un compte de service **en lecture**, encodée en base64 (voir ci-dessous) |
| `BQ_LOCATION` | facultatif, `US` par défaut (région des datasets) |

3. Déployer.

### 3. Tableau de bord (lecture BigQuery)

L'onglet *Tableau de bord* interroge directement BigQuery (datasets `keyword_360` et `univers_mots_cles`,
résultats mis en cache une minute). Il utilise un compte de service distinct, en lecture seule :

```bash
gcloud iam service-accounts create console-lecture --project=test-barometre-juridique --display-name="Console : lecture BigQuery"
gcloud projects add-iam-policy-binding test-barometre-juridique --member=serviceAccount:console-lecture@test-barometre-juridique.iam.gserviceaccount.com --role=roles/bigquery.dataViewer
gcloud projects add-iam-policy-binding test-barometre-juridique --member=serviceAccount:console-lecture@test-barometre-juridique.iam.gserviceaccount.com --role=roles/bigquery.jobUser
gcloud iam service-accounts keys create cle-lecture.json --iam-account=console-lecture@test-barometre-juridique.iam.gserviceaccount.com
base64 -w0 cle-lecture.json; echo
rm cle-lecture.json
```

Coller la ligne base64 dans la variable Vercel `GCP_SA_KEY` (cocher *Sensitive*), puis redéployer.

La section *Contenu des données* (inventaire des datasets, du bucket et comparaison exécution par exécution,
cache de 5 minutes) lit aussi le bucket : donner au même compte la lecture seule sur `gs://minibase` :

```bash
gcloud storage buckets add-iam-policy-binding gs://minibase --member=serviceAccount:console-lecture@test-barometre-juridique.iam.gserviceaccount.com --role=roles/storage.objectViewer
```

Variable facultative : `GCS_BUCKET` (défaut `minibase`).

L'onglet *Données* présente le contenu d'une analyse mot-clé 360° ou d'une collecte famille A
(chiffres clés, intentions, facettes, notions, évolution mensuelle, mots-clés filtrables). La vue
*Territoires et juridictions* lit `univers_mots_cles.volumes_territoires` pour une collecte avec l'étape A6 :
classement des départements, TJ, prud'hommes, cours d'appel, TA, CAA ou grandes villes, en recherches/mois
ou pour 1 000 habitants, puis les 10 mots-clés les plus recherchés du territoire choisi avec leur indice de
spécificité (100 = même poids qu'en France). La vue s'appuie sur les tables `referentiel` : le compte
`console-lecture` doit pouvoir les lire (c'est déjà le cas s'il a l'accès au projet ou au dataset). Il utilise
le même compte `console-lecture`, sans droit supplémentaire ; l'identifiant de l'exécution choisie
est passé à BigQuery comme paramètre de requête.

### Barre d'avancement

Pendant une exécution, les scripts signalent leur avancement (lignes `##progress`, module `progress.py`) :
`run_action.py` dépose le dernier état toutes les 4 s dans `gs://minibase/_console/progress/<id GitHub>.json`,
la console le lit à chaque actualisation du registre (toutes les 5 s) et le fichier est supprimé à la fin.
Aucun droit supplémentaire : le compte GitHub Actions écrit déjà dans le bucket, `console-lecture` le lit.

L'onglet *Visibilité* présente une étude Vantedge (`vantedge_etudes`, UE) : part de chaque famille de sites
dans les dix premiers résultats Google et dans les sources de l'IA, réponse de l'IA et résultats de chaque recherche,
écart entre classement et citations. Tous les passages de l'étude sont cumulés. La région vient de
`VANTEDGE_LOCATION` (`EU` par défaut), le dataset de `VANTEDGE_DATASET` (`vantedge_etudes` par défaut).
« Classer les sites » enregistre la famille dès qu'elle est choisie (« Annuler » revient en arrière) ; l'onglet écrit la famille et la date de vérification dans la table `sites` ; ce droit se donne
une fois, sur cette seule table (requête à exécuter dans BigQuery, région UE) :

```sql
GRANT `roles/bigquery.dataEditor` ON TABLE `test-barometre-juridique.vantedge_etudes.sites`
TO "serviceAccount:console-lecture@test-barometre-juridique.iam.gserviceaccount.com";
```

### 4. Référentiel des notions (onglet *Notions*)

La table `test-barometre-juridique.referentiel.notions` est la liste de référence des collectes famille A :
`univers_mots_cles.py` ne collecte que ses notions **actives**, et envoie à DataForSEO la colonne `requete`
si elle est renseignée, sinon le libellé sans parenthèses (10 mots et 80 caractères au plus).
L'onglet *Notions* permet d'ajouter (une à une ou en lot), modifier, activer, désactiver et supprimer des notions,
et affiche tout le contenu de la table avec la dernière demande mesurée pour chaque notion.
L'identifiant (`id_notion`) est dérivé du libellé à la création et ne change plus.

La console écrit dans ce seul dataset : le compte `console-lecture` y a le rôle d'éditeur, et rien de plus.

```sql
CREATE SCHEMA `test-barometre-juridique.referentiel` OPTIONS(location='US');
CREATE TABLE `test-barometre-juridique.referentiel.notions` (
  id_notion STRING NOT NULL, libelle_notion STRING NOT NULL, requete STRING, secteur STRING, categorie STRING, description STRING,
  actif BOOL DEFAULT TRUE NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP() NOT NULL, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP() NOT NULL);
GRANT `roles/bigquery.dataEditor` ON SCHEMA `test-barometre-juridique.referentiel`
  TO "serviceAccount:console-lecture@test-barometre-juridique.iam.gserviceaccount.com";
```

Base créée avant l'ajout du secteur : ajouter les colonnes **avant** de mettre la console à jour, sinon les onglets
*Notions*, *Données* et *Visibilité* s'arrêtent sur une erreur. Les anciennes lignes sont lues comme « Droit ».

```sql
ALTER TABLE `test-barometre-juridique.referentiel.notions` ADD COLUMN IF NOT EXISTS secteur STRING;
ALTER TABLE `test-barometre-juridique.univers_mots_cles.runs` ADD COLUMN IF NOT EXISTS secteur STRING;
ALTER TABLE `test-barometre-juridique.keyword_360.runs` ADD COLUMN IF NOT EXISTS secteur STRING,
  ADD COLUMN IF NOT EXISTS serp_location_code INT64;
-- Dataset en Europe : à lancer à part.
ALTER TABLE `test-barometre-juridique.vantedge_etudes.etudes` ADD COLUMN IF NOT EXISTS secteur STRING;
```

Pour les collectes et les relevés, le chargement suivant dans BigQuery ajoute aussi ces colonnes.

L'ancienne taxonomie (`taximonie_juridique.notions_juridiques`) reste utilisable en ligne de commande avec
`--notions-bq`. Variable facultative : `NOTIONS_DATASET` (défaut `referentiel`).

Pour une protection supplémentaire, activer aussi *Deployment Protection* dans Vercel.

### 5. Secteur, pays, ville et langue

**Secteur.** Chaque notion, collecte, étude et rapport porte un secteur. Vide = Droit (tout ce qui existait avant).
La famille A ne collecte que les notions du secteur choisi. Les noms proposés sont dans `SECTEURS` (`public/app.js`) et
`rapports/secteurs.json` ; tout autre nom est accepté.

**Pays et villes.** `lieux.py --load` lit les listes DataForSEO (appels gratuits) et les écrit dans
`referentiel.lieux_dataforseo` et dans `gs://minibase/referentiels/lieux/` (un fichier par pays, lu par `/api/rapports?lieux=FR`).
L'offre gratuite de Vercel refuse plus de 12 fonctions dans `api/` : ajouter les nouvelles lectures à une fonction existante.
À relancer une ou deux fois par an. Les codes postaux ne sont pas repris.

| Collecte | Pays | Ville |
|---|---|---|
| Mot-clé 360° | 94 pays (base de mots-clés Labs) | résultats Google et suggestions |
| Famille A | les mêmes 94 pays | volumes Google Ads, en plus du pays (0,06 $ par ville et par millier de mots-clés) |
| Relevés de visibilité | 240 pays et territoires (absents chez Google : Biélorussie, Syrie, Soudan, Soudan du Sud, Saint-Barthélemy) | toutes celles que Google accepte |

L'étape A6 (départements et juridictions) n'existe que pour la France ; ailleurs elle est ignorée. Un pays ou une langue
sans base de mots-clés est refusé avant toute dépense. Les facettes et l'intention par mots de l'analyse 360° reposent sur
des listes françaises et anglaises : elles sont moins fines dans les autres langues.

### 6. Guide d'utilisation (onglet *Guide*)

Texte dans `public/guide.html`, explication de chaque champ dans `AIDE_CHAMPS` (`public/guide.js`). Les noms, coûts et valeurs
de départ viennent de `actions.json`. `tests/test_guide.py` échoue si un champ ou un onglet n'est pas expliqué.
Comme les autres fichiers de `public/`, le texte est lisible sans mot de passe : n'y mettre aucune donnée confidentielle.

## Sécurité

- Session par cookie signé (HMAC), `HttpOnly`, `Secure`, `SameSite=Strict`, valable 12 h.
- Les requêtes qui lancent une action doivent être en JSON : un formulaire d'un autre site ne peut pas en déclencher.
- Les paramètres sont validés deux fois (console, puis `run_action.py`) avec les règles de `actions.json`,
  et les scripts sont lancés sans shell : aucun paramètre ne peut injecter de commande.
- Les identifiants DataForSEO et Google Cloud restent dans les secrets GitHub ; Vercel ne connaît que le jeton GitHub.

## Développement local

```bash
cd console
```

```bash
ADMIN_PASSWORD=test SESSION_SECRET=$(openssl rand -hex 32) GITHUB_TOKEN=… GITHUB_REPO=Maxim903/minibase GITHUB_REF=claude/optimistic-einstein-jdh4ru node dev-server.mjs
```

Puis ouvrir http://localhost:3000. `GITHUB_API` permet de viser une API GitHub simulée pour les tests.

Pour vérifier une action sans rien exécuter (depuis la racine du dépôt) :

```bash
RUNNER_PRINT_ONLY=1 python3 run_action.py famille_a_collecte '{"max_notions": 300}'
```
