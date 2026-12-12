# 0006 — Prix bruts pour l'exécution, ajustés pour les indicateurs

- Statut : Acceptée
- Date : 2026-12-12

## Contexte

Les splits rendent les séries de prix brutes discontinues, ce qui fausse les indicateurs (moyennes mobiles, ATR, extensions). Mais en réel, on négocie au prix brut du jour, et un split modifie la quantité détenue et le prix de revient.

## Décision

- On conserve les **prix bruts** (`base/daily_raw`, `base/minute`).
- On construit des **séries ajustées des splits** (`base/daily_adj`) pour les indicateurs et l'entonnoir.
- La **simulation d'exécution** utilise les prix bruts négociables, et applique les splits aux positions détenues (EXE-006), comme en réel.
- Un identifiant interne stable (`instrument_id`, relié au FIGI/CIK et aux symboles datés) relie les séries malgré les changements de symbole.

## Conséquences

- Les niveaux figés en passe A (pivot, ADR, ATR) doivent être exprimés dans la bonne échelle de prix pour la passe B ; la conversion ajusté → brut à la date de la séance est explicite.
- Les tests couvrent un split 2:1 : série ajustée continue, position ajustée correctement.

## Alternatives écartées

- **Tout en prix ajustés** : prix de fill irréalistes dans le passé (ticks, limites, slippage en cents faux).
- **Tout en prix bruts** : indicateurs faussés autour des splits.
