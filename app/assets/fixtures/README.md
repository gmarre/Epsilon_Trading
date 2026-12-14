# Fixtures de l'API factice (P1-15, P1-16)

L'API du backend n'existe pas encore (P1-14). En attendant, l'application lit ces fichiers
JSON à travers `FixtureNoamApi` (`lib/core/api/fixture_noam_api.dart`), derrière l'interface
`NoamApi`. Quand P1-14 exportera `app/openapi.json`, le client Dart généré remplacera
l'implémentation factice sans toucher aux écrans.

**Toutes les données sont d'illustration** : trades, equity et barres synthétiques, produits
par `tool/generate_fixtures.dart` à partir de graines fixes. Ce ne sont ni des données de
marché ni des résultats de backtest. Pour régénérer :

```powershell
cd app
dart run tool/generate_fixtures.dart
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
| `GET /runs/{id}/funnel` | `api/runs/{id}.funnel.json` |
| `GET /instruments/{id}/bars?tf=1d` | `api/instruments/{id}.bars_1d.json` (`:` remplacé par `_`) |
| `GET /strategies` | `api/strategies.json` |
| `GET /strategies/{id}` | `api/strategies/{id}.json` |
| `GET /strategies/schema` (à ajouter en P1-14) | `api/strategy_schema.json` |

## Contrat provisoire

Ce contrat est une **proposition** tirée d'ARCHITECTURE §6 et §7 ; le schéma OpenAPI de P1-14
fera foi. Conventions : clés en `snake_case` ; instants en UTC ISO 8601 (`…Z`) ; dates de
séance en `AAAA-MM-JJ` ; ratios en fraction (`0.106` = 10,6 %) ; résultats en R ; montants
en USD (`float`) ; listes enveloppées (`{"items": [...]}`, `{"points": [...]}`).

**Résumé d'un run** (`GET /runs` → `items[]`) :
`id`, `status` (`queued | running | succeeded | failed | cancelled`), `strategy`
(`id`, `name`, `version`, `hash`, `family_hash`), `git_commit`, `data_version`, `created_at`,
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

**Trade** (`GET /runs/{id}/trades` → `items[]`) : `trade_id`, `instrument_id`, `symbol`,
`setup`, `entry_time`, `entry_price`, `initial_stop`, `exit_time`, `exit_price`,
`exit_reason`, `holding_sessions`, `shares`, `size_multiplier`, `result_r`, `pnl`.

**Equity** (`GET /runs/{id}/equity` → `points[]`) : `date`, `equity`, `drawdown` (≤ 0),
`benchmark` (SPY ramené au capital de départ).

**Entonnoir** (`GET /runs/{id}/funnel`) : `sessions`, `steps[]` (`key`, `label`,
`avg_per_session`), `most_eliminating[]`.

**Barres** (`GET /instruments/{id}/bars`) : `instrument_id`, `symbol`, `tf`, `bars[]`
(`time`, `open`, `high`, `low`, `close`, `volume`).

**Stratégie** (`GET /strategies` → `items[]`) : `id`, `name`, `version`, `status`, `direction`,
`scope`, `path` (fichier dans le dépôt), `family_hash` (famille du compteur d'essais, D62).
`GET /strategies/{id}` ajoute `yaml` (le fichier tel qu'écrit, commentaires compris) et
`document` (le même en JSON, formes abrégées développées : un critère, un filtre ou un bonus
écrit comme une simple chaîne devient `{"when": "..."}`, comme le fait le chargeur).
