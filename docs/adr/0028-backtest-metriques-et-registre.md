# 0028 — `noam backtest`, métriques du run et contrôle de version

- Statut : Acceptée
- Date : 2026-12-15
- Exigences : SPEC v1.1 EXE-008 ; décisions D62, D63, D66, D72, D77 ; STRATEGY_TEMPLATE §5.7 ; complète l'ADR 0019

## Contexte

P1-13 demande un run complet enregistré : `noam backtest --strategy <id>` produit un dossier de run avec ses métriques ; un second lancement identique donne les mêmes fichiers ; la validation reste verrouillée ; un run qui touche le test compte comme un essai. Le registre (`research/registry.py`, ADR 0019) existait déjà pour l'API, avec des runs `partial` (passes A et B).

## Décision

- **Un seul chemin pour la CLI et l'API** : `research/backtest.py` (`run_backtest`) prend un run préparé par le registre, le calcule et écrit ses sorties. `noam backtest` et le worker de l'API (`backtest_runner`) l'appellent tous deux. Le run finit `succeeded` avec son résumé.
- **Moteurs** :
  - `fast` (par défaut) : passe A, passe B, puis passe C au capital du run. La passe B est réutilisée si elle a été calculée par le même commit propre et sur la même `data_quality_version` (cache des chemins) ;
  - `reference` : le mode minute par minute (ADR 0027).
- **Sorties du dossier `runs/<id>/`** :
  - profil de référence (D77) : `trades`, `fills`, `decisions`, `equity`, `ladder`, `shadows` en Parquet ; le profil défensif dans `defensive/` ;
  - `metrics.json` (`metrics`, `by_year`, `by_regime`, contrat de l'API), `equity.json`, `trades.json`, `metrics_defensive.json`, `report.html` (rapport simple en français, avec le nombre de trades marqués D63) ;
  - ces fichiers ne dépendent que de la stratégie, de la période, des paramètres, du code et des données : deux runs identiques donnent les mêmes octets. L'identifiant du run et les horodatages vivent dans le manifeste seulement. `stats.md` de la passe C, qui contient des durées, n'est pas copié.
- **Métriques** (`research/metrics.py`, fonctions pures) :
  - un trade est gagnant si r > 0, perdant si r < 0 ; espérance, taux de réussite, gain et perte moyens en R (R_monétaire) ;
  - profit factor en USD net de coûts (999 si aucune perte, 0 sans trade) ;
  - equity d'une valeur par séance, sans flux externe en backtest ; drawdown max et sa date, plus longue période sous l'eau ; CAGR sur les jours calendaires ; Sharpe et Sortino sur les rendements quotidiens, annualisés sur 252 séances, taux nul ;
  - exposition, durée de détention en séances, coût par trade (commissions et glissement, y compris le glissement d'entrée mesuré contre l'Open brut de la minute du fill, `fill_price`), non-exécutions ;
  - comparaison SPY (clôtures ajustées), découpages par année et par régime (multiplicateur de taille du régime).
- **Contrôle de version** (STRATEGY_TEMPLATE §5.7) : le registre refuse un run si un run de la même stratégie et de la même `meta.version` a été fait avec un autre hash de contenu (refus de type `changed`).
- **Sorties de la CLI** : comptes seulement (trades, décisions, refus, trades marqués D63, trades du profil défensif, chemin du dossier). Aucun gain n'est affiché, conformément à D66 jusqu'à P1-17. `noam runs list` donne les runs et le compteur d'essais par famille.
- **Stress des coûts** : un multiplicateur de coûts différent de 1 est refusé pour l'instant (P2). *(Remplacé par l'ADR 0029 : accepté avec le moteur `fast`.)*

## Conséquences

- Les runs de l'API produisent désormais des résultats : un run qui touche le test compte comme un essai (D62, D72). Le statut `partial` reste possible pour un moteur qui s'arrête après la passe B.
- La passe C écrit `fill_price` dans ses trades ; les fixtures et le schéma de l'app doivent suivre (session app).
- Le rapport HTML est volontairement simple ; les vues détaillées sont celles de l'app.

## Alternatives écartées

- **Un runner propre au worker** : deux chemins de calcul auraient pu diverger entre la CLI et l'API.
- **Comparer la version au dernier run seulement** : un retour à un ancien contenu sous une version déjà utilisée serait passé.
- **Calculer les métriques sur les deux profils au même niveau** : D77 réserve le verdict au profil de référence ; le profil défensif est rapporté à côté (`metrics_defensive.json`).
