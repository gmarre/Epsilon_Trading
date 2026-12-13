# 0013 — Magasin de features et compilation du langage d'expressions

- Statut : Acceptée
- Date : 2026-12-13
- Exigences : STRATEGY_TEMPLATE §4 ; SPEC v1.1 section 2 (D26, D27, D29, D45, DEC 01, DEC 02), SCN-001 à SCN-006 ; complète les ADR 0004 et 0009

## Contexte

Les règles des stratégies s'écrivent dans un langage TC2000-like (ADR 0004). Il faut les évaluer sur environ 10 ans × 6 000 titres, sur une machine de 7,3 Go de RAM et un disque USB.

Trois contraintes pèsent sur le calcul :

- **Prix à l'échelle du jour t** (ADR 0009). Un split postérieur à t ne doit changer aucun niveau en dollars vu à t.
- **Indicateurs à mémoire infinie.** L'EMA et le RSI de Wilder dépendent du début de la série ; ils doivent partir de la première séance de l'instrument.
- **Percentiles sur l'univers du jour** (D29). Leur population est l'ensemble de l'univers MAR-001 de chaque séance, pas les seuls titres déjà filtrés.

## Décision

### 1. Compilation des expressions

Une expression est lue par un parseur récursif descendant (`noam.features.expr`), puis compilée en une expression Polars. Celle-ci est évaluée à l'intérieur de chaque instrument, trié par séance (`.over(instrument_id)` appliqué une seule fois).

Les erreurs sont rédigées en français et réaffichent l'expression, avec `^` sous la faute. Elles proposent le nom le plus proche : « AVGC5O : champ ou indicateur inconnu. Vouliez-vous dire AVGC50 ? ».

### 2. Échelle portée par chaque valeur

Chaque sous-expression porte son échelle, sous forme d'exposants des facteurs d'ajustement :

- un prix vaut `{F : −1}` ;
- un volume vaut `{F : +1}` ;
- C × V vaut `{}` ;
- `SPY.C` vaut `{F_SPY : −1}`.

Les opérations de série (décalage, fenêtre, EMA) se font dans l'espace ajusté, continu à travers les splits.

Deux valeurs de même échelle se comparent telles quelles, car le facteur se simplifie. Sinon, les deux côtés sont ramenés à l'échelle de la séance évaluée. Par exemple, `C > 5` compare la clôture cotée ce jour-là.

Une fonction de série appliquée à une valeur déjà ramenée à t est refusée à la compilation : dans `count(C > 5, 10)`, elle mélangerait les séances antérieures et postérieures à un split.

### 3. Égalités et valeurs inconnues

**Égalités.** Les comparaisons tolèrent un écart relatif de 1e−9. Ainsi `EXT50 = 5,0` échoue bien à `< 5` (V24), et `ADR20 = 4,00` à `> 4` (SCN-001), malgré l'arrondi des flottants.

**Valeurs inconnues.** Une donnée manquante vaut null, c'est-à-dire UNKNOWN. `AND` et `OR` suivent la logique de Kleene : FAUX ET INCONNU = FAUX.

### 4. Trois espaces d'évaluation

- **`daily`** : la dernière séance close. Les noms intraday y sont interdits.
- **`open`** : la ligne de D−1, plus l'ouverture officielle de D (`gap_pct`). Cet espace est réservé aux étages lancés à 09:30, comme SCN-003. `gap_pct` n'est défini que si l'instrument cote la séance XNYS suivante.
- **`intraday`** : les champs intraday et les valeurs daily figées à D−1. Les fonctions de série y sont refusées ; elles appartiennent aux étages daily, sous forme de niveaux figés.

### 5. Magasin de features

Le magasin vit dans `DATA_ROOT/features/<clé>/` et se régénère à volonté.

**Répartition en paquets**
- Les instruments qui entrent au moins une fois dans l'univers sont répartis en 32 paquets stables (CRC32 de `instrument_id`).
- Chaque paquet porte tout l'historique de ses instruments. Les indicateurs de série y sont exacts, depuis la première séance de l'instrument, avec une mémoire bornée.

**Percentiles**
- Leurs arguments (MOM, PERFn) sont calculés par paquet.
- Ils sont ensuite rangés année par année, sur l'univers entier de chaque séance.

**Règles**
- Les règles du catalogue sont évaluées par paquet, avec les percentiles déjà calculés.
- Un test vérifie que le résultat est identique, valeur par valeur, à une évaluation sur un seul frame.

**Clé de cache**
- La clé est un hash qui combine :
  - la version de la bibliothèque ;
  - le texte canonique de chaque règle ;
  - la taille des fichiers d'entrée (`daily_adj`, univers, `proxies.parquet`).
- Un magasin terminé porte `DONE.json` et il est réutilisé tel quel.
- Un calcul interrompu est recommencé.

### 6. Catalogue NOAM et registre des candidats

- **Catalogue des règles** (`noam.features.scans`) : SCN-001 à SCN-004, la règle de maintien SCN-006 et les filtres obligatoires, écrits dans le langage. Ce sont les mêmes chaînes que le fichier de stratégie (P1-07).
- **Registre des candidats** (`strategy/blocks/retention.py`) : bloc pur qui couvre la validité Power et Gap (D43), l'hystérésis et l'âge maximum (D39). La fin de semaine suit le calendrier XNYS (le jeudi si le vendredi est fermé). La passe A (P1-08) réutilisera ce bloc.

## Conséquences

- Les mêmes expressions servent aux scans, aux filtres et, plus tard, aux étages du funnel. Une règle ambiguë se voit dans `noam features explain`, qui donne chaque condition, son statut et les valeurs de ses opérandes à l'échelle du jour.
- Changer une règle ou reconstruire les données crée une nouvelle clé : l'ancien magasin reste sur le disque jusqu'à son effacement (il est régénérable).
- Les niveaux en dollars de `explain` et du journal sont ceux de la date. Un export TC2000 affiche au contraire l'échelle d'aujourd'hui : `parity` compare des listes, et les écarts de niveau s'expliquent par le facteur affiché.
- Les indicateurs ne sont complets qu'après 252 séances d'historique. La base commence en 2017, donc les comptes et les runs commencent en 2018 (décision du propriétaire).

## Alternatives écartées

- **Calcul par année avec une fenêtre de chauffe.** L'EMA longue et le RSI dépendraient du point de départ de la chauffe : leurs valeurs ne seraient pas celles de la définition.
- **Tout l'historique en mémoire.** Il faut environ 30 millions de lignes, avec une quarantaine de colonnes. C'est trop pour 7,3 Go.
- **Prix ramenés à t avant les fenêtres.** Une SMA mélangerait alors les échelles de part et d'autre d'un split.
