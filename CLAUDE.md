# CLAUDE.md — NOAM, plateforme de backtest et d'automatisation en entonnoir

Ce fichier est relu à chaque session. Il reste court : le détail est dans `docs/`.

## Le projet en bref

Application **web + mobile (Flutter)** avec un **backend Python** pour tester puis automatiser des stratégies de trading sur actions US (NYSE, Nasdaq), d'abord long breakout multi-tickers.

Ce qui la distingue : **l'entonnoir**. L'univers entier (~6 000 titres) est filtré chaque jour en une liste actionnable courte (≤ quelques centaines), puis seuls ces titres sont surveillés en intraday (barres 1 et 5 min) pour l'entrée. Une stratégie est un **fichier YAML indépendant du moteur**, au format unique (voir `docs/STRATEGY_TEMPLATE.md`). La même stratégie passe du backtest au paper trading puis au réel IBKR sans changer de code.

Le but n'est **pas** d'optimiser des paramètres : on apporte une stratégie et on vérifie sur ~10 ans si elle a un sens. Première stratégie : celle de Noam (SPEC v1.1 via `docs/NOAM_RULES.md`).

## Phase en cours

**P1 — backtest, sur le VPS depuis le 21/12/2026** (D89). Le travail est passé du PC Windows (données sur le disque USB `N:`, gardé en retour arrière) à un VPS OVH Linux (VPS-3, Strasbourg, disque supplémentaire de 50 Go) : `DATA_ROOT` sur le VPS, `raw/` et sauvegardes dans le stockage objet, accès par Tailscale seulement. Déploiement : `docs/DEPLOIEMENT_VPS.md` (DEP-02 à DEP-11, faits) ; les commandes `sudo` sont proposées une par une et validées par le propriétaire. Pas d'IBKR, pas de mobile.

Depuis la bascule (DEP-11, acceptée le 21/12 : `rclone check` final du PC sans différence sur 70 205 fichiers) : le registre principal `/srv/noam_data/db/noam.sqlite` et `review/` du VPS font foi ; rien n'est plus écrit sous Windows. L'API sert `/srv/noam_data`. Un rejeu technique ou une mesure se fait toujours dans un `DATA_ROOT` à part (`scripts/vps/`), pour ne toucher ni le compteur d'essais ni le verrou de la validation. **Une seule commande lourde à la fois** sur la machine (12 Go de RAM) : verrou `DATA_ROOT/tmp/heavy.lock`, pris par la CLI et le worker.

Prochaines étapes, dans l'ordre :
1. ~~**DEP-07, rejeu du verdict**~~ (run 2, D78) : **fait le 20/12** avant toute modification des données, identique et accepté par le propriétaire (`docs/perf/vps_2026-12.md`).
2. ~~**Corrections de données de D85**~~ (`docs/data_issues.md` §10 à 12) : faites et validées le 23/12.
3. **`candidates_v3`** (D85, D87, D86, D91) : **construit le 24/12**, contrôlé contre la v2 en comptes (ADR 0032, version 4), puis reconstruit sur la base corrigée (127 639 lignes). Restent, **après les revues** : bascule de l'app sur ce jeu, une seule fois (`api/lab.py` lit encore `candidates_v1`), et phase 2 relancée dessus (`noam lab explore --name candidates_v3`).
4. **Revues, en cours** : les 60 rejeux sont tirés (ADR 0107) et servis sur `/labo/rejeu`, avec le protocole des alertes du 24/12 (passage en 5 minutes au franchissement de la résistance tracée) ; le rejeu ouvert avant (DK) est mis de côté comme essai et remplacé. La revue classique des séances 2021-09-23 et 2022-07-27 (trait tracé **avant** la réponse, D86) reste à faire. Viser au moins 40 traits à l'aveugle pour régler `pivot_line_v1`.
5. **Inventaire des cassures** (D90, D91, ADR 0108) : comptes faits ; 300 graphiques tirés pour la confirmation à l'aveugle (`/labo/cassures`). Plan de l'analyse qui suit les revues : ADR 0109 (proposée, rien de lancé).
6. ~~**Une ligne par titre et par séance dans `daily_adj`**~~ (§ 14) : appliquée le 24/12 (référentiel version 5, when-issued `V` et `.WD` hors de l'univers), `candidates_v3` reconstruit ; rejeux et graphiques tirés inchangés. Les runs du moteur sont à refaire avec le prochain rejeu de référence.

Aucun résultat de trade de la phase 2 ne doit être montré au propriétaire avant ces revues. Laboratoire et périodes : `docs/PLAN_V2.md` (D83), D62.

## Documents à lire selon la tâche

| Besoin | Document |
|---|---|
| Architecture, flux de données, moteur en deux passes | `docs/ARCHITECTURE.md` |
| Format des stratégies, blocs disponibles, langage d'expressions | `docs/STRATEGY_TEMPLATE.md` |
| Règles de Noam : correspondance SPEC v1.1 → sections du YAML | `docs/NOAM_RULES.md` |
| Tâches, ordre, critères d'acceptation | `docs/BACKLOG_P1.md` |
| Laboratoire breakout (D83) : phases du plan v2, jeu de données | `docs/PLAN_V2.md`, `docs/adr/0032-jeu-de-donnees-du-laboratoire.md`, `docs/adr/0104-laboratoire-dans-l-application.md` |
| Ingestion des données brutes (commandes `noam data`) | `docs/DATA_INGEST.md` |
| Décisions du propriétaire (priment sur la SPEC) | `docs/reference/NOAM_Contexte_et_decisions.md` |
| Spécification v1.1 (83 exigences, cas V01–V32) | `docs/reference/Specification_Trading_Automatise_v1_1.md` |

En cas de conflit : **décisions > SPEC v1.1 > autres docs**. Si une règle de trading est ambiguë ou absente, **ne pas l'inventer** : la coder en paramètre, marquer `# TODO(RULE?): <question>` et la signaler dans le résumé de fin de tâche.

## Règles d'or (non négociables)

1. **Aucune fuite du futur.** Une décision à l'instant t n'utilise que des données disponibles à t (`available_at <= t`). Indicateurs daily d'entrée calculés sur D−1. LOD = plus bas connu jusqu'au signal. Fondamentaux à leur date de dépôt EDGAR. Univers point-in-time, radiés inclus.
2. **Données brutes immuables.** `DATA_ROOT/raw/` n'est jamais modifié. Tout le reste est régénérable.
3. **Stratégie ≠ moteur.** Aucune règle propre à une stratégie dans `engine/`. Les règles vivent dans le YAML et dans des blocs réutilisables (`strategy/blocks/`).
4. **Hard rules toujours appliquées.** `config/hard_rules.yaml` est vérifié avant chaque entrée, en backtest comme en live. Une stratégie peut les durcir, jamais les assouplir.
5. **Même code pour backtest et live.** Les blocs (entrée, gestion, sizing, garde-fous) sont des fonctions pures appelées par les deux runtimes.
6. **Reproductibilité.** Chaque run enregistre : hash de la stratégie, commit git, version des données, paramètres, graine aléatoire. Rejouer un run donne le même résultat à l'octet près.
7. **Périodes (D62).** Trois périodes sans chevauchement : entraînement (libre), test (chaque run incrémente le compteur d'essais de la famille), validation (verrouillée). Le moteur refuse tout run qui touche la validation sans le drapeau explicite `--unlock-validation`, et journalise chaque déverrouillage.
8. **Dépôt public.** Jamais de secret, clé API, identifiant ou numéro de compte IBKR, ni de donnée de marché dans git. Secrets dans `.env` (ignoré). Données sur `DATA_ROOT`.

## Stack

- **Backend** : Python 3.12, `uv` (workspace), Polars (calcul), DuckDB (requêtes sur Parquet), PyArrow, Pydantic v2 (modèles et schéma des stratégies), FastAPI + Uvicorn (API), SQLAlchemy 2 + Alembic sur SQLite (métadonnées, runs, jobs), Typer (CLI `noam`), `exchange_calendars` (calendrier NYSE), pytest + hypothesis, ruff, pyright.
- **Pas de pandas** dans le cœur (interop seulement). Pas de Redis ni de Celery en P1.
- **App** : Flutter **3.50.3** figé (`docs/SETUP_FLUTTER.md`), Material via le paquet `material_ui` (jamais `package:flutter/material.dart`), Riverpod 3, go_router, thèmes sombre et clair (`ThemeExtension` `NoamColors`), polices Inter et JetBrains Mono embarquées, graphiques Syncfusion (licence Community, ADR 0018). Écrans branchés sur l'interface `NoamApi` : implémentation factice sur fixtures JSON jusqu'à P1-14, puis client généré depuis l'OpenAPI du backend.
- **Live (P3)** : `ib_async`, IB Gateway + IBC sur un VPS Linux.

## Arborescence

```
noam/
├─ CLAUDE.md
├─ config/            hard_rules.yaml, costs.yaml, settings par défaut
├─ docs/              ARCHITECTURE, STRATEGY_TEMPLATE, NOAM_RULES, BACKLOG_P1, adr/, reference/
├─ backend/
│  ├─ pyproject.toml
│  ├─ src/noam/
│  │  ├─ core/        modèles communs (Bar, Candidate, Signal, Order, Fill, Trade, AccountState…), temps, ids
│  │  ├─ data/        ingest/ (kit S1), base/ (Parquet), reference/ (univers PIT, splits), events/ (earnings, macro), fundamentals/
│  │  ├─ features/    indicateurs + langage d'expressions (TC2000-like) → Polars, cache
│  │  ├─ strategy/    schéma Pydantic, chargeur YAML, validation, registre de blocs, blocks/
│  │  ├─ engine/      funnel (passe A), paths (passe B), portfolio (passe C), fills, costs
│  │  ├─ guards/      hard rules, paliers DD, blocages earnings et macro
│  │  ├─ research/    métriques, périodes, registre des runs, rapports (Monte Carlo en P2)
│  │  ├─ lab/         laboratoire breakout : jeu de données des candidats (ADR 0032), ses vues (ADR 0104)
│  │  ├─ api/         FastAPI, schémas, worker de jobs
│  │  ├─ live/        (P3) adaptateurs IBKR, rapprochement, kill switch
│  │  └─ cli.py
│  └─ tests/          unit/, golden/ (cas SPEC V01–V32), causality/, e2e/
├─ app/               Flutter (lib/features/<écran>/…)
├─ strategies/        <id>/strategy.yaml + README.md (hypothèse) ; _template/ ; _drafts/
├─ deploy/            services systemd, Caddyfile, surcharge de préproduction, modèle de noam.env (VPS)
└─ scripts/           sauvegarde, déploiement de l'app web, disque supplémentaire (bash) ; vps/ : rejeu, comparaison, mesures, préproduction
```

`DATA_ROOT` (hors dépôt) : `raw/`, `base/`, `features/`, `events/`, `runs/`, `dataset/`, `review/`, `db/noam.sqlite`, `logs/`, `tmp/`. Sur le VPS : `/srv/noam_data` (NVMe ; `features/`, `runs/`, `dataset/` sur le disque supplémentaire, montés en *bind*), sans `raw/`, qui reste dans le bucket `ovh:noam-data`. Sous Windows : disque USB `N:`.

## Commandes

```powershell
# Backend (depuis backend/)
uv sync
uv run pytest -q                      # tous les tests
uv run pytest tests/golden -q         # cas de référence de la SPEC
uv run ruff check . ; uv run ruff format . ; uv run pyright
uv run pre-commit install             # une fois : active les hooks git
uv run pre-commit run --all-files     # tous les hooks (dont refus des fichiers de données et secrets)
uv run noam --help                    # CLI : data, funnel, backtest, runs, lab, serve
uv run noam serve                     # API sur http://127.0.0.1:8000 (+ worker de jobs)

# App (depuis app/)
flutter pub get
flutter run -d chrome                 # API factice tant que P1-14 n'est pas fait
flutter test ; flutter analyze ; dart format lib test tool
```

Sur le VPS (bash, en `noam`, Claude Code dans tmux : `tmux new -s moteur`, puis `tmux attach -t moteur` ; relancé seul après un redémarrage, DEP-13) :

```bash
set -a && source /etc/noam/noam.env && set +a   # DATA_ROOT=/srv/noam_data (CLI sur les données principales)
systemctl status noam-api ; journalctl -u noam-api -f    # API + worker
scripts/deploy_web.sh                                    # build web publié dans /srv/noam_web (Caddy :8080)
systemctl list-timers noam-backup.timer                  # sauvegarde quotidienne vers ovh:noam-backup
```

App et API : `http://noam-vps:8080` (Tailscale seulement).

## Conventions de code

- Code, identifiants, commentaires et messages de commit en **anglais**. Docs et textes de l'interface en **français**.
- Typage strict partout (`pyright` en mode strict sur `core`, `engine`, `guards`, `strategy`).
- Temps : stockage en UTC (`datetime` tz-aware) ; logique de séance en `America/New_York` via le calendrier. Jamais de `datetime.now()` dans la logique : passer par l'horloge injectée (`Clock`).
- Argent en `float64` USD dans les calculs vectorisés ; arrondis au cent seulement à l'exécution simulée. Quantités en entiers.
- Les blocs de stratégie sont des fonctions ou classes **pures** : pas d'I/O, pas d'état global, entrées et sorties typées.
- Chaque évaluation de règle renvoie `TRUE | FALSE | UNKNOWN | NOT_APPLICABLE` avec ses valeurs et seuils (journal explicable, EXE-007). `UNKNOWN` sur un filtre obligatoire bloque.
- Fichiers Parquet : noms en `snake_case`, partitions Hive (`date=YYYY-MM-DD/`), schémas déclarés dans `data/base/schemas.py`.
- Chemins avec `pathlib` (Windows). Aucun chemin absolu en dur : tout part de `settings.data_root`.

## Tests obligatoires

- Tout bloc de règle a des tests unitaires, avec les cas de vérification de la SPEC quand ils existent (`tests/golden/test_V01_or_causal.py`, etc.).
- **Test de causalité** (invariant) : tronquer les données après une date T ne change aucune décision prise jusqu'à T.
- **Test de rejeu** : deux runs identiques produisent des sorties identiques.
- Données de test : petits jeux synthétiques dans `tests/fixtures/` ; jamais `DATA_ROOT` dans les tests unitaires (tests marqués `@pytest.mark.data` pour ceux qui lisent `DATA_ROOT`). Les limites de vitesse du disque USB sont marquées `@pytest.mark.perf` : hors suite par défaut, lancées avec `uv run pytest -m perf` (D73).

## Manière de travailler

**Une seule session Claude Code, sur `main`, pour le moteur comme pour l'app (D92)** : `~/Epsilon_Trading`, session tmux `moteur`. Pas d'autre branche ni de worktree de travail ; pas de messages entre sessions.

1. Lire la tâche dans `docs/BACKLOG_P1.md` et les sections de doc citées.
2. Proposer un plan court, puis implémenter par petits incréments testés.
3. Lancer `pytest`, `ruff`, `pyright` avant de déclarer une tâche finie.
4. Mettre à jour la doc concernée si un comportement change ; noter une décision technique structurante dans `docs/adr/NNNN-titre.md` (une seule numérotation, prochain numéro libre : voir `docs/adr/README.md`).
5. Finir par un résumé : ce qui est fait, ce qui reste, les `TODO(RULE?)` ouverts.
6. Commits petits et atomiques, format Conventional Commits (`feat(engine): …`).
