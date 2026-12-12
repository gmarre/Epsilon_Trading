# 0001 — Monorepo, `uv`, Python 3.12, Flutter

- Statut : Acceptée
- Date : 2026-12-12

## Contexte

NOAM comprend un backend Python (données, moteur, API), une application Flutter (web puis mobile) et des stratégies en YAML. Un seul développeur, assisté de Claude Code, sur Windows en P1. Le dépôt est public. Les données de marché (dizaines de Go) vivent sur un disque dur USB externe.

## Décision

- **Un seul dépôt** : `backend/`, `app/`, `strategies/`, `config/`, `docs/`, `scripts/`. L'OpenAPI du backend génère le client Dart : un monorepo garde les deux côtés synchrones.
- **`uv`** gère Python, l'environnement et le verrou (`backend/uv.lock`). `backend/` est la racine du workspace uv ; le futur service live (P3) y deviendra un membre.
- **Python 3.12 installé par uv uniquement** (`python-preference = "only-managed"`), dans `UV_PYTHON_INSTALL_DIR`, jamais un Python système.
- **Outillage** : ruff (lint et format), pyright (strict sur `core`, `engine`, `guards`, `strategy`), pytest + hypothesis, pre-commit, GitHub Actions (Ubuntu et Windows, sans données). La configuration de ruff et pyright est à la racine (`ruff.toml`, `pyrightconfig.json`) pour être partagée par la CLI et les éditeurs ouverts sur la racine.
- **Données hors du dépôt** : `DATA_ROOT` est lu depuis l'environnement ou `.env` (ignoré). Sur la machine du propriétaire, `DATA_ROOT` est le dossier `NOAM_DATA/` placé dans le dépôt mais ignoré par git, et exclu explicitement de ruff, pyright, pytest, pre-commit et VS Code.
- **Fins de ligne LF** partout (`.gitattributes`), CRLF pour les scripts PowerShell.
- **Flutter 3** pour l'application (web d'abord, mobile en P3).

## Conséquences

- `uv sync` depuis `backend/` reproduit l'environnement à l'identique (`uv sync --locked` en CI).
- Le dépôt public impose des garde-fous : `.gitignore` strict, hook pre-commit qui refuse `.env`, Parquet, csv.gz, SQLite et clés, scan gitleaks en CI.
- Toute commande qui touche aux données passe par `settings.data_root` ; aucun chemin absolu dans le code.

## Alternatives écartées

- **Poetry / pip-tools** : plus lents, ne gèrent pas l'installation de Python.
- **Dépôts séparés backend / app** : synchronisation du contrat d'API plus coûteuse pour un seul développeur.
