# 0035 — Exploration des mesures (phase 2 du plan v2)

- Statut : Proposée
- Date : 2026-12-19
- Plan : `docs/PLAN_V2.md`, phase 2 et §4 (étape 1) ; garde-fous D65
- Code : `backend/src/noam/lab/explore.py`, commande `noam lab explore`

## Contexte

La phase 2 cherche les mesures de la consolidation qui séparent les gagnants des perdants, sur l'entraînement seulement. Avec 98 mesures et 7 pivots, près de 700 couples sont testés : une partie paraîtra liée au résultat par simple hasard. Il faut donc fixer la règle avant de lire un résultat, et savoir combien de « bonnes » mesures le hasard donne. Les lignes du jeu ne sont pas indépendantes (ADR 0032) : les candidats d'une même séance partagent le marché, et un titre revient d'un jour à l'autre avec des trades qui se chevauchent.

## Décision

- **Une commande** régénère tout : `noam lab explore --name <jeu>` (défaut `candidates_v2`, à relancer sur `candidates_v3`). Le rapport va dans `DATA_ROOT/dataset/exploration_<jeu>/` (`rapport.md`, `mesures.csv`, `deciles.csv`, `manifest.json`), jamais dans le dépôt : il contient de vrais résultats. La commande n'affiche que des comptes.
- **Lecture** : par pivot, le premier signal exécuté qui passe ENT-002 et ENT-003 (`ent`), avec les règles des écrans du laboratoire : trades refusés par une hard rule ou exécutés à leur stop écartés ; résultat en R net.
- **Mesures** : toutes celles connues avant l'entrée (D−1, ouverture, 09:35), comme l'explorateur de l'app. Une mesure n'est testée que si au moins 30 trades ont une valeur et qu'elle n'est pas constante.
- **Déciles** : bornes de tout l'entraînement, puis mêmes bornes par année et par SA de D−1 ; espérance nette, taux de réussite (R > 0) et nombre de trades.
- **Lien au résultat** : corrélation des rangs entre la mesure et R, sur 2018–2022 et année par année.
- **Bonne mesure**, règle fixée ici : p bilatéral < 0,05 contre le hasard, et même signe au moins 4 années sur 5 (D65 ; une année de moins de 20 trades ne compte pas).
- **Hasard** : 500 rotations des rangs de R dans le temps, à l'intérieur de chaque année (décalage de 10 à 90 % des trades de l'année), graine fixée. La rotation garde la dépendance entre trades proches, qu'un tirage au sort casserait, ce qui donnerait trop de mesures « significatives » (surtout les mesures de marché, communes à toute une séance). Sur chaque rotation, les mêmes règles donnent un nombre de bonnes mesures : le rapport affiche sa moyenne et son 95ᵉ centile à côté du nombre observé.
- **Défauts de D85** : `mkt_cap` et `earn_last_sessions` sont marquées dans le rapport, avec le nombre de trades des titres cités dans `docs/data_issues.md` (§10 à 12).

## Conséquences

- Le résultat de la phase 2 se lit comme « tant de bonnes mesures, contre tant attendues par hasard ». Une mesure retenue devient une variante de la famille `breakout_lab` en phase 3, comptée comme un essai (D72).
- Les mesures `entry` (minute, distance au stop, RVOL au signal) ne sont pas explorées : elles décrivent le signal, pas la consolidation.
- Corriger les défauts de D85 change `mkt_cap`, la dispense du RVOL et HR-04 : le rapport est à refaire sur `candidates_v3`, avec la même commande et la même graine.

## Alternatives écartées

- Tirage au sort des résultats entre trades : il suppose des lignes indépendantes, ce qu'elles ne sont pas.
- Seuil fixe de corrélation (approximation normale) : même défaut, et il ne donne pas le nombre de bonnes mesures attendu par hasard.
- Choisir les mesures sur l'écart entre déciles extrêmes : plus bruité avec peu de trades par décile, et la forme exacte se lit de toute façon dans les tableaux de déciles.
