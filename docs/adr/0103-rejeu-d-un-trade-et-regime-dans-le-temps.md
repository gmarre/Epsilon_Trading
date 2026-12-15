# 0103 — Rejeu d'un trade en bougies et régime dans le temps

- Statut : Proposée (écrans faits sur fixtures ; les deux contrats attendent l'accord de la session moteur)
- Date : 2026-12-15
- Exigences : SPEC section 14 (régime), MM-002, MM-003 ; décisions D76, D77, D80, D81 ; ADR 0019 (API), 0021 (chemins), 0024 (portefeuille), 0026 (profils)

## Contexte

Deux questions restent sans réponse dans les écrans actuels : « qu'a fait la gestion sur ce trade, barre après barre ? » et « que permettait le marché ce jour-là, et pourquoi ? ». Les écrans arrivent avant les données, comme pour le diagnostic (ADR 0023) : contrats proposés, fixtures, aucun calcul dans le moteur.

## Décision

1. **Deux endpoints**, décrits dans `app/assets/fixtures/README.md` :
   - `GET /runs/{id}/trades/{trade_id}/replay?profile=` ;
   - `GET /runs/{id}/regime`.

   `HttpNoamApi` répond « pas encore servi » pour les deux.
2. **Le rejeu se suffit à lui-même.** La réponse contient les barres, les événements, les ordres stop et le suivi sous la moyenne. Tous les prix sont à l'échelle de la séance d'entrée : un split pendant le trade ne décale rien. L'application ne recalcule aucune règle.
3. **Un ordre stop est une durée** (`from`, `to`), avec un prix, une quantité, ses tranches et qui le tient (`broker` ou `software`). C'est la forme de D80 : les stops au même prix sont un seul ordre, et les ordres du courtier couvrent exactement les actions détenues. L'écran affiche cette couverture et signale un écart.
4. **Rien du futur à l'écran.** Un curseur filtre les barres, les stops, le journal, le suivi et l'échelle des prix. Le nombre d'événements à venir est le seul indice donné.
5. **Deux pas** : la séance et la barre de 5 minutes. L'écran s'ouvre sur le trade entier ; « Au début » place le curseur à la veille de l'entrée.
6. **Suivi sous la MM10 (D80)** : une ligne par séance suivie, avec la clôture sous la moyenne, le plus bas de 09:30–09:35, le stop du logiciel et le résultat (`hit`, `held`, `not_set`). Le stop du logiciel est en pointillés, ceux du courtier en trait plein.
7. **Pas de rejeu pour un trade à blanc** : il n'a pas de quantité.
8. **Le régime donne les valeurs de D−1**, les seules connues avant l'ouverture, avec les seuils lus dans la stratégie. Une condition absente de la stratégie a un seuil nul et disparaît de l'écran.
9. **Deux tailles distinctes.** `size_max` est la plus grande taille que la partie journalière permet ; la note de séance, calculée à l'entrée, ne peut que la réduire. `size_used_min` et `size_used_max` sont les tailles prises par les entrées de la séance. L'écran ne les mélange pas.

## Conséquences

- Les fichiers du moteur semblent suffire : `trade_paths.parquet`, `fills.parquet`, `decisions.parquet` et `session_note.parquet`, plus les mesures de la passe A (`sa_vix_close`, `sa_proxies_up`, `sa_spy_extension`). À confirmer par la session moteur.
- Les fixtures jouent les principales règles de la 0.7.1 sur des bougies fabriquées, pour quatre trades des runs 125 et 128 (`tool/src/trade_replay.dart`). L'écran le dit en tête.
- Quand les routes existeront : modèles Pydantic, `noam openapi`, client régénéré, deux cas de plus dans `test_contract.py`.
- `BandStrip` sert aux paliers et au régime. L'ancienne bande des paliers avait un axe masqué et ne peignait rien ; un test de rendu couvre ce cas.

## Alternatives écartées

- **Reconstruire les stops dans l'application** à partir des événements : deux endroits porteraient les règles de D80.
- **Réutiliser `GET /instruments/{id}/bars`** : trois appels, et une échelle de prix différente de celle du trade.
- **Rejouer à la minute** : 390 pas par séance pour la même lecture. Les heures des événements restent à la minute.
- **Une note de séance par jour** dans le régime : elle change à chaque minute et n'existe qu'aux entrées.
