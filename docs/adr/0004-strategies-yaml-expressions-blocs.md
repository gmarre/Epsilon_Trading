# 0004 — Stratégies en YAML + langage d'expressions TC2000-like + blocs Python

- Statut : Acceptée
- Date : 2026-12-12

## Contexte

Le but est d'apporter des stratégies et de vérifier si elles ont un sens, pas de les coder une à une dans le moteur. Une même stratégie doit passer du backtest au paper puis au réel sans changer de code. Le propriétaire écrit ses scans dans TC2000.

## Décision

- Une stratégie est un **fichier YAML** au format unique (`docs/STRATEGY_TEMPLATE.md`), validé par un schéma Pydantic v2 et exporté en JSON Schema.
- Les conditions s'écrivent dans un **langage d'expressions proche de TC2000** (`C > AVGC50 AND ADR20 >= 4`), compilé en expressions Polars, avec séparation des espaces daily et intraday.
- Les comportements (déclencheurs d'entrée, gestion, sizing, garde-fous) sont des **blocs Python réutilisables et purs** (`strategy/blocks/`), référencés par nom et paramétrés dans le YAML.
- **Aucune règle propre à une stratégie dans `engine/`.** Une règle absente ou ambiguë devient un paramètre marqué `TODO(RULE?)`.

## Conséquences

- Les stratégies sont lisibles, versionnables, comparables (hash) et indépendantes du code.
- Le compteur d'essais par famille de stratégie s'appuie sur le hash du YAML sans valeurs de paramètres.
- Un nouveau comportement demande un nouveau bloc testé, pas une modification du moteur.
- Un harnais de parité avec TC2000 (P1-06) vérifie la fidélité des indicateurs.

## Alternatives écartées

- **Stratégies en Python** : expressivité totale mais couplage au moteur, comparaison et validation plus difficiles.
- **DSL entièrement maison sans blocs** : trop limité pour la gestion des trades.
