# Fixtures de l'API factice (P1-15, P1-16)

L'API factice lit ces fichiers JSON à travers `FixtureNoamApi`
(`lib/core/api/fixture_noam_api.dart`), derrière l'interface `NoamApi`. Elle sert aux tests et
à `flutter run -d chrome --dart-define=NOAM_API=fixtures`. Par défaut, l'application lit l'API
locale (`HttpNoamApi`, P1-14, ADR 0019) à l'adresse `--dart-define=API_BASE_URL=...`
(`http://127.0.0.1:8000` par défaut ; `/api` sur le VPS, relatif à la page, WebSocket en `ws` ou
`wss` selon la page).

Le schéma `app/openapi.json` fait foi. Un test du backend (`tests/unit/api/test_contract.py`)
valide les fixtures des ressources servies contre les modèles de l'API. L'API locale sert
tout (ADR 0019, 0020 et 0029), sauf :

- le **diagnostic** (P1-18) : contrat **accepté** plus bas (ADR 0023, D74), calculs à venir ;
- le **rejeu d'un trade** et le **régime dans le temps** : contrats **proposés** plus bas
  (ADR 0103) ;
- les lectures du **laboratoire** : contrats **proposés** plus bas (ADR 0104). Les étiquettes
  de la revue, elles, sont servies.

D'ici là, `HttpNoamApi` répond « pas encore servi » et seule l'API factice les montre.

**Toutes les données sont d'illustration** : trades, equity et barres synthétiques, produits
par `tool/generate_fixtures.dart` à partir de graines fixes. Ce ne sont ni des données de
marché ni des résultats de backtest. Elles imitent quand même le déterminisme du moteur : les
runs terminés 125, 127 et 128 (même stratégie, mêmes données) prennent les mêmes trades là où
leurs périodes se recouvrent. 125 est 128 arrêté fin 2022, 127 est 128 avec les coûts doublés.
Pour régénérer :

```powershell
cd app
dart run tool/generate_fixtures.dart
dart run tool/generate_lab_fixtures.dart   # laboratoire, après le premier
```

Exceptions, qui ne sont pas inventées :

- les stratégies (`strategies.json`, `strategies/{id}.json`) sont lues dans les vrais fichiers
  `strategies/<id>/strategy.yaml` du dépôt par le même outil (les dossiers `_drafts` et
  `_template` sont ignorés, D32) ;
- le JSON Schema du format (`strategy_schema.json`) est celui du backend, que l'outil ne
  touche pas. Le régénérer après un changement de `strategy/schema.py` :

```powershell
cd backend
uv run noam strategy schema -o ../app/assets/fixtures/api/strategy_schema.json
```

## Correspondance endpoint → fichier

| Endpoint (ARCHITECTURE §7) | Fichier |
|---|---|
| `GET /runs` | `api/runs.json` |
| `GET /runs/{id}` | `api/runs/{id}.json` |
| `GET /runs/{id}/trades` | `api/runs/{id}.trades.json` |
| `GET /runs/{id}/equity` | `api/runs/{id}.equity.json` |
| `GET /runs/{id}/trades?profile=defensive` | `api/runs/{id}.defensive.trades.json` |
| `GET /runs/{id}/equity?profile=defensive` | `api/runs/{id}.defensive.equity.json` |
| `GET /runs/{id}/funnel` | `api/runs/{id}.funnel.json` |
| `GET /instruments/{id}/bars?tf=1d` | `api/instruments/{id}.bars_1d.json` (`:` remplacé par `_`) |
| `GET /strategies` | `api/strategies.json` |
| `GET /strategies/{id}` | `api/strategies/{id}.json` |
| `GET /strategies/schema` | `api/strategy_schema.json` |
| `GET /market/sessions` | `api/market/sessions.json` |
| `GET /market/sessions/{date}` | `api/market/sessions/{date}.json` |
| `GET /strategies/{id}/sensitivity` | `api/strategies/{id}.sensitivity.json` |
| `GET /instruments?q=` | `api/instruments.json` (filtré par l'API factice) |
| `GET /instruments/{id}` | `api/instruments/{id}.json` |
| `GET /instruments/{id}/bars?tf=&prices=` | `api/instruments/{id}.bars_{tf}.json` (échelles dérivées par l'API factice) |
| `GET /data/status` | `api/data/status.json` |
| `POST /data/verify` | réponse simulée par l'API factice |
| `GET /runs/compare?ids=` | calculé par l'API factice à partir de `api/runs/{id}.json` |
| `GET /runs/{id}/verdict` | `api/runs/{id}.verdict.json` (run 125 seulement) |
| `GET /runs/{id}/diagnostic` (proposé) | `api/runs/{id}.diagnostic.json` (run 125 seulement) |
| `POST /runs/{id}/diagnostic/variants` (proposé) | simulé par l'API factice (jobs simulés) |
| `GET /runs/{id}/trades/{trade_id}/replay?profile=` (proposé) | `api/runs/{id}.trade_{trade_id}.replay.json` (runs 125 et 128 ; trades 0013, 0026, 0035, 0042 ; risque constant) |
| `GET /runs/{id}/regime` (proposé) | `api/runs/{id}.regime.json` (runs 125 et 128) |
| `GET /lab/dataset`, `/lab/measures/{key}`, `/lab/correlations`, `/lab/regime`, `/lab/candidates` (proposés) | calculés par l'API factice à partir de `api/lab/candidates_v1.json` |
| `GET /lab/days/{instrument_id}/{session}` (proposé) | `api/lab/days/{session}_{ticker}.json` (séances à étiqueter, `pivot5`, `ent`) |
| `GET /lab/review/{session}` (proposé) | `api/lab/review/{session}.json` (séances à étiqueter) |
| `GET /lab/charts/{instrument_id}/{session}`, `GET /lab/lines/{instrument_id}/{session}` | `api/lab/charts/{séance à étiqueter}.json` (trois séances avant et après) |
| `GET`, `PUT`, `DELETE` de `/lab/labels`, `/lab/drawn-lines` et `/lab/notes` | en mémoire dans l'API factice |

## Contrat provisoire

Résumé du contrat ; le schéma `app/openapi.json` fait foi. Conventions : clés en `snake_case` ; instants en UTC ISO 8601 (`…Z`) ; dates de
séance en `AAAA-MM-JJ` ; ratios en fraction (`0.106` = 10,6 %) ; résultats en R ; montants
en USD (`float`) ; listes enveloppées (`{"items": [...]}`, `{"points": [...]}`).

**Résumé d'un run** (`GET /runs` → `items[]`) :
`id`, `status` (`queued | running | succeeded | partial | failed | cancelled` ; `partial` :
passes A et B seulement, `headline` toujours `null`, jamais un essai), `strategy`
(`id`, `name`, `version`, `hash`, `family` : `meta.family`, D72), `git_commit`, `data_version`, `created_at`,
`finished_at`, `period` (`start`, `end`, `touched` ⊂ `train | test | validation`),
`counts_as_trial`, `validation_unlocked`, `family_trial_count`, `capital`, `cost_multiplier`,
`seed`, `progress` (0–1 pendant l'exécution), `error`, `headline` (`trades`, `expectancy_r`,
`profit_factor`, `cagr`, `max_drawdown`, ou `null` tant que le run n'est pas fini).

**Détail d'un run** (`GET /runs/{id}`) : le résumé, plus
`metrics` (`trades`, `trades_per_month`, `expectancy_r`, `win_rate`, `avg_win_r`,
`avg_loss_r`, `profit_factor`, `cagr`, `max_drawdown`, `max_drawdown_date`,
`max_underwater_sessions`, `sharpe`, `sortino`, `exposure`, `avg_holding_sessions`,
`cost_per_trade`, `non_executions`, `benchmark` : `symbol`, `cagr`),
`by_year[]` (`year`, `trades`, `win_rate`, `expectancy_r`, `return`, `max_drawdown`),
`by_regime[]` (`size_multiplier`, `trades`, `win_rate`, `expectancy_r`).

**Deux profils par run** (D77, ADR 0101) : `profile` (`constant_risk | defensive`, ou `null` sans
résultats) nomme le profil de référence, seul lu par le verdict ; `metrics`, `by_year`,
`by_regime` et `headline` portent sur lui. `companion` (`profile`, `metrics`, `by_year`,
`by_regime`, ou `null`) est le profil défensif, pour comparaison. `/trades` et `/equity`
acceptent `?profile=` (référence par défaut) ; 404 si le run n'a pas ce profil.

**Trade** (`GET /runs/{id}/trades` → `items[]`) : `trade_id`, `instrument_id`, `symbol`,
`setup` (type de déclencheur du format de stratégie, par exemple `opening_range_breakout` ; l'écran
affiche un nom français), `entry_time`, `entry_price`, `initial_stop`, `exit_time`, `exit_price`
(`null` pour un trade à blanc), `exit_reason`, `holding_sessions` (séances d'entrée et de sortie comprises),
`shares`, `size_multiplier`, `result_r`, `pnl`, `fill_price` (facultatif : Open brut de la minute
d'exécution ; `entry_price` − `fill_price` est le slippage, ADR 0027), `slippage_bps` (facultatif :
taux du palier de liquidité du titre en points de base, D24, à coûts normaux même si le run les
multiplie, ADR 0029), `shadow` (facultatif, `false` par défaut ; ADR 0100) :
- un trade **à blanc** (`shadow: true`, D76) est un signal refusé seulement parce que le budget
  du palier courant est trop petit, ou parce que le contrôle des coûts échoue. Il est suivi
  sans capital (`shares` = 0, `pnl` = 0) et son `result_r` compte pour les paliers (MM-004) ;
- il n'existe que sur le profil défensif et n'entre pas dans `metrics`, `by_year` ni
  `by_regime` ;
- l'écran Résultats le liste à part, marqué « à blanc », et la comparaison l'ignore ;
- un `result_r` entre −0,1 et +0,1 R est un résultat **nul** (D76), affiché en neutre.

**Equity** (`GET /runs/{id}/equity` → `points[]`) : `date`, `equity`, `drawdown` (≤ 0),
`benchmark` (SPY ramené au capital de départ), `level` (facultatif : palier défensif
`START | DD1 | DD2 | DD3 | DD4` à la clôture de la séance, MM-004 ; toujours `null` en risque
constant, où les paliers sont désactivés). L'écran Résultats en tire la frise des paliers, sous
l'equity du profil défensif.

Les runs d'illustration partent du capital de référence de D76, 28 000 USD. Leurs paliers
suivent MM-004 avec D76, appliqué aux trades simulés : ce n'est pas le moteur.

**Entonnoir** (`GET /runs/{id}/funnel`) : `sessions`, `steps[]` (`key`, `label`,
`avg_per_session`), `most_eliminating[]`.

**Barres** (`GET /instruments/{id}/bars`) : `instrument_id`, `symbol`, `tf`, `bars[]`
(`time`, `open`, `high`, `low`, `close`, `volume`).

**Stratégie** (`GET /strategies` → `items[]`) : `id`, `name`, `version`, `status`, `direction`,
`scope`, `path` (fichier dans le dépôt), `family_hash` (famille du compteur d'essais, D62),
`content_hash` (servi par l'API, absent des fixtures : base d'un enregistrement).
`GET /strategies/{id}` ajoute `yaml` (le fichier tel qu'écrit, commentaires compris) et
`document` (le même en JSON, formes abrégées développées : un critère, un filtre ou un bonus
écrit comme une simple chaîne devient `{"when": "..."}`, comme le fait le chargeur).

**Séances de marché** (`GET /market/sessions`) : `strategy` (`id`, `name`, `version`) et
`items[]`, les dates de séance de la dernière sortie de la passe A de la stratégie, et
`strategy_current` (faux si cette sortie vient d'une autre version de la stratégie). `GET /market/sessions/{date}` donne :

- `regime` : le bloc SA de D−1 (`size_multiplier`, nul en passe A car fixé minute par minute
  ensuite, `unfavorable` sur `conditions`, `vix` et
  `vix_max`, `indices_above` sur `indices`, `extension_atr` et `extension_max`) et
  `next_macro` (`event`, `date`, `blocked_session`, `rule`), chaque valeur pouvant être `null`
  si inconnue ;
- `steps[]` : `key`, `label`, `count`, `note`, et `eliminated[]`, un échantillon de titres
  éliminés à cette étape avec leurs critères en échec (`id`, `label`, `when`, `verdict` EXE-007) ;
- `scan_contributions[]` : `label`, `count` ;
- `actionable[]` : `rank`, `symbol`, `instrument_id`, `scans`, `ext50` (ATR), `adr20` (%),
  `rs25` (points de %, `RS25` du langage), `pivot`, `base_sessions`, `base_depth_adr` (chacun
  `null` si inconnu), `earnings` (`date`, `form`, ou `null` si inconnue) et `checks[]` (`id`,
  `label`, `value`, `unit` facultatif : `ratio`, `%`, `séances`, `verdict`, et pour l'API
  `when` et `pieces[]`, chaque morceau de la règle avec les valeurs de ses opérandes).

Un titre n'apparaît jamais à la fois parmi les éliminés et dans `actionable` d'une même séance.
Les valeurs (multiplicateur SA, comptes, titres) sont d'illustration.

**Sensibilité** (`GET /strategies/{id}/sensitivity`) : `from`, `to`, `actionable_median`, et
`items[]` (`id`, `label`, `threshold`, `sole_failure` : part des titres arrêtés par ce seul
critère, `actionable_median_relaxed`, `note` ou `null`). Des comptes de titres uniquement,
aucune performance.

**Instrument** (`GET /instruments/{id}`) : `id`, `symbol`, `name`, `exchange`, `type`,
`listed_since`, `listed_before_data`, `delisted_at`, `sic`, `dvol20` ($), `splits[]` (`date` :
première séance à la nouvelle échelle, `ratio` `10:1`), `earnings[]` (`date`, `form`),
`corrections[]` (`date`, `field`, `raw`, `corrected`, `reason`, D63), `coverage` (par unité de
temps : `from`, `to`) et `funnel[]` (`from`, `to`, `level` : `universe`, `watchlist`,
`actionable`).

**Échelles de prix** (`prices=` des barres), deux choix :
- `session` par défaut, « Bruts (tels que cotés) » : chaque séance à son échelle, corrections
  D63 appliquées et barres corrigées marquées `corrected` (exécution, ADR 0006) ; la valeur reçue
  avant correction se lit dans `corrections[]` de la fiche ;
- `adjusted`, « Ajustés (continus) » : ajustés des splits à l'échelle de la dernière séance,
  volumes multipliés (indicateurs, ADR 0009).

Les fichiers marqués `"prices": "raw"` gardent les valeurs reçues : l'API factice en dérive les
deux échelles. Seul NVDA a un split (10:1, 10/06/2024), une correction
(High du 10/06/2024) et des barres 5 min et 1 min. Les barres intraday viennent par fenêtre
(`from`, `sessions` : 5 séances en 5 min, 1 en 1 min par défaut) ; chaque barre porte
`corrected` quand une correction D63 la touche.

**État des données** (`GET /data/status`) : `data_root`, `updated_at`, `coverage` (`sessions`,
`from`, `to`), `minute` (`size_gb`, `bars`), `instruments` (`count`, `delisted_included`),
`earnings` (`count`, `forms`), `macro` (`count`, `types`), `integrity` (`ok`, `checked_at`,
`problems[]`, `checked_at` nul si jamais vérifié) et `quality[]` par année (`sessions`, `universe_per_session`, `minute_bars`,
`bad_ticks_fixed`, `earnings_known`, `jumps_excluded`). `POST /data/verify` renvoie un
`integrity` à jour. Chiffres d'illustration.

## Verdict d'un run (P1-17, D64, D67, D77, ADR 0029 et 0102)

**`GET /runs/{id}/verdict`** renvoie le `verdict.json` écrit par `noam verdict <id>`. 404 si le run
n'existe pas ou si son verdict n'a pas été calculé. `noam verdict` n'accepte qu'un run terminé, sur
l'**entraînement seulement**, à coûts normaux et avec le moteur `fast`.

Le fichier `api/runs/125.verdict.json` est une **illustration, pas le verdict de la stratégie** :
les valeurs viennent des trades simulés du run 125, avec un critère manqué exprès. Le test de
contrat du backend le valide.

- `schema_version`, `run_id`, `strategy` (`id`, `name`, `version`, `hash`), `period` (`start`,
  `end`), `capital`, `profile` (profil de référence), `seed`, `git_commit`, `data_version`.
- `outcome` : `met | not_met | not_evaluated`. `met` seulement si les dix critères le sont ;
  `not_met` dès qu'un critère est manqué.
- `criteria[]`, **les dix de D64, dans cet ordre** :

  | `id` | `key` | `operator` et `threshold` | `unit` |
  |---|---|---|---|
  | 1 | `trades` | `>=` 100 | `trades` |
  | 2 | `expectancy` | `>` 0.15 | `r` |
  | 3 | `interval_low` | `>` 0 | `r` |
  | 4 | `profit_factor` | `>=` 1.3 | `ratio` |
  | 5 | `costs_x2` | `>` 0 | `r` |
  | 6 | `without_best` | `>` 0 | `r` |
  | 7 | `max_drawdown` | `<=` 0.27 (valeur positive) | `fraction` |
  | 8 | `underwater` | `<=` 12 | `months` |
  | 9 | `random_entry` | `>=` 0.9 (part des tirages battus) | `fraction` |
  | 10 | `test_expectancy` | `>` 0 (période de test) | `r` |

  Chacun porte aussi `label`, `value` (`null` si non mesuré), `status` (mêmes valeurs que
  `outcome`, décidé par le backend sur la valeur non arrondie) et `companion_value` (profil
  défensif, sans verdict). Le critère 10 est `not_evaluated` tant que le test n'est pas joué.
- `metrics`, `by_year`, `by_regime` : ceux du run.
- `interval` : `level`, `samples`, `by_trade` (lu par le critère 3) et `by_month` (pour
  information), chacun `low` et `high` en R, ou `null`.
- `without_best` : `removed` (5), `removed_r[]` (résultats retirés, du plus haut au plus bas),
  `expectancy_r`. Le portefeuille n'est pas rejoué.
- `underwater` : `start` (sommet), `end` (retour au sommet, ou fin de l'entraînement),
  `recovered`, `days` (calendaires) ; `null` si l'equity n'a jamais baissé.
- `stress[]` : `multiplier` (1, 2 et 3), `trades`, `expectancy_r`, `profit_factor` (passe C
  rejouée), `same_trades` (les trades du run, coûts recalculés, pour information) et `companion`.
- `random_entry` : `k_atr` (stop des tirages, en ATR14 de D−1), `valid_sessions`, `windows`,
  `possible_entries`, `random_open` (critère 9) et `first_trigger` (pour information), chacun
  avec `draws`, `beaten` (part des tirages strictement battus), `mean_expectancy_r`,
  `quantiles_r` (`p5` à `p95`), `median_trades`, `median_entries`, `expectancies_r[]`.
- `companion` : profil défensif (`metrics`, `interval`, `underwater`, `shadow_trades`,
  `sessions_by_level`), ou `null`.

Le nombre d'essais n'est pas dans cette réponse. L'écran prend le plus grand `family_trial_count`
des runs de la famille, et la limite dans `research.max_trials` de la stratégie.

## Diagnostic d'un run (P1-18, D65, D74, ADR 0023)

Contrat **accepté**, pas encore dans `openapi.json` : le backend le servira après P1-17, avec
ses modèles Pydantic ; le test de contrat validera alors `api/runs/125.diagnostic.json`. Le
fichier est généré à partir des trades du run 125 (pertes, MAE et MFE) ; les conditions, les
trades fantômes et le voisinage sont des chiffres d'illustration cohérents avec son nombre de
trades et son espérance.

**`GET /runs/{id}/diagnostic`** : analyse de la partie **entraînement** du run seulement (D65).
Les trades du test et de la validation ne sont jamais lus. 404 si le run n'existe pas ; 409 si
le run n'est pas terminé (`succeeded`) ou ne touche pas l'entraînement.

- `run_id`, `strategy` (comme dans le résumé d'un run), `period` (`from`, `to` : la partie
  entraînement analysée), `trades`, `expectancy_r`.
- `losses` : `trades` (nombre de pertes), `expectancy_r` (R moyen des pertes), `kinds[]` triés
  par nombre décroissant : `key`, `label`, `trades`, `share` (part des pertes), `avg_r`. Les
  types de perte sont fixés par le moteur à partir du motif de sortie (P1-10), sans recherche
  libre : par exemple `failed_breakout`, `gap_below_stop`, `slow_bleed`, `partial_stops`,
  `forced_exit` (HR-05). Un résultat nul (entre −0,1 et +0,1 R, sortie au BE) n'est pas une
  perte (D76).
- `excursions` : `threshold_r` (seuil de MFE mis en avant, 1 R), `points[]` un par trade :
  `trade_id` (celui de `GET /runs/{id}/trades`), `mae_r` (pire point, ≤ 0), `mfe_r` (meilleur
  point, ≥ 0), `result_r`.
- `conditions` : `catalog_version` (version du catalogue des conditions écrit à l'avance,
  D74 : y ajouter une condition crée une nouvelle version), `tested` (conditions simples de
  cette version, toutes testées), `permutations` (tirages du test par
  permutation), `alpha`, `expected_by_chance` (conditions qui sembleraient significatives par
  pur hasard), `items[]` :
  - `id`, `label`, `explanation` (explication de trading écrite à l'avance dans le catalogue
    des conditions, `null` si absente) ;
  - `trades` (trades qui remplissent la condition), `expectancy_with_r`,
    `expectancy_without_r`, `years_same_sign` et `years` (années de l'entraînement où l'effet
    a le signe de l'ensemble), `p_value` ;
  - `refused[]` : garde-fous de D65 non remplis, parmi `min_trades` (moins de 30 trades),
    `same_sign_years` (moins de 4 années sur 5 de même signe), `explanation` (pas
    d'explication écrite) ;
  - `proposal_id` : la proposition qui en découle, `null` dès qu'un garde-fou manque.
  - Une condition est **une seule** expression : jamais de combinaison.
- `phantoms` : `kept` (`trades`, `expectancy_r` des trades retenus), `items[]` :
  - `id` (critère ou hard rule), `label`, `kind` (`criterion | hard_rule`) ;
  - `phantoms` (signaux écartés par ce seul critère ou cette seule hard rule, joués avec la
    même entrée et la même gestion), `expectancy_r`, `delta_r` (par rapport aux retenus),
    `years_same_sign`, `years` ;
  - `reading` : `too_strict | useful | unclear | hard_rule_cost | hard_rule_protects` ;
  - `refused[]` (mêmes clés, plus `hard_rule` : une hard rule est mesurée, **jamais**
    assouplie, donc jamais proposée) et `proposal_id`.
- `neighbourhood[]` : une grille par paire de paramètres déclarés dans `research.tunable`
  (une seule grille à un axe s'il n'y en a qu'un ; liste vide s'il n'y en a aucun) :
  - `axes[]` (1 ou 2) : `path` (emplacement dans le YAML, comme les messages du validateur),
    `label`, `values[]` (libellés), `current` (indice du réglage actuel) ;
  - `cells[]` : `index` (un indice par axe), `expectancy_r`, `trades`, `proposal_id` (seules
    les cases à **un** cran d'écart sur **un** seul paramètre peuvent porter une proposition).
  - Ces runs de voisinage portent sur l'entraînement : ils ne comptent pas comme essais.
- `proposals[]` : `id`, `label`, `sources[]` (`conditions | phantoms | neighbourhood`),
  `change` (`path`, `from`, `to` : une **seule** modification du fichier ; `from` nul pour un
  ajout, `to` nul pour un retrait).
- `trials` : `family` (`meta.family`, D72), `used`, `max` (`research.max_trials`).

**`POST /runs/{id}/diagnostic/variants`**, corps `{"proposals": ["late_entry", ...]}` :

- chaque proposition devient une stratégie de la **même famille** (nouvel identifiant
  `<stratégie>_d<run>_<n>`, version initiale, README qui cite le run et la proposition),
  avec sa seule modification ; les propositions ne se combinent jamais ;
- puis un run sur l'entraînement et le test, qui **compte comme un essai** de la famille
  (D62, D72) ;
- réponse : `variants[]` (`proposal_id`, `strategy_id`, `run_id`, `job_id`, progression par
  `WS /ws/jobs/{id}`) et `trials` après le lancement ;
- refus : 404 pour une proposition inconnue ; 409 si la liste est vide ou si le lancement
  dépasse `max_trials` (rien n'est créé) ; 422 si une proposition ne passe plus les
  garde-fous.

## Rejeu d'un trade (ADR 0103)

Contrat **proposé**. Les quatre fixtures jouent les principales règles de la version 0.7.1 sur
des bougies fabriquées (`tool/src/trade_replay.dart`) : ce ne sont pas des trades du moteur.

**`GET /runs/{id}/trades/{trade_id}/replay?profile=`** : tout ce qu'il faut pour revoir un
trade. Tous les prix sont à l'échelle de la séance d'entrée. 404 si le run ou le trade n'existe
pas, ou si le trade est à blanc (pas de quantité).

- `run_id`, `profile`, `trade` (un élément de `GET /runs/{id}/trades`), `direction`
  (`long | short`), `r_price` (écart de prix de 1 R, positif).
- `average` : moyenne suivie par la sortie (`key`, `label`), ou `null`.
- `daily[]` : `time` (séance), `open`, `high`, `low`, `close`, `volume`, `average` (moyenne à la
  clôture, ou `null`) ; de quelques semaines avant l'entrée à quelques séances après la sortie.
- `intraday_tf` (`5m`) et `intraday[]` : barres des séances où le trade est ouvert.
- `events[]`, par heure : `time`, `kind`, `qty`, `price`, `stop`, `tranches[]`, `remaining`
  (actions restantes). `kind` reprend les noms du moteur ; les valeurs sont dans
  `ReplayEventKind` (`lib/core/api/models.dart`).
- `stops[]` : un ordre stop et sa durée : `from`, `to` (`null` s'il est encore en place),
  `price`, `qty`, `tranches[]`, `kind` (`StopKind`), `managed_by` (`broker | software`). Les
  stops au même prix sont un seul ordre ; à tout instant, les ordres `broker` couvrent
  exactement les actions détenues (D80).
- `follow[]` : les séances suivies après une clôture sous la moyenne : `session`,
  `signal_session`, `signal_close`, `signal_average`, `opening_low` (plus bas de 09:30–09:35),
  `stop`, `outcome` (`hit | held | not_set`).

## Régime dans le temps (ADR 0103)

Contrat **proposé**. SPY, VIX et participation des fixtures sont simulés.

**`GET /runs/{id}/regime`** :

- `run_id`, `kind` (type de régime de la stratégie), `period` (`start`, `end`), `reference`
  (`SPY`), `indices[]` ;
- seuils lus dans la stratégie, `null` si elle n'a pas la condition : `vix_max` (défavorable
  strictement au-dessus), `participation_min` (défavorable en dessous), `extension_max`
  (défavorable à partir de cette valeur) ;
- `points[]`, un par séance : `session` ; les valeurs de la clôture de D−1 : `close`, `ma20`,
  `ma50`, `vix`, `indices_above`, `extension_atr` (`null` si absente) ; `unfavorable` (nombre de
  conditions défavorables), `unknown` (une valeur manque, entrées bloquées), `size_max` (plus
  grande taille permise, `null` si bloqué ; la note de séance ne peut que la réduire) ;
  `entries`, `size_used_min`, `size_used_max` (tailles prises par les entrées de la séance, ou
  `null`).

## Laboratoire (ADR 0104)

Les colonnes sont celles de `candidates_v1.parquet` (ADR 0032) ; le dictionnaire du moteur est
dans `tool/src/candidates_v1_colonnes.json`. La fixture n'en porte qu'une partie : identité,
mesures, et pour chaque pivot `_signals` puis, par signal, `_hr04`, `_flagged`, `_r_net` et `_mfe_r`. Candidats, barres et
résultats sont **tirés au hasard**, avec des liens plantés : ils ne disent rien du marché.

Tout se lit sur l'entraînement (D62). `pivot` (`pivot3 | pivot5 | pivot_base`) et `signal`
(`ent | sig`) choisissent le trade simulé lu.

**Trades écartés des résultats** (ADR 0104, point 5), chacun compté une fois, dans cet ordre :
`hard_rules` (`hr03` ou `_hr04` vrai ou inconnu, pour `ent` seulement), `at_stop` (`_mfe_r`
inconnu avec un `_r_net`), `flagged` (D63, avec `exclude_flagged=true` seulement). Ils restent
dans les listes, marqués.

Les lectures et les étiquettes sont servies par l'API locale (`app/openapi.json`) ; les limites
du vrai jeu de données sont dans l'ADR 0104.

- **`GET /lab/dataset`** : `version`, `period` (`from`, `to`), `rows`, `pivots[]`,
  `reviewed_sessions[]` (séances à étiqueter, tirées par le moteur : une par an de 2018 à 2022,
  graine fixe, au moins deux à `sa_d1` ≥ 1), `dictionary[]` (`name`, `group`, `unit`, `text`,
  `known_at`, tels quels).
- **`GET /lab/measures/{key}?pivot=&signal=&exclude_flagged=&year=&sa=`** : `missing`
  (candidats du filtre sans valeur), `set_aside` (`hard_rules`, `at_stop`, `flagged` : trades
  écartés parmi les candidats qui ont une valeur), `flagged` (trades D63 comptés) et `bins[]`, dix au plus : `rank`, `from`, `to` (bornes de tout l'entraînement, une
  valeur sur une borne va au-dessus), `candidates`, `trades`, `win_rate` (R > 0),
  `expectancy_r`, `expectancy_se` (erreur type, `null` sous deux trades). Une mesure vrai/faux
  vaut 0 ou 1.
- **`GET /lab/correlations`** : `method` (`spearman`), `candidates` (lignes complètes), `keys[]`,
  `matrix[][]` (`null` pour une colonne constante).
- **`GET /lab/regime?pivot=&signal=&exclude_flagged=`** : `months[]` : `month` (`AAAA-MM`), `sessions_by_size`
  (séances par `sa_d1`), `blocked` (SA inconnu), `trades` (comptés),
  `set_aside` (écartés), `expectancy_r`.
- **`GET /lab/candidates?pivot=&signal=&exclude_flagged=&session=&month=&status=`** : `items[]` :
  `instrument_id`, `ticker`, `session`, `sa_d1`, `r_net`, `status` : `trade` (un résultat), `rejected` (signal sans
  entrée) ou `no_breakout` (aucun signal) ; `marks[]` (`hr03 | hr04 | at_stop | flagged`) et
  `counted` (le trade compte dans les résultats).
- **`GET /lab/days/{instrument_id}/{session}?pivot=&signal=`** : `instrument_id`, `ticker`,
  `session`, `sa_d1`, `status`, `pivot` (`key`, `price`), `opening_range` (`minutes`, `high`,
  `low`), `threshold`, `intraday_tf`, `intraday[]`, `signals[]` (`time`, `price`, `entered`,
  `filters[]` : `id`, `label`, `verdict`, `value`, `unit`, `when`) et `replay` : la réponse du
  rejeu d'un trade, sans `run_id` ni `profile`, ou `null` (sans entrée, ou exécution au stop
  ou dessous).
- **`GET /lab/review/{session}`** : `session` et `items[]` : `instrument_id`, `ticker`, `session`,
  `previous_session`, `next_session` (`null` au bord de l'entraînement), `daily[]`
  (70 barres **jusqu'à D−1**, avec `ma10`, `ma20`, `ma50`), `pivot`, `measures` (colonne →
  valeur : groupes impulsion, canal, resserrement et volume) et `verdicts[]` : `key` (`v2_base`,
  `v0.7.1`), `label`, `verdict`, `checks[]` (`id`, `label`, `verdict`, `value`, `unit`).
  L'application cache ces trois champs jusqu'à la réponse. Ni résultat, ni barre de D ou après.
  Les verdicts des fixtures sont une version courte des vraies règles.
- **`GET /lab/charts/{instrument_id}/{session}`** (ADR 0105) : le même graphique pour un titre à une
  autre séance ; `measures` est vide si le titre n'était pas candidat ce jour-là. Dans la fixture,
  les barres d'un titre sont écrites une fois (`daily[]`) et `days[]` porte le reste, par jour.
- **`GET /lab/lines/{instrument_id}/{session}`** (ADR 0033) : `lines[]` : `key` (`pivot_line5`,
  `pivot_line10`, `pivot_line_v1`), `scale`, `start` et `end` (`date`, `price`), `value` (à D),
  `slope_adr`, `touches`. Dans la fixture : `lines`, par jour ; v1 sur les 20 derniers corps (D86).
- **`/lab/drawn-lines`** (ADR 0033) et **`/lab/notes`** (ADR 0105) : servis, voir `app/openapi.json`.
  Comme `/lab/labels`, chaque élément porte `shown_at` et `blind` (aveugle prouvé par le serveur).
  L'API factice garde ces instants en mémoire, dans l'ordre des appels.
- **`GET /lab/labels?session=`**, **`PUT`** et **`DELETE /lab/labels/{session}/{instrument_id}`** :
  servis, voir `app/openapi.json`.
