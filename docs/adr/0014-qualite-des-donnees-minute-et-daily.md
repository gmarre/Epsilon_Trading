# 0014 — Qualité des données : bad ticks minute, plage daily, incidents

- Statut : Acceptée
- Date : 2026-12-13
- Décision du propriétaire : D63 (13/12/2026) ; complète les ADR 0007 et 0009

## Contexte

Les mesures du 13/12 ont montré des High et des Low aberrants isolés dans la base minute, par exemple :

- AMC le 2021-01-28 : 15,29 $ pour des corps autour de 13 $ ;
- ROST le 2025-03-10 à 16:00 : un Low à 72,15 $ pour des corps à 130 $.

Elles ont aussi montré des High daily de `day_aggs` sans contrepartie dans la séance normale, comme NVDA le 2024-06-10 (195,95 $ pour 123 $), et un incident de place : NYSE le 2024-06-03 (bandes LULD erronées, BRK.A affiché en baisse de 99,97 %).

Un faux High peut créer une fausse entrée ou faire croire qu'un objectif a été atteint. L'erreur n'est donc pas seulement pessimiste. Les High aberrants faussent aussi l'amplitude des bases de l'entonnoir.

## Décision

1. **Filtre minute (b)**, appliqué à toutes les barres de la séance normale (`config/data_quality.yaml`, `minute_bad_ticks`).
   - La référence d'une barre est le plus haut corps (open/close) de la barre et de ses 5 voisines de chaque côté (même titre, même séance).
   - Le High est signalé s'il dépasse cette référence d'au moins 5 % (seuil fixe, pas de variante liée à la volatilité en P1) et s'il est isolé : aucun High voisin n'atteint 50 % de l'excès. Un voisin exactement au même prix est une impression répétée (AMC), pas une confirmation.
   - Le Low est traité de façon symétrique.
   - Une barre signalée est ramenée à son propre corps : High = max(open, close), Low = min(open, close).
   - Exemptions :
     - la barre de 09:30 (enchère d'ouverture) ;
     - la première barre qui commence au moins 5 minutes après la précédente : reprise après une suspension, car une pause LULD de 5 min commencée en cours de minute laisse 4 barres manquantes ;
     - la première barre de la séance compte depuis 09:30.
   - La barre de 16:00 reste filtrée (cas ROST).
   - Pas de règle sur le corps pour l'instant.
2. **Incidents connus** (`config/data_incidents.yaml`) : date, place, plage horaire [début, fin) en heure de New York, action `ignore_bars`. Les barres des titres cotés sur cette place ce jour-là sont ignorées. Premier incident : NYSE le 2024-06-03 de 09:30 à 10:00. Ce choix de fenêtre est documenté dans `docs/data_issues.md`.
3. **Stockage.** `base/minute` n'est pas réécrit. Les corrections forment une table : `base/quality/minute_corrections/year=YYYY/part.parquet`, construite par `noam data build-quality`, avec les colonnes session, ticker, ts, instrument_id, champ (`high`, `low` ou `bar`), valeur brute, valeur corrigée, règle (`bad_tick` ou `incident:<id>`) et seuil. La table est appliquée à la lecture (`read_clean_minute`, colonne `corrected`).
4. **Version.** `data_quality_version` = `q1-<sha12>` du contenu des deux fichiers de configuration. Elle figure dans les métadonnées des partitions de corrections et de `daily_raw`. Elle devra figurer dans le manifest de chaque run (P1-13).
5. **Plage daily (c)** : `daily_raw` v2 ajoute `high_rth` et `low_rth`, plus haut et plus bas de la séance normale calculés sur le minute nettoyé.
   - Le High de `day_aggs` est ramené à max(`high_rth`, open, close) s'il dépasse `high_rth` de plus de 1 %. Le Low est traité de façon symétrique.
   - Les lignes corrigées sont marquées `high_fixed` et `low_fixed`.
   - Open, Close et Volume de `day_aggs` sont conservés (D44).
   - Sans barre minute (`high_rth` nul), rien n'est corrigé.
6. **Moteur** (P1-10, P1-13) : chaque trade dont l'entrée, un stop ou un objectif dépend d'une barre corrigée ou d'une barre de 09:30 exemptée est marqué. Le rapport en donne le nombre.

## Conséquences

- Changer un paramètre de `data_quality.yaml` ou un incident change `data_quality_version`. Les corrections, `daily_raw`, `daily_adj` et le magasin de features doivent alors être reconstruits. Les commandes `build-*` le détectent par leur empreinte d'entrée.
- La reconstruction complète des corrections prend environ 1 h 20 avec 3 processus sur le disque USB : 2017–2026, 51 993 bad ticks et 45 869 barres d'incident.
- Un vrai mouvement violent est conservé quand les corps voisins le portent. Exemples : GME en janvier 2021, PAVS (ex-HAPP) le 2026-06-09, monté de 1 $ à 26,69 $ avec des corps à 20–23 $.
