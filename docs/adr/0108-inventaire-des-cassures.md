# 0108 — Inventaire des cassures de consolidation et confirmation à l'aveugle

- Statut : Proposée (24/12/2026)
- Date : 2026-12-24
- Décision du propriétaire : D90 (2 : inventaire des cassures en ADR, avec volume, confirmé par le propriétaire, toujours avec des contre-exemples), D91 (inventaire jour par jour sur l'entonnoir élargi, SA à 09:30 comme clé de découpage), D87 (entonnoir élargi), D62 (entraînement seulement) ; demande du 24/12 : 2 ou 3 définitions, comptes par année et par SA à 09:30 et 09:35, environ 150 cassures et autant de contre-exemples à confirmer, avec leur écran, **aucun résultat de trade avant la fin des rejeux**

## Contexte

D91 fait de l'inventaire automatique la base de l'analyse : chaque jour, quels titres de l'entonnoir élargi cassent leur consolidation. Plus tard, on cherchera ce qui distingue les cassures gagnantes des fausses. Il faut d'abord une définition mécanique de la cassure, que l'œil du propriétaire valide ou corrige, et des contre-exemples, sans lesquels toute mesure paraît prédictive (D90).

## Décision

### Les lignes

Une ligne de `candidates_v3` (titre × séance D de l'entonnoir élargi, entraînement 2018–2022), classée avec la **bougie journalière de D** seulement. Aucune séance après D n'est lue et aucun trade n'est simulé. La consolidation est celle des **5 séances jusqu'à D−1**, celle du pivot sur les corps de Noam (`pivot_body5`, D84). Prix à l'échelle de D, comme les pivots du jeu (un split postérieur ne change rien). Le module recalcule `pivot_body5` et vérifie qu'il retrouve celui du jeu : 127 424 lignes sur 127 424.

### Trois définitions emboîtées (C dans B dans A)

| | Clôture de D au-dessus du pivot | Volume relatif de D | Resserrement (connu à D−1) |
|---|---|---|---|
| **A, large** | ≥ 0,25 ADR20 | ≥ 1,2 | corps moyen des 5 séances ≤ 0,8 × celui de l'impulsion (`body5_to_imp`) |
| **B, centrale** | ≥ 0,5 ADR20 | ≥ 1,5 | `body5_to_imp` ≤ 0,6 et `range5_to_imp` ≤ 0,8 |
| **C, stricte** | ≥ 1 ADR20 | ≥ 2 | `body5_to_imp` ≤ 0,5 et `range5_to_imp` ≤ 0,7 |

- **Distance en ADR** : (clôture de D − pivot) / (ADR20 de D−1 × pivot).
- **Volume relatif** : volume de D / volume moyen des 50 séances jusqu'à D−1.
- **Resserrement** : rapports d'amplitude et de corps de l'ADR 0032. L'impulsion de référence est la jambe de l'échelle 10.

Les seuils sont des propositions, réglables dans `noam/lab/breakouts.py`. La confirmation dira laquelle des trois suit le mieux l'œil du propriétaire.

### Contre-exemples

Même contexte : resserrement de A (`body5_to_imp` ≤ 0,8), clôture de D−1 à au plus 1 ADR sous le pivot. La clôture de D reste sous le pivot. Trois sortes :

- **rejet** : le plus haut de D a dépassé le pivot. C'est la fausse cassure vue de la journée ; l'entrée de Noam aurait pu se déclencher.
- **sans franchissement** : le plus haut de D reste sous le pivot.
- **par le bas** : la clôture de D passe sous le plus bas corps des 5 séances.

### Comptes du 24/12 (`DATA_ROOT/dataset/candidates_v3_cassures.md`)

Lignes de l'entonnoir élargi ; entre parenthèses, l'entonnoir strict.

| | Lignes | Titres | 2018 | 2019 | 2020 | 2021 | 2022 |
|---|---|---|---|---|---|---|---|
| A | 3 307 (1 034) | 1 146 | 454 | 400 | 1 020 | 921 | 512 |
| B | 541 (198) | 394 | 94 | 78 | 164 | 117 | 88 |
| C | 98 (38) | 91 | 21 | 16 | 32 | 22 | 7 |
| rejet | 13 340 (3 760) | 1 803 | 2 096 | 1 558 | 4 070 | 3 513 | 2 103 |
| sans franchissement | 14 547 (4 760) | 1 895 | 1 983 | 1 860 | 4 485 | 3 731 | 2 488 |
| par le bas | 5 992 (2 087) | 1 611 | 928 | 721 | 1 590 | 1 737 | 1 016 |

Par niveau de SA :

| | 09:30 : 0,25 | 0,5 | 1 | 09:35 : 0,25 | 0,5 | 1 | 1,5 |
|---|---|---|---|---|---|---|---|
| A | 880 | 1 607 | 820 | 1 183 | 1 522 | 516 | 86 |
| B | 136 | 258 | 147 | 174 | 249 | 103 | 15 |
| C | 23 | 43 | 32 | 28 | 45 | 23 | 2 |
| rejet | 3 188 | 6 210 | 3 942 | 4 994 | 5 555 | 2 619 | 172 |
| sans franchissement | 4 446 | 6 491 | 3 610 | 6 853 | 5 448 | 2 136 | 110 |
| par le bas | 2 080 | 2 382 | 1 530 | 2 946 | 2 143 | 870 | 33 |

Pour lire ces comptes :

- **SA 09:35** : elle se lit après les 5 premières minutes de D, la bougie journalière bien plus tard. C'est une clé de découpage, pas une cause.
- **Rejets** : quatre fois plus nombreux que les cassures A. C'est la population sur laquelle l'hypothèse du propriétaire (plus de fausses cassures en SA défavorable) se testera.

**Recomptés le 24/12** après la correction de la base (`data_issues.md` § 14) : A 3 313 (1 037), B 542 (199), C 98 (38), rejet 13 362, sans franchissement 14 572, par le bas 6 003. Les 300 lignes de l'échantillon sont toutes dans le nouveau jeu, avec la même strate.

### Échantillon à confirmer

- **Tirage** : `noam lab breakouts --draw` (graine 20261224) tire 300 lignes de 2018–2022 :
  - 150 cassures : 50 C, 50 B hors C, 50 A hors B ;
  - 150 contre-exemples : 50 de chaque sorte ;
  - réparties à parts égales entre les années ; une strate trop petite une année se complète sur les autres.
- **Limites par titre** : au plus 2 lignes, à plus de 20 séances l'une de l'autre.
- **Fenêtres du rejeu** : aucune séance D d'un titre entre le début du contexte de sa fenêtre de rejeu et 60 séances après sa fin. Le graphique de 60 séances ne montre donc jamais une séance de rejeu (D88).
- **À l'aveugle** : l'ordre est mêlé et ni la liste ni l'écran ne disent si la ligne est une cassure ou un contre-exemple. La strate reste dans la base (`breakout_samples.stratum`), jamais servie.

### Écran (`/labo/cassures`)

- **Ce qui est montré** : les 60 séances journalières jusqu'à D comprise, rien après, à l'échelle de D, avec les moyennes 10, 20 et 50. D et les 5 séances de la consolidation sont repérées. Le niveau du moteur n'est pas tracé, pour ne pas guider l'œil.
- **Question** : « D casse-t-il une consolidation ? », réponse **oui**, **non** ou **douteux**, avec une note libre.
- **Historique** : une réponse changée clôt la précédente sans l'effacer (`breakout_verdicts`).
- **Routes** :
  - `GET /lab/breakouts` : la liste ;
  - `GET /lab/breakouts/{id}` : les bougies ;
  - `PUT /lab/breakouts/{id}/verdict` : la réponse.

### Après la confirmation

Accord par strate entre le moteur et le propriétaire, en comptes. La définition retenue (ou corrigée) devient la cible des mesures (D90, 3). Les résultats des trades sur ces cassures ne seront montrés qu'après les rejeux.

## Conséquences

- La définition se juge sur l'œil du propriétaire avant toute mesure de résultat : on n'ajuste pas les seuils sur le R.
- La bougie de D est lue à la clôture : l'inventaire décrit la journée, pas l'instant d'entrée. L'entrée de Noam (cassure intraday après l'opening range de 5 minutes) se jugera sur ces journées, avec les 5 minutes de D.
- Les doublons de la base (`data_issues.md` § 14) sont hors de l'inventaire, comme hors du jeu.

## Alternatives écartées

- **Pourcentages au lieu d'ADR** : D90 les écarte (multi-titres, normalisé).
- **Confirmer seulement des cassures** : sans contre-exemples, aucun moyen de mesurer ce que la définition rate (D90).
- **Montrer le niveau du moteur sur le graphique** : plus rapide à juger, mais l'œil suit le trait proposé.
- **Montrer les séances après D** : on jugerait la cassure à son issue, ce que la confirmation doit éviter, et ce serait un résultat avant la fin des rejeux.
