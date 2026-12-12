# 0002 — Parquet + DuckDB + Polars ; SQLite pour les métadonnées

- Statut : Acceptée
- Date : 2026-12-12

## Contexte

Environ 10 ans de données US : ~6 000 titres × ~2 500 séances en daily (≈ 15 M lignes) et des barres minute pour toutes les séances. Le backtest lit le daily en entier (passe A) puis, chaque jour, les barres minute de quelques centaines de candidats (passe B). Tout tourne en local sur un poste Windows, sans serveur de base de données.

## Décision

- **Parquet** comme format de la base analytique (`DATA_ROOT/base/`, `features/`, `runs/`), avec partitions Hive (`year=AAAA/`, `date=AAAA-MM-JJ/`) et schémas déclarés dans `data/base/schemas.py`.
- **Minute partitionné par date**, un fichier par séance, trié par ticker, row groups de ~50 000 lignes : lire 200 candidats d'une séance est une lecture filtrée par statistiques de row group.
- **Polars** pour le calcul vectorisé (pas de pandas dans le cœur, interopérabilité seulement).
- **DuckDB** pour les requêtes SQL ad hoc sur Parquet (exploration, API).
- **SQLite** (SQLAlchemy 2 + Alembic) pour les métadonnées : runs, jobs, compteur d'essais. Fichier `DATA_ROOT/db/noam.sqlite`, URL surchargeable par `DB_URL`.
- `DATA_ROOT/raw/` est immuable ; tout le reste est régénérable.

## Conséquences

- Pas de service à installer ni à administrer en P1.
- Le daily tient en mémoire (1 à 2 Go) ; le minute se lit par séance.
- Pas d'écritures concurrentes massives : un seul worker écrit les runs (suffisant en P1).

## Alternatives écartées

- **PostgreSQL / TimescaleDB** : service à administrer, inutile pour un usage local mono-utilisateur.
- **pandas** : plus lent et plus gourmand en mémoire que Polars sur ces volumes.
- **Arctic / bases de séries temporelles dédiées** : dépendance lourde pour un gain faible face à Parquet partitionné.
