# 0033 — Droite de résistance sur les corps

- Statut : Acceptée comme v0 provisoire (D85) : à recalibrer sur les traits du propriétaire, avec au moins 2 contacts visés
- Date : 2026-12-16
- Décision du propriétaire : D84, D85 ; complète l'ADR 0032
- Code : `backend/src/noam/lab/lines.py`, `backend/src/noam/api/drawn_lines.py`

## Contexte

Un drapeau, ascendant ou descendant, est mal vu par une résistance horizontale. D84 demande une résistance tracée sur les corps des bougies, pas sur les mèches, et qui peut être oblique.

## Décision

### Deux familles de pivots en plus

| Pivot | Définition | Où |
|---|---|---|
| `pivot_body3`, `pivot_body5` | Plus haut de max(Open, Close) des 3 et 5 dernières séances | Niveaux du YAML de `breakout_lab` (0.2.0) |
| `pivot_line5`, `pivot_line10` | Valeur à D de la droite de résistance, depuis le sommet de l'impulsion d'échelle 5 et 10 | Laboratoire (`lab/lines.py`) |

Le déclencheur ne change pas : T = max(High de 09:30-09:35, pivot) + 1 tick, la valeur de la droite à D tenant lieu de pivot. Une ouverture sous la clôture de la veille laisse le pivot seul (D68).

### Méthode de la droite

1. **Séances** : du sommet de l'impulsion (ADR 0032, échelle n) à D-1, les deux comprises. Un sommet n'est connu que deux séances plus tard (TEC-001) : il y a donc toujours au moins trois corps.
2. **Corps** : y = max(Open, Close) de chaque séance.
3. **Pente** : régression des moindres carrés de y sur le rang de la séance.
4. **Décalage** : la droite est remontée, à pente égale, jusqu'à ce qu'aucun corps ne la dépasse. Elle touche donc au moins un corps ; les mèches peuvent la dépasser.
5. **Valeur à D** : la droite est prolongée d'une séance, puis mise à l'échelle de D.
6. **Touches** : nombre de corps à 0,1 ADR ou moins de la droite (`TOUCH_ADR`).

Le calcul se fait en ADR de D-1 autour de la clôture de D-1. La droite est droite sur un axe de prix ordinaire, pas logarithmique. Un split postérieur ne change rien.

Colonnes de mesures, connues à D-1 : `line5_slope_adr`, `line10_slope_adr` (ADR par séance) et `line5_touches`, `line10_touches`. La longueur de la droite est `imp5_age` + 1 ou `imp10_age` + 1 séances.

### Exemples

Les dessins contiennent des prix réels. Le dépôt est public et ne reçoit aucune donnée de marché : ils sont dans `DATA_ROOT/review/exemples_pivot_line/`. Ils s'arrêtent à D-1. Les deux échelles y donnent la même droite.

| Fichier | Forme | Séances | Pente (ADR par séance) | Touches |
|---|---|---|---|---|
| `CROX_2019-01-17.svg` | Repli court, D-1 = 16/01/2019 | 6 | -0,13 | 1 |
| `REGI_2018-10-03.svg` | Drapeau ascendant | 14 | +0,06 | 3 |
| `RRC_2022-08-15.svg` | Résistance presque plate | 12 | +0,02 | 3 |

Deux autres dessins sont à côté : `NOV_2022-03-23.svg` (drapeau descendant, 3 touches) et `ACLS_2022-03-04.svg` (consolidation large et désordonnée).

### Ce que sert l'API

- `GET /lab/lines/{instrument_id}/{session}` : pour chaque échelle, le début (date et prix au sommet), la fin (à D-1), la valeur à D, la pente et les touches. Prix à l'échelle de D, comme les graphiques de la revue. Entraînement seulement ; aucun prix de D n'est lu, seulement son facteur de split.
- `GET`, `PUT` et `DELETE /lab/drawn-lines[/{session}/{instrument_id}]` : les traits du propriétaire, table `setup_lines` de `DATA_ROOT/db/noam.sqlite`. **Un trait par graphique** : un nouveau remplace l'ancien. Deux points (date, prix), dans n'importe quel ordre, à des dates différentes et avant D. Hors entraînement : 422.

La droite calculée est un détail à cacher jusqu'à la réponse, comme le pivot (ADR 0104, point 9) : sinon le trait du propriétaire ne serait plus aveugle.

## Conséquences

- Limites de la méthode, visibles sur CROX :
  - la droite part du sommet du **High** (la mèche), pas du corps le plus haut ;
  - avec peu de séances, un seul corps suffit à la fixer ;
  - dès qu'un nouveau sommet est confirmé, la droite repart de lui. Pour CROX, l'âge du sommet passe de 24 à 2 séances entre D = 11/01 et D = 14/01/2019.
- Une longue baisse en fin de consolidation incline toute la droite, car chaque corps pèse autant. La comparaison avec les traits du propriétaire dira s'il faut une autre méthode.
- La droite n'est pas dans le langage des stratégies. Si la phase 3 la retient, elle y sera ajoutée, avec un test d'égalité (même règle que les mesures de l'ADR 0032).

## Alternatives écartées

- **Droite par les deux plus hauts corps** : elle dépend de deux séances seulement et change d'un jour à l'autre.
- **Enveloppe convexe des corps** : plusieurs segments, donc un choix de plus à faire.
- **Régression en logarithme** : la droite serait courbe sur le graphique où le propriétaire trace la sienne.
- **Droite calculée pour tout l'univers dans le magasin de features** : environ 40 000 lignes suffisent au laboratoire.
