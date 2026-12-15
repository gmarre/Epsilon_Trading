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
  family: noam_breakout_long      # famille du compteur d'essais (D72), obligatoire : voir ci-dessous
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

**Famille (D72).** `meta.family` est déclarée, jamais déduite d'un diff. Toutes les variantes d'une même hypothèse la partagent (les variantes V0 à V3 ont `family: noam_breakout_long`) et toute modification à l'intérieur d'une famille compte comme un essai : nombre, booléen, date, chaîne, liste de scans, type de déclencheur, structure. Changer de famille exige un nouvel identifiant et un README avec l'hypothèse : l'API refuse de changer `meta.family` ou `meta.id` sur place (`PUT /strategies/{id}`) et passe par `POST /strategies`, que l'écran Stratégie propose après un avertissement.

### 1. `universe`

- `type: us_equities` — `exchanges`, `security_types` (common, adr), `exclude` (etf, warrant, spac, otc), `price_min`, `dollar_volume_min`, `liquidity_window`.
- `type: fixed_symbols` — pour les stratégies mono-ticker : `symbols: [QQQ]`.

### 2. `regime`

Calcule, pour chaque instant de décision, un **multiplicateur de taille** et les **sens autorisés**.

- `type: noam_situational_awareness` — formule SA de la SPEC (section 14) ; paramètres : seuil VIX, proxys, extension, note. Hors `params` : `note_watchlist` (`actionable`, ou `scans` : tous les candidats des scans, D81) et `empty_watchlist` (`unknown`, ou `neutral` : parts à 0,5).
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
  context:                         # valeurs affichées avec les candidats, jamais des règles
    base_sessions: "base_len(5, 20, 15)"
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
- `context` (facultatif) : expressions daily lues sur la ligne de D−1 et écrites dans `funnel_log` sous `ctx_<nom>`, à l'échelle de D−1. Elles ne filtrent ni ne classent rien. La vue Marché affiche `ctx_base_sessions` et `ctx_base_depth_adr`.

`watchlist: false` sur une branche (vrai par défaut) : ses candidats suivent l'entonnoir comme les autres, mais n'entrent pas dans la watchlist de la note de séance (titres repérés en séance, D79). Une branche `at: open` n'y entre jamais.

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
      above_level: pivot           # T = max(haut de l'OR, pivot) + 1 tick, dès la fin de l'OR
      against_gap: level_only      # keep | level_only | skip
    - type: level_breakout
      level: pivot
      after_minutes: 5
      require_fresh_cross: true    # pas de poursuite d'un prix déjà au-dessus
  filters:                         # expressions intraday, toutes VRAIES au signal
    - { id: ENT-004, when: "PRICE > VWAP" }
    - "(PRICE - STOP) / ATR_D1 <= 0.60"      # sans id : entry.2
    - id: ENT-002                  # motif journalisé quand le filtre est FAUX (D69)
      when: "(known(MKT_CAP) AND MKT_CAP >= 10000000000) OR RVOL_DAY > 40"
      notes:
        - { id: cap_unknown, when: "NOT known(MKT_CAP)", label: "capitalisation inconnue" }
  window: { first_minute: 5, last_minute_before_close: 30 }
  initial_stop: { type: lod, buffer_ticks: 1 }   # lod | hod | atr_multiple | swing_high | swing_low | expression
```

`swing_high` et `swing_low` prennent un `level` figé par le funnel (ex. `MAXH5`). `daily_level_break` prend un `level` et un `side` (`above` ou `below`).

Types de déclencheurs disponibles : `opening_range_breakout`, `level_breakout`, `opening_range_breakdown` (short), `level_breakdown` (short), `daily_next_open`, `daily_level_break` (stratégies daily, entrée sur cassure du plus haut ou plus bas de la veille). `daily_next_open` n'est pas encore exécuté par la passe B (P2).

**Sémantique (passe B, P1-09, décision D68, ADR 0016).**

- **Seuil.** Chaque déclencheur donne un seuil T par titre et par séance, et la minute à partir de laquelle il est actif :
  - `opening_range_breakout` : T = max(haut de l'OR, niveau) + `buffer_ticks`, actif dès la fin de l'OR (`or_minutes`) ;
  - `level_breakout` et `daily_level_break` : T = niveau ± `buffer_ticks`, actif dès `after_minutes` ;
  - les versions `breakdown` en miroir (bas de l'OR, min, moins le tampon).
  Un tick vaut 0,01 $. T est arrondi au tick, vers le haut pour une cassure par le haut. Une donnée inconnue (aucune barre dans l'OR, niveau absent) : pas de déclencheur ce jour-là.
- **Gap contre le trade** (`against_gap`) : ouverture officielle strictement sous la clôture de la veille pour un long (au-dessus pour un short), à 1e-9 près en relatif.
  - `keep` : l'OR reste utilisé ;
  - `level_only` : le niveau seul, T = niveau + tampon, toujours à partir de la fin de l'OR ;
  - `skip` : aucun déclencheur.
  Une ouverture égale à la clôture n'est pas un gap. Pour Noam : `level_only` (D68, ENT-007).
- **Nouveau franchissement.** Un signal dans la barre m demande que la barre atteigne T (High ≥ T vers le haut, Low ≤ T vers le bas) et que la clôture de la barre précédente soit strictement de l'autre côté de T. Pour la première barre de la séance, on compare à l'ouverture officielle.
  - Cela revient à : réarmement par une clôture minute sous T, puis nouveau passage ; jamais de rattrapage. La barre du signal compte : si elle clôture sous T, le déclencheur est réarmé.
  - Un signal refusé par un filtre ou non exécuté désarme comme les autres.
  - Avec `require_fresh_cross: false`, la première barre de la fenêtre est armée quoi qu'il arrive.
  - Pour une cassure de l'OR, T dépasse toutes les clôtures de l'OR : le déclencheur est toujours armé à la fin de l'OR.
- **Fenêtre.** Une barre peut donner un signal si elle commence :
  - au plus tôt à max(`first_minute`, activation) ;
  - strictement avant `last_minute_before_close` minutes de la clôture (MAR-003 : dernière barre 15:29, ou 12:29 un jour de séance écourtée).
  La barre d'enchère de clôture (16:00) n'est jamais une barre de signal.
- **Plusieurs déclencheurs.** Au plus un signal par barre et par titre : le premier déclencheur de la liste l'emporte. La passe C garde un seul trade par titre à la fois. Une nouvelle entrée le même jour après une sortie est permise et compte pour HR-02.
- **Au signal** :
  - l'entrée estimée `PRICE` est T ;
  - le stop initial est calculé avec l'état connu à l'instant du signal et arrondi au tick, en s'éloignant de l'entrée. Par exemple `lod` = plus bas du jour − tampon ;
  - chaque filtre vaut VRAI, FAUX ou INCONNU. Le signal n'est accepté que si tous sont VRAIS.
  - Les filtres prennent un `id` facultatif, par défaut `entry.<rang>` : les refus sont journalisés par identifiant.
  - Un filtre peut porter des `notes` (`id`, `when`, `label`) : quand le filtre est FAUX, l'id de la première note VRAIE est journalisé dans la colonne `r:<id du filtre>` (motif du refus, D69). Une note ne change jamais le statut du filtre.
- **Ordre** (EXE-003). Limite = T + bande pour un long (T − bande pour un short), la bande étant la formule `execution.entry_order.band`. Le backtest exécute à l'Open de la minute m + 1 s'il est dans la limite. Sinon le signal est journalisé `not_filled`, y compris quand la minute suivante n'a pas de barre ou que le signal tombe dans la dernière minute. Un ordre `market` exécute à l'Open suivant sans limite.
- **Qualité (D63).** Un signal est marqué (`flagged`) quand son seuil, sa barre de signal ou son stop vient d'une barre corrigée par le filtre de bad ticks ou exemptée de ce filtre : barre de 09:30, ou reprise après une suspension de 5 minutes ou plus.

### 5. `risk`

```yaml
risk:
  sizing: { type: risk_pct_equity, base_pct: 1.0, apply_regime_multiplier: true, cap_pct: 2.5 }
  drawdown_ladder: { enabled: true, rates_pct: { START: 1, DD1: 0.5, DD2: 0.25, DD3: 0.125, DD4: 0.0625 },
                     down_after_consecutive_losses: 2, down_after_loss_debt_R: 4,
                     up_after_recovery_R: 6, up_min_wins: 3, neutral_band_R: 0.1, shadow_trades: true,
                     role: companion }
  exceptional_permission: { enabled: false }     # MM-009
  tranches: { stops: [0.3333, 0.6667, 1.0], min_qty_for_tranches: 3 }
  portfolio_caps: { gross_exposure_pct: 100, symbol_exposure_pct: 20, aggregate_stop_risk_pct: 3 }
  priority: ["-QG_SCORE", "-MOM_RATING", "instrument_id"]   # EXE-005
```

Lecture par la passe C (P1-11, ADR 0024) :

- **Budget de risque** (MM-005) : equity × min(taux × SA, `cap_pct`) %. Le taux est celui du palier défensif courant si `drawdown_ladder.enabled`, sinon `base_pct`. Le budget couvre le risque et les coûts estimés (commissions et slippage).
- **Paliers** (MM-004, MM-008) : dette de pertes L = max(0, L − r) après chaque trade clos. On descend d'un palier dès que L ≥ `down_after_loss_debt_R` ou après `down_after_consecutive_losses` pertes de suite. On remonte d'un palier après `up_after_recovery_R` R de gains et au moins `up_min_wins` gains à ce palier. Les compteurs repartent de zéro à chaque changement de palier.
- **Résultat nul** (`neutral_band_R`, D76) : un r compris entre −`neutral_band_R` et +`neutral_band_R` n'est ni une perte ni un gain. Il remet à zéro les pertes consécutives et casse la série gagnante. La dette de pertes utilise r tel quel. Par défaut 0, donc pas de bande.
- **Trades à blanc** (`shadow_trades`, D76, ADR 0025) : un signal refusé seulement par le budget ou par le contrôle des coûts du palier courant est suivi sans capital sur son chemin à trois stops. Son r compte pour les paliers. Par défaut `false`.
- **Rôle des paliers** (`role`, D77, ADR 0026) : `reference` (par défaut) : les paliers dimensionnent le portefeuille de référence. `companion` : le portefeuille de référence tourne en risque constant (`base_pct`, paliers désactivés) ; le profil défensif (paliers et trades à blanc) est simulé à côté sur les mêmes signaux, écrit dans `defensive/` et rapporté pour comparaison (EXE-008), jamais utilisé pour le verdict.
- **MM-009** (`exceptional_permission`) : codée, ses paramètres par défaut sont ceux de la SPEC, désactivée chez Noam (D12).
- **Tranches** (MM-006) : trois stops si Q ≥ `min_qty_for_tranches`, sinon un stop unique. Si le contrôle des coûts (`execution.max_cost_to_risk`) refuse le montage à trois stops, la passe C essaie 2 puis 1 action sur un stop unique. Avec `tranches.cost_fallback: final_stop` (profil REPLI_STOP_FINAL, MM-007), elle met plutôt toute la quantité sur le stop final. `tranches.merge_equal_stops: true` (D80) : les stops de même prix forment un seul ordre, donc une seule commission (faux par défaut : un ordre par tranche).
- **Plafonds** (EXP-006) : contrôlés avant chaque nouvel ordre seulement. Le risque agrégé se mesure depuis le prix d'entrée : Σ q × max(0, E − stop). Un trade libre compte 0 (D75).
- **`priority`** (EXE-005) : ordre des signaux d'un même instant. Liste de noms daily (lus à D−1) avec un `-` pour un ordre décroissant ; une valeur inconnue passe en dernier. `instrument_id` départage toujours en dernier. Ce n'est pas le rang `BONUS` de la passe A.

### 6. `management`

Liste ordonnée de règles, exécutée par la passe B (ADR 0021). L'ordre de priorité des événements simultanés suit EXE-005 :

1. protections ;
2. earnings (HR-05) ;
3. sortie de tendance ;
4. réexamen ;
5. objectif en R ;
6. paliers d'extension croissants.

Conventions :

- **J1** est la séance du fill. `from_day` et `to_day` (J inclus) bornent les jours où une règle s'applique.
- **Niveaux** : E est le prix d'entrée avec le slippage ×1, R_prix = E − stop initial et BE = E.
- **Stops** : un stop n'est jamais abaissé. Un déplacement de stop compte à partir de la barre suivante. Un stop relevé au-dessus du prix courant vend à ce prix (EXE-001).
- **Ordres limites** de vente (`partial_at_R`, `partial_at_extension`) : posés à l'avance. Ils s'exécutent au niveau si le High le dépasse de `through_ticks` tick(s), ou à l'Open si la minute ouvre au-delà. Jamais dans une barre qui a touché un stop (cas défavorable).

Règles disponibles :

| Règle | Paramètres principaux |
|---|---|
| `move_stops_to_be` | `at_R` (seuil touché par le High, en R_prix) ou `after` (type d'une règle placée avant : dès sa première exécution) ; `tranches` (numéros, 1 = stop le plus proche ; tous si absent) ; `select` : `by_design` (les tranches nommées encore actives, D73) ou `nearest_active` (les n stops actifs les plus hauts) ; `layouts` : `tranches` et/ou `single` ; `from_day`, `to_day` |
| `partial_at_R` | `at_R`, `pct_of_remaining`, `once` (sinon reposé après une clôture sous le niveau), `through_ticks` (1), `from_day`, `to_day` |
| `review_on_day` | `day` (4 pour J4), `at_minute` (5 : décision sur la clôture de 09:34, actions à l'Open de 09:35), `actions` : liste ordonnée `{ when, partial_pct, stops_to_be, stops_to_day_low, buffer_ticks, exit }`, la première dont `when` est vrai s'applique ; une action sans effet garde le trade. `when` est une condition sur `GAIN_R` (gain du dernier prix en R_prix), `GAIN_PCT`, `STOPPED` (un stop du trade a été exécuté) et `DAY`. `stops_to_day_low` (D79) : stops restants au plus bas de la séance connu au réexamen − `buffer_ticks` ticks, jamais abaissés |
| `partial_at_extension` | `levels` (croissants, ex. [8, 9, 10, 11]), `pct_of_remaining`, `average` (AVGC50) et `atr` (ATR14) lus à D−1, `through_ticks`, `from_day`. EXT = (P − A) × P / (A × ATR) (DEC 01) ; long seulement |
| `exit_on_close_condition` | `expression` daily évaluée à la clôture, `execute: next_open` (Open officiel suivant) ou `close`, `from_day` |
| `opening_range_stop` | `expression` daily lue à la clôture d'un trade free (tous les stops au BE ou au-dessus) ; vraie, elle arme la séance suivante : après les `or_minutes` premières minutes, stop de toute la position à leur plus bas − `buffer_ticks` ticks (au moins les stops en place) jusqu'à la clôture. `managed_by: software` : pas d'ordre chez le courtier (D80) |
| `trailing_atr` | `atr` (de D−1), `multiple`, `reference` (plus haut ou plus bas depuis l'entrée), recalculé à chaque minute |
| `time_exit` | `sessions` (J1 compté), `execute` |

Les tranches viennent de `risk.tranches` : un stop à E − f × D par fraction f de `stops` (la dernière vaut 1, le stop final), quantités floor(Q / n) et le reste sur le stop final. Sous `min_qty_for_tranches` actions, un stop final unique. La passe B calcule les deux montages (`tranches` et `single`) ; la passe C choisit selon la quantité.

Pour un short, les seuils en R se lisent à la baisse et les stops ne peuvent que descendre.

### 7. `account_rules`

Durcissements facultatifs des hard rules globales (`config/hard_rules.yaml`). Le validateur **rejette** toute valeur plus permissive. Exemple : `max_new_positions_per_session: 2`.

### 8. `execution`

```yaml
execution:
  entry_order: { type: limit_after_trigger, band: "min(0.001 * trigger, 0.10 * D)", timeout_s: 5 }
  slippage: { model: liquidity_tiers, tiers_bps: [[100e6, 5], [20e6, 10], [0, 20]], min_usd: 0.01 }
  commission: { model: ibkr_fixed }  # D76 ; ou { model: per_order, usd: 1.5 } (D21)
  borrow_fee_annual_pct: 0          # short uniquement
  max_cost_to_risk: 0.20
  participation_max_pct: 1          # facultatif : Q ≤ 1 % du volume de la barre du fill
```

- `commission` : `per_order` (montant fixe `usd` par ordre exécuté) ou `ibkr_fixed` (D76). Le second vaut, par ordre, max(`min_usd` 1,00 ; `per_share_usd` 0,005 × actions), plafonné à `max_pct_of_value` 1 % de la valeur de l'ordre. Une vente ajoute `sec_fee_rate` (0,0000206) × valeur et `finra_taf_per_share` (0,000195) × actions.
- `max_cost_to_risk` (EXE-004, D75, D76) : les commissions prévues (l'entrée et un ordre de vente par stop, chacun selon le modèle) divisées par Σ q × (limite − stop) ne dépassent pas ce ratio. Le slippage estimé n'entre pas dans ce ratio, mais il compte dans le budget et dans R_monétaire.
- `participation_max_pct` (D75) : à l'entrée, Q est plafonnée à ce pourcentage du volume de la minute du fill, et le reste est annulé. Les tranches et le contrôle des coûts sont recalculés sur la Q plafonnée. Sous une action, l'entrée est refusée. Les sorties ne sont pas plafonnées, mais les dépassements sont comptés.

`band` est une formule en `trigger` (le seuil T) et `D` (la distance entre T et le stop initial). Elle peut utiliser des nombres, `+ - * /`, et `min` / `max` de deux valeurs ou plus. Le validateur refuse tout autre nom. La limite de l'ordre est T + bande pour un long : `min(0.001 * trigger, 0.10 * D)` donne la limite de EXE-003. Par exemple, T = 100 et D = 3 donnent 100,10 (V19).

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

Périodes (D62, remplace D23) : les trois périodes ne se chevauchent pas. On explore sur l'**entraînement** ; un run qui touche le **test** et produit des résultats chiffrés compte comme un essai de la famille `meta.family` (plafond `max_trials`) ; un run qui touche la **validation** est refusé sans `--unlock-validation`, et chaque déverrouillage est journalisé. Premier verdict d'une stratégie : entraînement, puis test.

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
| `MKT_CAP` | Capitalisation point-in-time (D69, D70) : nombre d'actions du dernier dépôt 10-Q, 10-K, 20-F ou 40-F connu à la séance (dei:EntityCommonStockSharesOutstanding, date de dépôt ≤ séance) × clôture de la séance ; nombre ramené à l'échelle de la séance malgré les splits ; inconnue sans dépôt (`noam data build-shares`) ou si ce dépôt a plus de 180 jours (10-Q) ou 550 jours (rapport annuel), selon FON-001 |
| `MOM_RATING` | Percentile sur l'univers de la moyenne de PERF21, PERF63, PERF126 (MOM-002) |
| `QG_SCORE` | Moyenne Quality / Growth (P2) ; inconnu → 50 pour le classement seulement (FON-009) |

### Fonctions

`sma(x, n)`, `ema(x, n)`, `ref(x, n)`, `max(x, n)`, `min(x, n)`, `slope(x, n)` = x / ref(x, n) − 1, `rank_pct(x)` (percentile sur l'univers du jour), `count(cond, n)`, `abs(x)`.

`known(x)` : VRAI quand x a une valeur à la séance, FAUX sinon ; jamais inconnu. Sert à écrire une règle qui s'applique faute de donnée : `known(MKT_CAP) AND MKT_CAP >= 10000000000` vaut FAUX, pas INCONNU, sans capitalisation (D69).

`least(a, b, …)` et `greatest(a, b, …)` : plus petite et plus grande de plusieurs valeurs **de la même séance** (à ne pas confondre avec `min(x, n)` et `max(x, n)`, glissants sur n séances) ; inconnu si une valeur l'est.

Bases (CON-001, TEC-007) : `base_high`, `base_low`, `base_len`, `base_impulse`, `base_updown`, tous avec les arguments `(min_len, max_len, max_range_pct[, impulse_window, impulse_min_pct])`, par défaut `impulse_window = 20` et `impulse_min_pct = 15`.
- La base retenue est la plus longue fenêtre de `min_len` à `max_len` séances qui se termine à la séance évaluée et qui est admissible : amplitude 100 × (max H / min L − 1) ≤ `max_range_pct`, et impulsion ≥ `impulse_min_pct` sur les `impulse_window` séances qui la précèdent.
- `max_range_pct` est un nombre, ou une valeur sans dimension lue à la séance évaluée : `base_len(5, 25, least(4 * ADR20, 35))` (variante V1 de D66). Un prix y est refusé.
- `base_high` en donne le pivot ; `base_len` vaut 0 sans base.
- `base_updown` est le volume moyen des séances haussières divisé par celui des séances baissières, sur les 20 séances avant la base.
- `base_mean(x, min_len, max_len, max_range_pct[, …])` est la moyenne de `x` sur toutes les séances de la base ; `base_before(x, …)` est la valeur de `x` à la dernière séance avant la base. Exemple (D81) : `base_mean(V, 5, 20, 15) <= 0.70 * base_before(sma(V, 20), 5, 20, 15)`. Inconnu sans base.

Structure (TEC-001) : `rising_pivots(left, right, window)` est vrai quand, dans les `window` dernières séances, les deux derniers sommets pivots et les deux derniers creux pivots sont strictement croissants ; moins de deux pivots de chaque sorte : faux.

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

Valeurs au signal, dans la barre m (conventions validées le 2026-12-13, ADR 0016) :

| Nom | Valeur |
|---|---|
| `PRICE` | entrée estimée = seuil T du déclencheur |
| `VWAP` | Σ((H + L + C) / 3 × V) / ΣV des barres minute de séance **avant** m (inconnu sans volume) |
| `RVOL_DAY` | 100 × volume cumulé des barres avant m / `AVGV_RTH50` de D−1 (ENT-001) |
| `LOD`, `HOD` | plus bas / plus haut des barres avant m et de l'Open de m |
| `OR_HIGH`, `OR_LOW` | extrêmes des `or_minutes` premières minutes, connus à partir de la fin de l'OR |
| `minutes_since_open` | minutes entre l'ouverture et le début de m |
| `gap_pct` | 100 × (ouverture officielle de D / clôture de D−1 − 1), prix ajustés |
| `stop` | stop initial estimé au signal |
| `ATR_D1`, `ADR_D1` | ATR14 et ADR20 de D−1 |
| `MKT_CAP` | capitalisation de D−1 (voir les indicateurs intégrés) |

Les niveaux et les valeurs figés à D−1 sont convertis à l'échelle de D par (F(D) / F(D−1))^e. Ici F est le facteur d'ajustement de `daily_adj` et e l'exposant de split de leur programme : −1 pour un prix, +1 pour un volume. Les barres minute sont les prix bruts de D.

Logique à trois valeurs : `MKT_CAP >= 10000000000 OR (… AND RVOL_DAY > 40)` vaudrait INCONNU quand la capitalisation est inconnue et le RVOL insuffisant. D69 veut FAUX : la fiche de Noam écrit donc `(known(MKT_CAP) AND MKT_CAP >= 10000000000) OR …`, et la note `cap_unknown` distingue ce refus (ENT-002, V05). Le filtre est appliqué quand la capitalisation est inconnue.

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
7. `meta.version` a changé si le contenu a changé (comparaison des hashes) : le registre des runs refuse un run quand un run de la même stratégie et de la même version a été fait avec un autre contenu (P1-13, ADR 0028). Le hash du contenu est calculé par le validateur.

Erreurs et avertissements donnent l'emplacement (`funnel.stages[1].all[0]`) et un message en français ; le code de sortie est 1 s'il y a au moins une erreur.
