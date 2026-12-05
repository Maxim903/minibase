# keyword_360 — Vue 360° d'un mot-clé avec DataForSEO

Script Python (bibliothèque standard uniquement, aucune dépendance) qui part d'**un seul mot-clé**
et cartographie tout son champ lexical.

## Installation

```bash
export DATAFORSEO_LOGIN="votre_login"
export DATAFORSEO_PASSWORD="votre_mot_de_passe_api"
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
| `--from-raw` | — | retraite un `raw.json` déjà téléchargé, sans appel API (et sans frais) |

## Sources interrogées

1. `dataforseo_labs/google/related_keywords` : recherches associées, en graphe
2. `dataforseo_labs/google/keyword_suggestions` : longue traîne contenant le mot-clé
3. `dataforseo_labs/google/keyword_ideas` : mots-clés proches sans forcément contenir le mot-clé
4. `serp/google/organic` : « Autres questions posées » et « Recherches associées »
5. `serp/google/autocomplete` : suggestions de Google Suggest

## Résultats (`resultats/<mot-cle>/`)

- `report.md` : synthèse (intentions, champ lexical, questions, facettes thématiques)
- `keywords.csv` : tous les mots-clés (séparateur `;`, s'ouvre directement dans Excel)
- `analysis.json` : la même chose en JSON
- `raw.json` : les réponses brutes de l'API, pour retraiter sans payer à nouveau
