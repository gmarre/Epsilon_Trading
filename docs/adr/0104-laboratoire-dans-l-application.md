# 0104 — Le laboratoire dans l'application

- Statut : Proposée (écrans faits sur fixtures ; les endpoints de lecture attendent l'accord de la session moteur ; les étiquettes sont servies)
- Date : 2026-12-15
- Décision du propriétaire : D83 ; plan : `docs/PLAN_V2.md`, section 5 ; D62 (périodes), D74 (numéros) ; ADR 0032 (jeu de données), 0103 (rejeu d'un trade)

## Contexte

Le plan v2 fait de l'application un laboratoire : regarder ce que donne chaque mesure, revoir une journée, étiqueter des setups, lire le régime. L'ADR 0032 décrit le tableau des candidats (`DATA_ROOT/dataset/candidates_v1.parquet`). Il reste à dire comment l'application le lit.

## Décision

1. **Quatre écrans**, dans une section « Laboratoire » du menu : Mesures (`/labo/mesures`), Titre × jour (`/labo/titre`), Revue des setups (`/labo/revue`), Régime par mois (`/labo/regime`). Les filtres sont dans l'URL : un lien rouvre la même vue.
2. **Le backend calcule, l'application affiche.** Les endpoints `/lab/...` rendent des vues déjà agrégées, décrites dans `app/assets/fixtures/README.md`. L'application ne charge jamais le tableau entier.
3. **Une mesure est une colonne du dictionnaire connue avant l'entrée** (`D-1` ou `open`), hors identité et hors groupes `pivot`. Une colonne `after` n'est jamais proposée. L'application n'ajoute qu'un nom français court ; la définition affichée est celle du dictionnaire.
4. **Le trade lu est un choix explicite** : un pivot (`pivot3`, `pivot5`, `pivot_base`) et un signal (`ent`, premier accepté ; `sig`, premier sans filtre). Par défaut `pivot5` et `ent`, comme le YAML 0.1.0.
5. **Des déciles fixes.** Les bornes sont calculées sur tout l'entraînement, quel que soit le filtre : le décile 3 est la même plage de valeurs en 2019 et en 2021. Des bornes égales sont fusionnées (une mesure vrai/faux donne deux barres). Les valeurs inconnues sont comptées à part.
6. **L'incertitude est affichée.** Chaque espérance porte sa marge à 95 % (1,96 × l'erreur type), les barres de moins de 30 trades sont pâles, et l'écran rappelle combien de mesures sont proposées. La marge suppose des trades indépendants, ce qu'ils ne sont pas (ADR 0032) : elle est donc trop étroite, et l'écran le dit.
7. **Corrélations des rangs (Spearman)**, sur les lignes où toutes les mesures sont connues. La carte montre une seule fenêtre par mesure, celle de la mesure choisie.
8. **La revue est aveugle.** La réponse ne contient ni barre de D ou après, ni résultat ; l'application retire une telle barre si elle en reçoit une. Les graphiques sont par ordre alphabétique. Le lien vers la journée n'apparaît qu'une fois la réponse donnée. Les règles sont masquées ; une étiquette donnée après les avoir vues garde `rules_shown = true`, même si elle change ensuite.
9. **Étiquettes dans `DATA_ROOT/db/noam.sqlite`**, table `setup_labels`, jamais dans le dépôt. `GET`, `PUT` et `DELETE /lab/labels` sont servis. Une séance hors de l'entraînement est refusée (422).
10. **Le trade simulé a la forme du rejeu (ADR 0103)**, sans `run_id` ni `profile` : un seul lecteur de trade dans l'application.

## Questions ouvertes

- `TODO(RULE?)` **HR-03 et HR-04** sont des colonnes, pas des refus (ADR 0032). Les déciles et le régime doivent-ils écarter ces entrées, que la stratégie refuserait ? Proposition : oui pour `ent`, non pour `sig`. Les fixtures ne les écartent pas.
- `TODO(RULE?)` **Barres corrigées (`flagged`, D63) et exécutions au stop ou dessous** : faut-il les garder dans l'espérance ? Un résultat divisé par les seuls coûts peut peser très lourd dans un décile.
- **Séances à étiqueter** : qui choisit les cinq séances de la phase 2 ? Le contrat les met dans `reviewed_sessions` ; les fixtures prennent celles du 14 au 18/11/2022.
- **Règles montrées dans la revue** : `breakout_lab` n'en a pas encore. Les quatre des fixtures (`LAB-1` à `LAB-4`) sont des exemples.

## Conséquences

- Côté moteur, il faut un module de lecture du Parquet et sept routes. `HttpLabApi` répond « pas encore servi » pour elles.
- `candidate_table.dart` calcule les vues sur les fixtures, comme le backend le fera : c'est la référence à reproduire, et il ne sert qu'à l'API factice.
- Le générateur lit le dictionnaire du moteur (`tool/src/candidates_v1_colonnes.json`) et échoue si une mesure nouvelle n'est pas dessinée. Après un changement de colonnes : remplacer ce fichier, relancer le générateur.

## Alternatives écartées

- **Envoyer le tableau à l'application** : des dizaines de milliers de lignes et plus de 200 colonnes, et les calculs seraient en double.
- **Déciles recalculés par filtre** : les plages changeraient d'une année à l'autre, et on ne pourrait plus comparer.
- **Espérance et taux de réussite sur le même graphique** : deux échelles, donc des croisements qui ne veulent rien dire.
- **Étiquettes dans un fichier du dépôt** : le dépôt est public.
