# 0104 — Le laboratoire dans l'application

- Statut : Proposée (écrans faits sur fixtures, questions tranchées par le propriétaire ; les endpoints de lecture attendent la session moteur ; les étiquettes sont servies)
- Date : 2026-12-15
- Décision du propriétaire : D83 ; plan : `docs/PLAN_V2.md`, section 5 ; D62 (périodes), D74 (numéros) ; ADR 0032 (jeu de données), 0103 (rejeu d'un trade)

## Contexte

Le plan v2 fait de l'application un laboratoire : regarder ce que donne chaque mesure, revoir une journée, étiqueter des setups, lire le régime. L'ADR 0032 décrit le tableau des candidats (`DATA_ROOT/dataset/candidates_v1.parquet`). Il reste à dire comment l'application le lit.

## Décision

1. **Quatre écrans**, dans une section « Laboratoire » du menu : Mesures (`/labo/mesures`), Titre × jour (`/labo/titre`), Revue des setups (`/labo/revue`), Régime par mois (`/labo/regime`). Les filtres sont dans l'URL : un lien rouvre la même vue.
2. **Le backend calcule, l'application affiche.** Les endpoints `/lab/...` rendent des vues déjà agrégées, décrites dans `app/assets/fixtures/README.md`. L'application ne charge jamais le tableau entier.
3. **Une mesure est une colonne du dictionnaire connue avant l'entrée** (`D-1` ou `open`), hors identité et hors groupes `pivot`. Une colonne `after` n'est jamais proposée. L'application n'ajoute qu'un nom français court ; la définition affichée est celle du dictionnaire.
4. **Le trade lu est un choix explicite** : un pivot (`pivot3`, `pivot5`, `pivot_base`) et un signal (`ent`, premier accepté ; `sig`, premier sans filtre). Par défaut `pivot5` et `ent`, comme le YAML 0.1.0.
5. **Ce que l'espérance ne compte pas** (réponses du propriétaire, 2026-12-15) :
   - **HR-03 et HR-04** : pour `ent`, les trades que ces règles auraient refusés sont écartés ; pour `sig`, ils sont gardés. Une valeur inconnue écarte aussi : sans calendrier, la règle bloque (`config/hard_rules.yaml`) ;
   - **exécution au stop ou en dessous** (`mfe_r` inconnu, `r_net` connu) : toujours écartée, son R n'a pas de sens ;
   - **barres corrigées (D63)** : comptées par défaut ; la case « Exclure les trades marqués D63 » (`d63=exclu` dans l'URL, `exclude_flagged=true` dans l'API) permet de comparer.

   Un trade écarté est compté une fois, dans cet ordre, et à part. Il reste dans les listes, avec ses marques et son résultat barré.
6. **Des déciles fixes.** Les bornes sont calculées sur tout l'entraînement, quel que soit le filtre : le décile 3 est la même plage de valeurs en 2019 et en 2021. Des bornes égales sont fusionnées (une mesure vrai/faux donne deux barres). Les valeurs inconnues sont comptées à part.
7. **L'incertitude est affichée.** Chaque espérance porte sa marge à 95 % (1,96 × l'erreur type), les barres de moins de 30 trades sont pâles, et l'écran rappelle combien de mesures sont proposées. La marge suppose des trades indépendants, ce qu'ils ne sont pas (ADR 0032) : elle est donc trop étroite, et l'écran le dit.
8. **Corrélations des rangs (Spearman)**, sur les lignes où toutes les mesures sont connues. La carte montre une seule fenêtre par mesure, celle de la mesure choisie.
9. **La revue est aveugle.** La réponse ne contient ni barre de D ou après, ni résultat ; l'application retire une telle barre si elle en reçoit une. Les graphiques sont par ordre alphabétique. `breakout_lab` n'a pas de règles : on montre à la place les mesures (impulsion, canal, resserrement, volume), le pivot et, pour comparaison, le verdict de la base V2 et de la 0.7.1. **Tout cela, comme le lien vers la journée, n'apparaît qu'une fois la réponse enregistrée.** Une réponse changée ensuite n'est plus aveugle : elle garde `rules_shown = true`. Limite : après un effacement puis un rechargement de l'application, rien ne dit plus que le détail avait été vu.
10. **Le moteur tire les séances à étiqueter** : une par an de 2018 à 2022, graine fixe, dont au moins deux à SA ≥ 1. L'écran n'accepte que les séances de `reviewed_sessions`. Celles des fixtures sont un autre tirage, sans lien avec le vrai.
11. **Étiquettes dans `DATA_ROOT/db/noam.sqlite`**, table `setup_labels`, jamais dans le dépôt. `GET`, `PUT` et `DELETE /lab/labels` sont servis. Une séance hors de l'entraînement est refusée (422).
12. **Le trade simulé a la forme du rejeu (ADR 0103)**, sans `run_id` ni `profile` : un seul lecteur de trade dans l'application.

## Conséquences

- Côté moteur, il faut un module de lecture du Parquet et sept routes. `HttpLabApi` répond « pas encore servi » pour elles.
- Deux données manquent au tableau de l'ADR 0032 : le tirage des séances (`reviewed_sessions`) et le verdict de la 0.7.1 sur les titres de ces séances. La base V2 se lit dans `base_len`.
- `candidate_table.dart` calcule les vues sur les fixtures, comme le backend le fera : c'est la référence à reproduire, et il ne sert qu'à l'API factice.
- Le générateur lit le dictionnaire du moteur (`tool/src/candidates_v1_colonnes.json`) et échoue si une mesure nouvelle n'est pas dessinée. Après un changement de colonnes : remplacer ce fichier, relancer le générateur.

## Alternatives écartées

- **Envoyer le tableau à l'application** : des dizaines de milliers de lignes et plus de 200 colonnes, et les calculs seraient en double.
- **Déciles recalculés par filtre** : les plages changeraient d'une année à l'autre, et on ne pourrait plus comparer.
- **Espérance et taux de réussite sur le même graphique** : deux échelles, donc des croisements qui ne veulent rien dire.
- **Étiquettes dans un fichier du dépôt** : le dépôt est public.
