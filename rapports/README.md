# Rapports de veille (Word et PDF)

Un rapport par **thème** (le licenciement, l'accident du travail…), fabriqué avec les données déjà
collectées : aucun appel payant. Même plan pour tous les thèmes, pour pouvoir les comparer.

## Depuis la console

Onglet **Rapports** › « Rapport sur un thème » : taper le thème, lancer, puis télécharger le Word ou le PDF.
« Modèle vierge » donne la même structure avec tous les champs à remplir.

## Ce qui est automatique, ce qui ne l'est pas

| Partie | Source |
|---|---|
| Demande, saison, scénarios, sous-thèmes, hausses | `univers_mots_cles` (famille A) |
| Territoires | `volumes_territoires` |
| Sites classés et cités, réponses de l'IA | `vantedge_etudes`, étude la plus récente contenant des recherches du thème |
| Droit positif, commentaires, verdicts sur l'IA, actualité, plan d'action | `contenus/<theme>.js`, **rédigé et sourcé par une personne** |

Sans fichier dans `contenus/`, le rapport est un brouillon : le droit reste entre crochets et les
réponses de l'IA sont listées « À vérifier ». Rien n'est inventé.

## Secteurs et pays

`secteurs.json` donne à chaque secteur son vocabulaire : référence de contrôle (« droit positif », « référentiel médical »…),
destinataires, relecteur, règles de communication, sous-thèmes. Un secteur absent du fichier emploie le profil commun `_autre`.
Le rapport ne lit que les collectes et les études du secteur et du pays demandés. Hors du français, les sous-thèmes sont
les mots les plus cherchés avec le thème. Le texte du rapport reste en français, signé Vantedge Legal Intelligence.

## Ajouter ou mettre à jour un thème

1. `themes.json` (facultatif) : nom, mots recherchés, sous-thèmes (expressions régulières, sans accents,
   la première qui correspond l'emporte).
2. `contenus/<theme>.js` : copier `licenciement.js`. Lire chaque texte à la source. Dater `verifieLe` ;
   `secteur` et `pays` y sont facultatifs (par défaut : `droit`, 2250). Après `valableJusquau`, le rapport affiche une alerte « à revérifier ».

## Règles de calcul (`calculer()` dans `rapport_theme.py`)

- Variantes comptées une fois : même historique sur 24 mois et, sous 100 recherches par mois, mêmes mots.
- Écartés des totaux et signalés : volume au moins triplé en un an, 1 000 recherches par mois ou plus et 1 % du thème.
- Périmètre constant : seules les formulations présentes sur toute la période (5 ans si possible) sont comparées.
- Un saut de 80 % ou plus en un mois est signalé et les années touchées ne sont pas comparées.
- Il faut au moins 10 formulations avec un historique, sinon le rapport n'est pas fabriqué.

## En local

```
npm ci --prefix rapports          # et LibreOffice, poppler-utils, polices Caladea et Carlito
python3 rapport_theme.py --theme licenciement --local     # fichiers dans resultats/rapports/
python3 -m unittest tests.test_rapport
```
