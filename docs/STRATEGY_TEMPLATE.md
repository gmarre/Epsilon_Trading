# Format des stratégies — template v1

Version 0.1 du 12/12/2026. Une stratégie est un dossier `strategies/<id>/` contenant :

- `strategy.yaml` — la définition complète, au format ci-dessous ;
- `README.md` — l'hypothèse en langage clair, écrite **avant** le premier backtest, et les sources ;
- optionnellement `blocks.py` — des briques Python spécifiques quand une règle ne s'exprime pas avec les blocs standards.

Le format est **indépendant du moteur** : la source de vérité est le modèle Pydantic `noam.strategy.schema.Strategy`, exporté en JSON Schema (`uv run noam strategy schema > strategy.schema.json`). N'importe quel outil peut lire et valider une stratégie avec ce schéma.

Modèle de départ commenté : `strategies/_template/strategy.yaml`.

## 1. Les dix sections (toujours présentes, dans cet ordre)

| # | Clé YAML | Rôle | Moment d'évaluation |
|---|---|---|---|
| 0 | `meta` | Identité, version, sens, portée, hypothèse | — |
| 1 | `universe` | Population de départ | Avant chaque séance (point-in-time) |
| 2 | `regime` | Santé du marché : multiplicateur de taille et sens autorisés | D−1 + intraday |
| 3 | `funnel` | Étages successifs de sélection → liste ACTIONNABLE | Après clôture (daily, weekly) |
| 4 | `entry` | Déclencheur intraday ou daily, filtres de timing, stop initial | Séance suivante |
| 5 | `risk` | Taille de position et plafonds du portefeuille | Avant chaque ordre |
| 6 | `management` | Gestion du trade : stops, BE, partiels, sorties | Pendant la détention |
| 7 | `account_rules` | Durcissements des hard rules pour cette stratégie | Avant chaque ordre |
| 8 | `execution` | Ordres, slippage, commissions, emprunt | À chaque fill simulé ou réel |
| 9 | `research` | Périodes, paramètres modifiables, nombre d'essais | Lancement des runs |

Une section non utilisée est présente avec `enabled: false`, jamais omise : le fichier reste lisible et comparable d'une stratégie à l'autre.

## 2. Détail des sections

Les valeurs des exemples ci-dessous sont illustratives. Celles de la stratégie de Noam seront fixées dans `NOAM_RULES.md`.

### 0. `meta`

```yaml
meta:
  schema_version: 1
  id: noam_breakout_long          # = nom du dossier, snake_case, stable
  name: "NOAM — Breakout momentum long"
  version: 1.0.0                  # semver ; toute modif de règle ou de seuil change la version
  status: draft                   # draft | backtested | validated | paper | live | archived
  direction: long                 # long | short
  scope: multi                    # multi (entonnoir sur l'univers) | mono (liste fixe de symboles)
  timeframes: { selection: 1d, entry: 5m, decision_step: 1m }
  hypothesis: >                   # texte court : pourquoi ça devrait marcher, écrit avant de tester
    ...
  sources: [ "docs/NOAM_RULES.md" ]
  notes: ""                       # facultatif : remarques libres (instrument réel, limites connues…)
```

### 1. `universe`

- `type: us_equities` — `exchanges`, `security_types` (common, adr), `exclude` (etf, warrant, spac, otc), `price_min`, `dollar_volume_min`, `liquidity_window`.
- `type: fixed_symbols` — pour les stratégies mono-ticker : `symbols: [QQQ]`.

### 2. `regime`

Calcule, pour chaque instant de décision, un **multiplicateur de taille** et les **sens autorisés**.

- `type: noam_situational_awareness` — formule SA de la SPEC (section 14) ; paramètres : seuil VIX, proxys, extension, note.
- `type: rules` — générique, deux modes :
  - `mode: count` : des `conditions` défavorables nommées et une table `outcomes` qui associe leur nombre (`"0"`, `"1"`, `"2+"`) à `{ size_multiplier, allow_long, allow_short }` ;
  - `mode: activation` : des `conditions` nommées, une expression `activation` qui les combine, et deux `outcomes` : `active` et `inactive`.
- `block_entries_if_unknown: true` — une donnée de régime manquante bloque les entrées.

Évaluation (passe A, P1-08) : les conditions sont lues sur la séance **D−1** pour la séance D, sur la ligne du SPY (un nom sans préfixe désigne le SPY ; `QQQ.C`, `VIX.C`… les autres séries). Un percentile (`rank_pct`) n'y a pas de sens et est refusé. Pour `noam_situational_awareness`, la passe A calcule la **partie daily** de la SA (VIX, participation des proxys, extension du SPY, paramètres `vix_max`, `participation_min`, `extension_max`) et bloque la séance si une donnée manque ; le multiplicateur final, qui dépend de la note de séance (intraday), est calculé en passes B et C. La SA n'interdit jamais un sens.

### 3. `funnel`

Liste ordonnée d'**étages**. Chaque étage reçoit la population de l'étage précédent.

```yaml
funnel:
  stages:
    - id: scans                    # étage de découverte : union de branches
      kind: union                  # union = OU entre branches, ET à l'intérieur d'une branche
      cadence: daily               # daily | weekly (calculé après la dernière séance de la semaine)
      branches:
        - id: momentum_6m
          when: "rank_pct(PERF126) >= 90 AND C > 1"
          valid_sessions: 5        # le titre reste candidat N séances sans réapparaître
        - id: power_consolidation
          when: "NR7 AND V > 90000"
          valid_sessions: 5
    - id: structure                # étage de filtre : toutes les conditions (ET)
      kind: filter
      all:
        - "C > AVGC20 AND C > AVGC50 AND C > AVGC200"
        - "AVGC20 > AVGC50 AND AVGC50 > AVGC200"
        - "ADR20 >= 4"
        - "EXT50 < 5"
    - id: rank                     # étage de classement et de troncature
      kind: rank
      by: ["-QG_SCORE", "-MOM_RATING", "instrument_id"]
      max_size: 300                # taille maximale de la liste ACTIONNABLE
  levels:                          # niveaux figés à D−1 transmis à l'entrée
    pivot: "base_high(5, 20, 15)"  # borne haute de la base la plus longue admissible
```

Critères d'un étage `filter` : une chaîne, ou `{ id, when, label }` pour nommer le critère (`TEC-002`…). Sans `id`, le critère prend l'identifiant `<étage>.<position>` (`structure.1`). Les identifiants sont uniques dans l'entonnoir : la passe A enregistre, pour chaque titre de la watchlist et chaque séance, la liste des critères FAUX et celle des critères INCONNUS (D65), tous critères confondus et pas seulement jusqu'au premier échec.

`bonus` (facultatif dans un étage `filter`) : conditions non éliminatoires qui ajoutent des points (`points`, 1 par défaut). La clé `BONUS` d'un étage `rank` classe sur la somme des points (`"-BONUS"` : le plus de points d'abord).

Lecture par la passe A (P1-08) :
- l'étage `union` est le premier et le seul ; un titre n'est candidat en D que s'il est dans l'univers de D, et une détection n'est retenue que si le titre était dans l'univers de la séance évaluée ;
- branche `cadence: daily` : détectée après chaque clôture, candidate les `valid_sessions` séances suivantes ; `cadence: weekly` : détectée après la dernière séance de la semaine, candidate jusqu'à la fin de semaine suivante (au plus `valid_sessions` séances) ; `at: open` : évaluée à 09:30 sur la ligne de D−1 et l'Open officiel de D, candidate à partir de D pendant `valid_sessions` séances (avec 1 : la séance D seulement) ;
- `retention` : à chaque vérification, un membre qui expire reste une période de plus si `keep_while` est vrai et si moins de `max_sessions_without_detection` séances ont passé depuis sa dernière détection ; une nouvelle détection par une branche de même cadence remplace les membres maintenus (comme SCN-006) ;
- les étages `filter` lisent la ligne de **D−1** (un étage `at: open` lit aussi l'Open de D) ; une valeur manquante est INCONNUE et élimine ;
- les seuils `price_min` et `dollar_volume_min` (sur `liquidity_window` séances) de l'`universe` sont des critères d'achat (MAR-002) : ils forment l'étage `tradable`, placé avant le premier étage `rank`, et ne changent pas la population des percentiles (l'univers MAR-001) ;
- `rank` : tri par clés (`-X` décroissant, valeurs manquantes en dernier, `instrument_id` ajouté en dernier départage s'il manque), puis troncature à `max_size` ;
- les `levels` sont lus sur la ligne de D−1 et figés pour la séance D.

`retention` (facultatif dans un étage `union`) : règle de maintien des candidats au-delà de `valid_sessions`. Deux modes : `fixed` (sortie après `valid_sessions` séances sans redétection) ou `hysteresis` (maintien tant qu'une condition plus souple que l'entrée reste vraie). Exemple, profil de référence NOAM (SPEC SCN-006) :

```yaml
      retention:
        mode: hysteresis
        applies_to: [weekly]              # branches concernées (cadence)
        keep_while: "rank_pct(MOM) >= 80 AND C > AVGC20 AND AVGC20 > AVGC50 AND AVGC50 > AVGC200 AND ADR20 > 4 AND AVGV90 > 500000"
        check: weekly                     # vérification en fin de semaine
        max_sessions_without_detection: 20
```

### 4. `entry`

```yaml
entry:
  triggers:                        # OU entre déclencheurs ; un seul trade par symbole à la fois
    - type: opening_range_breakout
      or_minutes: 5
      buffer_ticks: 1
      above_level: pivot
    - type: level_breakout
      level: pivot
      after_minutes: 5
      require_fresh_cross: true    # pas de poursuite d'un prix déjà au-dessus
  filters:                         # expressions intraday, toutes vraies au signal
    - "price > VWAP"
    - "rvol_ok(RVOL_DAY, minutes_since_open, MKT_CAP)"
    - "(price - stop) / ATR_D1 <= 0.60"
  window: { first_minute: 5, last_minute_before_close: 30 }
  initial_stop: { type: lod, buffer_ticks: 1 }   # lod | atr_multiple | swing_high | swing_low | expression
```

`swing_high` et `swing_low` prennent un `level` figé par le funnel (ex. `MAXH5`). `daily_level_break` prend un `level` et un `side` (`above` ou `below`).

Types de déclencheurs disponibles : `opening_range_breakout`, `level_breakout`, `opening_range_breakdown` (short), `level_breakdown` (short), `daily_next_open`, `daily_level_break` (stratégies daily, entrée sur cassure du plus haut ou plus bas de la veille).

### 5. `risk`

```yaml
risk:
  sizing: { type: risk_pct_equity, base_pct: 1.0, apply_regime_multiplier: true, cap_pct: 2.5 }
  drawdown_ladder: { enabled: true, rates_pct: { START: 1, DD1: 0.5, DD2: 0.25, DD3: 0.125, DD4: 0.0625 },
                     down_after_consecutive_losses: 2, down_after_loss_debt_R: 4,
                     up_after_recovery_R: 6, up_min_wins: 3 }
  exceptional_permission: { enabled: false }     # MM-009
  tranches: { stops: [0.3333, 0.6667, 1.0], min_qty_for_tranches: 3 }
  portfolio_caps: { gross_exposure_pct: 100, symbol_exposure_pct: 20, aggregate_stop_risk_pct: 3 }
```

### 6. `management`

Liste ordonnée de règles ; l'ordre de priorité des événements simultanés suit EXE-005 (protections, earnings, tendance, J4, 3R, extensions).

Règles disponibles :

| Règle | Paramètres principaux |
|---|---|
| `move_stops_to_be` | `at_R` (seuil en R_prix) ou `after` (après une autre règle), `tranches` (lesquelles) |
| `partial_at_R` | `at_R`, `pct_of_remaining`, `once` |
| `review_on_day` | `day` (ex. 4 pour J4), `at` (fin de la première bougie 5 min), actions conditionnelles (TG-004) |
| `partial_at_extension` | `levels` (ex. [8, 9, 10, 11]), `pct_of_remaining`, `from_day` |
| `exit_on_close_condition` | `expression` daily évaluée à la clôture, `execute: next_open` |
| `trailing_atr` | `atr`, `multiple`, `reference` (plus haut ou plus bas depuis l'entrée) |
| `time_exit` | `sessions`, `execute` |

Pour un short, les seuils en R se lisent à la baisse et les stops ne peuvent que descendre.

### 7. `account_rules`

Durcissements facultatifs des hard rules globales (`config/hard_rules.yaml`). Le validateur **rejette** toute valeur plus permissive. Exemple : `max_new_positions_per_session: 2`.

### 8. `execution`

```yaml
execution:
  entry_order: { type: limit_after_trigger, band: "min(0.001 * trigger, 0.10 * D)", timeout_s: 5 }
  slippage: { model: liquidity_tiers, tiers_bps: [[100e6, 5], [20e6, 10], [0, 20]], min_usd: 0.01 }
  commission: { model: per_order, usd: 1.5 }
  borrow_fee_annual_pct: 0          # short uniquement
  max_cost_to_risk: 0.20
```

### 9. `research`

```yaml
research:
  benchmark: SPY
  periods:
    warmup_sessions: 252
    train:      { from: 2018-01-01, to: 2022-12-31 }   # entraînement : runs libres
    test:       { from: 2023-01-01, to: 2024-12-31 }   # chaque run incrémente le compteur d'essais
    validation: { from: 2025-01-01, to: 2026-12-31 }   # verrouillée : run seulement avec --unlock-validation
  tunable:                          # seuls paramètres que l'on s'autorise à faire varier
    - { path: "funnel.stages[1].all[3]", values: ["EXT50 < 4", "EXT50 < 5", "EXT50 < 6"] }
  max_trials: 20
  initial_capital_usd: 10000
```

Périodes (D62, remplace D23) : les trois périodes ne se chevauchent pas. On explore sur l'**entraînement** ; un run qui touche le **test** compte comme un essai de la famille (plafond `max_trials`) ; un run qui touche la **validation** est refusé sans `--unlock-validation`, et chaque déverrouillage est journalisé. Premier verdict d'une stratégie : entraînement, puis test.

## 3. Mono-ticker, multi-ticker, long et short

- **Multi** : `universe.type: us_equities` + un `funnel` complet.
- **Mono** : `universe.type: fixed_symbols` ; le `funnel` peut se réduire à un étage `filter` qui exprime la condition d'activation.
- **Short** : `meta.direction: short`. Les blocs vérifient la cohérence (stop au-dessus de l'entrée, déclencheurs `*_breakdown`, frais d'emprunt). R_prix = stop − entrée.

## 4. Langage d'expressions (style TC2000)

Les conditions sont des chaînes compilées en expressions Polars. Elles sont évaluées pour chaque titre, sur la **dernière séance close** (D−1 pour une entrée en D).

### Champs et décalages

| Syntaxe | Sens |
|---|---|
| `O H L C V` | Open, High, Low, Close (séance normale, clôture officielle) et volume consolidé de la journée |
| `V_RTH` | Volume de la séance normale seule (09:30–16:00), utilisé pour le RVOL ; `AVGV_RTH50` = sa moyenne |
| `C25` | Clôture il y a 25 séances (idem `H5`, `V1`…) |
| `SPY.C`, `QQQ.AVGC20`, `VIX.C`… | Séries de référence : tout champ ou indicateur préfixé par le symbole |

Un booléen vaut 1 ou 0 dans une addition : `(SPY.C > SPY.AVGC20) + (QQQ.C > QQQ.AVGC20)` compte les conditions vraies.

### Indicateurs intégrés (D26, D27, DEC 01)

| Syntaxe | Définition |
|---|---|
| `AVGC50`, `AVGV50`, `AVGH20`… | SMA du champ sur N séances |
| `XAVGC21` | EMA sur N séances |
| `MAXH252`, `MINL20` | Plus haut ou plus bas sur N séances (séance courante incluse) |
| `ATR14` | SMA du True Range sur 14 séances |
| `ADR20` | Moyenne de 100 × (H/L − 1) sur 20 séances, en % |
| `RSI14` | RSI de Wilder |
| `PERF126` | 100 × (C / C126 − 1) |
| `MOM` | (C − C21)/C21 + (C − C63)/C63 + (C − C126)/C126 |
| `RSL` | C / SPY.C ; `RS25` = 100 × (RSL / RSL25 − 1) |
| `EXT50` | ((C − AVGC50)/AVGC50 × 100) / ((ATR14/C) × 100) |
| `DVOL20` | Moyenne de C × V sur 20 séances |
| `NR7` | Amplitude H − L strictement la plus faible des 7 dernières séances |
| `MKT_CAP` | Capitalisation connue à la date (P2 ; inconnue → filtres concernés en `UNKNOWN`) |
| `MOM_RATING` | Percentile sur l'univers de la moyenne de PERF21, PERF63, PERF126 (MOM-002) |
| `QG_SCORE` | Moyenne Quality / Growth (P2) ; inconnu → 50 pour le classement seulement (FON-009) |

### Fonctions

`sma(x, n)`, `ema(x, n)`, `ref(x, n)`, `max(x, n)`, `min(x, n)`, `slope(x, n)` = x / ref(x, n) − 1, `rank_pct(x)` (percentile sur l'univers du jour), `count(cond, n)`.

`least(a, b, …)` et `greatest(a, b, …)` : plus petite et plus grande de plusieurs valeurs **de la même séance** (à ne pas confondre avec `min(x, n)` et `max(x, n)`, glissants sur n séances) ; inconnu si une valeur l'est.

Bases (CON-001, TEC-007) : `base_high`, `base_low`, `base_len`, `base_impulse`, `base_updown`, tous avec les arguments `(min_len, max_len, max_range_pct[, impulse_window, impulse_min_pct])`, par défaut `impulse_window = 20` et `impulse_min_pct = 15`.
- La base retenue est la plus longue fenêtre de `min_len` à `max_len` séances qui se termine à la séance évaluée et qui est admissible : amplitude 100 × (max H / min L − 1) ≤ `max_range_pct`, et impulsion ≥ `impulse_min_pct` sur les `impulse_window` séances qui la précèdent.
- `max_range_pct` est un nombre, ou une valeur sans dimension lue à la séance évaluée : `base_len(5, 25, least(4 * ADR20, 35))` (variante V1 de D66). Un prix y est refusé.
- `base_high` en donne le pivot ; `base_len` vaut 0 sans base.
- `base_updown` est le volume moyen des séances haussières divisé par celui des séances baissières, sur les 20 séances avant la base.

Divergence (TEC-005) : `bear_div(left, right, rsi_delta, max_age)`.
- Un sommet pivot est un High strictement supérieur aux `left` Highs qui le précèdent et aux `right` qui le suivent ; il n'est utilisable qu'une fois ces `right` séances closes.
- La divergence est vraie quand, entre les deux derniers pivots, le second High est plus haut et son RSI14 plus bas d'au moins `rsi_delta`, et que le second pivot a moins de `max_age` séances.

Les arguments numériques des fonctions s'écrivent en clair (`sma(C, 20)`, pas `sma(C, n)`).

Vérification d'une expression : `uv run noam features check "C > AVGC20 AND rank_pct(MOM) >= 90"`.

### Opérateurs

`+ - * /`, `> >= < <= == !=`, `AND OR NOT` (insensibles à la casse), parenthèses. Comparaisons strictes par défaut, comme dans la SPEC.
- Une chaîne `a > b > c` vaut `a > b AND b > c`.
- Les comparaisons tolèrent un écart relatif de 1e−9, pour que les égalités de la SPEC résistent aux arrondis.
- Une valeur manquante rend la condition `UNKNOWN`, qui bloque un filtre obligatoire ; `FAUX AND UNKNOWN` vaut `FAUX`.
- Les niveaux en dollars sont ceux de la séance évaluée (ADR 0009 et 0013).

### Espace intraday (filtres d'entrée uniquement)

`price`, `VWAP`, `RVOL_DAY`, `OR_HIGH`, `OR_LOW`, `LOD`, `HOD`, `minutes_since_open`, `gap_pct`, `stop`, `ATR_D1`, `ADR_D1`, plus les niveaux figés du funnel (`pivot`…). Le validateur interdit ces noms dans les étages daily (anti fuite du futur). Dans un filtre d'entrée, un nom daily (`ATR14`) désigne sa valeur figée à D−1 ; les fonctions de série y sont refusées.

### Espace d'ouverture (`at: open`)

Un étage marqué `at: open` est évalué à 09:30 sur la ligne de D−1. Il peut lire en plus `gap_pct` = 100 × (O / C1 − 1), où O est l'ouverture officielle de la séance D. C'est le cas du scan Gap SCN-003 (décision du propriétaire du 2026-12-13). Les autres noms intraday y restent interdits.

## 5. Règles de validation

`uv run noam strategy validate strategies/<id>` vérifie :

1. Le YAML respecte le schéma (`uv run noam strategy schema` en exporte le JSON Schema) ; les dix sections sont présentes, dans l'ordre ; `meta.id` = nom du dossier.
2. Toutes les expressions se compilent et ne référencent que des champs connus, dans le bon espace (daily, ouverture ou intraday) et avec le bon type (condition ou valeur).
3. Cohérence du sens (long/short) entre déclencheurs, stop initial, gestion, régime et frais d'emprunt.
4. Les niveaux cités par les déclencheurs et les stops existent dans `funnel.levels` ; une règle `after` cite une règle précédente ; les chemins `tunable` existent.
5. `account_rules` n'assouplit aucune hard rule (`config/hard_rules.yaml`, lui-même validé).
6. Les périodes `research` (entraînement, test, validation) ne se chevauchent pas ; l'échauffement couvre la plus longue fenêtre utilisée.
7. `meta.version` a changé si le contenu a changé depuis le dernier run enregistré (comparaison des hashes) : contrôle branché avec le registre des runs (P1-13) ; le hash du contenu est déjà calculé par le validateur.

Erreurs et avertissements donnent l'emplacement (`funnel.stages[1].all[0]`) et un message en français ; le code de sortie est 1 s'il y a au moins une erreur.
