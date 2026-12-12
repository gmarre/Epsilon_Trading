# 0009 — Ajustement des splits à l'échelle du jour t

- Statut : Acceptée
- Date : 2026-12-12
- Exigences : EXE-006 (« splits connus à la date ») ; complète l'ADR 0006

## Contexte

`day_aggs` n'est pas ajusté (vérifié le 12/12/2026) : la clôture de la veille divisée par la clôture du jour du split vaut 3,87 pour AAPL 4:1 (2020-08-31), 3,01 pour TSLA 3:1 (2022-08-25), 9,93 pour NVDA 10:1 (2024-06-10) et 0,080 pour le regroupement 1:12,62 d'IBO (2026-09-23). Les splits Massive (28 199 lignes) sont indexés par symbole et contiennent des splits annoncés mais pas encore effectifs, des dividendes en actions et quelques erreurs.

EXE-006 demande des indicateurs calculés sur des séries ajustées des « splits connus à la date » : à une date t, un split postérieur ne doit pas changer un niveau en dollars (prix ≥ 5 $, pivot, stop).

## Décision

1. Chaque split est rattaché à l'instrument négocié sous ce symbole à sa première séance ≥ date d'exécution (fenêtre de 7 jours), puis confronté aux prix bruts (clôture de la séance précédente / ouverture de la séance du split = q, ratio r = split_to / split_from) :
   - `validated` si |ln q − ln r| < ½ |ln r| ; appliqué. La date Massive est parfois décalée (date d'annonce ou d'enregistrement) : si la séance du split ne convient pas, le saut est cherché à ±2 séances (même critère, meilleur écart), puis à ±15 séances avec un critère strict (|ln q − ln r| < 0,2 |ln r|, une seule séance candidate). Le split est alors appliqué à la séance du saut (colonne `offset`, en séances). Le second palier ne récupère que HEI et HEI.A (5:4 daté du 2018-01-02, exécuté le 2018-01-18) ;
   - `small` si |ln r| < ln 1,25 (dividendes en actions, indiscernables d'un mouvement de prix) ; appliqué ;
   - `rejected` si les prix le contredisent, même décalés ; non appliqué, listé dans le rapport (erreurs Massive : ratios aberrants comme TOT 87:1, splits de warrants ou d'unités, doublons inverses) ;
   - `unmapped` hors de la base (avant la première séance, après la dernière, ou symbole sans séance proche).
2. `base/daily_adj` stocke, pour chaque séance s d'un instrument, F(s) = produit de 1/r sur les splits appliqués postérieurs à s (F = 1 à la dernière séance de la base), les prix ajustés à l'échelle de la dernière séance (brut × F(s)), les volumes ajustés (brut / F(s)) et la clôture brute.
3. **Convention « prix à l'échelle du jour t »** : la couche features ramène une série vue à la date t à l'échelle de t en multipliant par F(s) / F(t). Seuls les splits exécutés entre s et t interviennent : aucun split postérieur à t ne modifie un niveau en dollars à t. Les ratios (rendements, RS, % d'extension) n'en dépendent pas.
4. **Sauts de type split sans split** (contrôle permanent, `reference/jumps.py`) : une séance où la clôture brute / clôture brute précédente de l'instrument est à 2 % près d'un ratio 2, 3, 4, 5, 10 ou de son inverse, avec un volume brut dans le rapport inverse (à un facteur 2 près de 1/k), sans split validé à ±2 séances, est listée dans `base/reference/split_jumps.parquet` et dans le rapport.
   - Hausse (k > 1, regroupement probablement absent de Massive) : l'instrument sort de l'univers, donc de l'entonnoir, la séance du saut et les 252 suivantes (`--split-jump-sessions`, motif d'exclusion `saut_split`). Le saut est traité comme l'opération qu'il est très probablement, annoncée à l'avance et seulement absente de nos données ; l'exclusion commence donc dès la séance du saut.
   - Baisse (k < 1) : seulement signalée ; ce sont surtout de vraies chutes (essai clinique, faillite bancaire) ou des scissions.
5. L'exécution simulée utilise les prix bruts (`daily_raw`, `minute`) et ajuste les positions détenues aux splits appliqués (passe C).

## Conséquences

- Reconstruire `daily_adj` après l'ajout d'un split change F sur tout l'historique de l'instrument, mais pas les valeurs « à l'échelle de t » pour t antérieur au split : les runs restent reproductibles à données égales.
- Un split rejeté laisse une discontinuité dans la série ajustée : la liste est dans le rapport `build-reference` pour contrôle.

## Alternatives écartées

- **Facteur d'ajustement Massive (`historical_adjustment_factor`)** : calculé à la date du téléchargement, sur tous les splits connus, y compris futurs pour une date passée.
- **Stocker une série par date de vue** : volume prohibitif ; la division par F(t) est exacte et triviale.
