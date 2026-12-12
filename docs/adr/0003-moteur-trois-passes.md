# 0003 — Moteur en trois passes et mode de référence événementiel

- Statut : Acceptée
- Date : 2026-12-12

## Contexte

Simuler minute par minute tout l'univers sur 10 ans est trop lent. Or le chemin de prix d'un trade (entrée, stops, objectifs touchés) ne dépend pas du portefeuille : seuls le fait de prendre le trade et sa quantité en dépendent.

## Décision

Le backtest est découpé en trois passes (ARCHITECTURE §4) :

1. **Passe A — entonnoir** (daily, vectorisé, parallélisable par année) : univers point-in-time → régime → étages du funnel → liste actionnable pour D+1. Sortie `funnel_log`.
2. **Passe B — chemins de trades** (intraday, parallélisable par séance, mise en cache) : déclencheurs d'entrée et gestion complète jusqu'à la sortie, en prix et en R, **sans quantités**. Sortie `trade_paths`.
3. **Passe C — portefeuille** (séquentielle, rapide) : régime intraday, hard rules, sizing, quantités entières, coûts, equity. Sortie `trades`, `fills`, `equity`, `decisions`.

Un **mode de référence** événementiel (boucle minute par minute, mêmes blocs que le runtime live) valide les passes B + C sur un échantillon par un test d'équivalence (P1-12).

Les couplages entre passes (ventes partielles en % du restant, slot risky, terme Holdings du SA, signaux multiples, classement des signaux) sont traités explicitement (ARCHITECTURE §4.1).

## Conséquences

- La passe B, la plus coûteuse, se calcule une fois puis se rejoue depuis le cache.
- Rejouer la passe C seule permet de comparer règles de risque, hard rules et coûts presque instantanément ; le Monte Carlo (P2) devient peu coûteux.
- Le test d'équivalence avec le mode de référence est obligatoire pour garder confiance dans la décomposition.

## Alternatives écartées

- **Boucle événementielle unique** (type Backtrader / Zipline) : simple mais trop lente sur l'univers complet en minute.
- **Backtest entièrement vectorisé** : ne sait pas représenter correctement les règles de portefeuille dépendantes du chemin.
