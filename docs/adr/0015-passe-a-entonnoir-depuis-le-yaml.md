# 0015 — Passe A : l'entonnoir exécuté depuis le YAML

- Statut : Acceptée
- Date : 2026-12-13
- Exigences : BACKLOG P1-08 ; STRATEGY_TEMPLATE §2 et §3 ; SPEC v1.1 MAR-001, MAR-002, SCN-001 à SCN-006, section 14 ; décisions D43, D60, D62, D65, D66 ; complète les ADR 0003 et 0013

## Contexte

La cascade de P1-06 (`features/cascade.py`) codait l'entonnoir de Noam en Python : scans, registre SCN-006, filtres et classement. La passe A doit exécuter les sections `universe`, `regime` et `funnel` de **n'importe quelle** stratégie YAML, sans règle propre à Noam dans `engine/` (règle d'or 3).

Elle doit aussi :

- enregistrer pour chaque titre de la watchlist et chaque séance les critères ratés (D65). Cette liste sert aux trajectoires fantômes de P1-09 ;
- rendre les variantes de base V0 à V3 (D66) jouables par un simple réglage du YAML.

## Décision

1. **Compilation.** Une stratégie est compilée une fois en `FunnelPlan`. Les expressions par titre deviennent des programmes du magasin de features (ADR 0013), nommés d'après leur place :
   - `branch:<étage>:<branche>` et `keep:<étage>` ;
   - `crit:<critère>`, `bonus:<étage>:<j>` et `rank:<étage>:<j>` ;
   - `level:<nom>`.

   Le magasin d'une stratégie est donc propre à son jeu de programmes : il est calculé au premier run, puis réutilisé.
2. **Registre générique des candidats** (`strategy/blocks/candidates.py`).
   - **Membres.** Il y a un membre par couple (titre, branche). Une branche daily est valide `valid_sessions` séances. Une branche weekly est valide jusqu'à la fin de semaine suivante. Une branche `at: open` est candidate à partir de la séance même.
   - **Rétention.** La rétention `hysteresis` maintient un membre qui expire quand trois conditions sont réunies : `keep_while` est vrai, la vérification a lieu à la bonne cadence, et la dernière détection date de moins de `max_sessions_without_detection` séances.
   - **Remplacement.** Une nouvelle détection par une branche de même cadence remplace les membres maintenus.
   - **Équivalence.** Avec ces règles, le registre donne exactement les candidats et les étiquettes de `retention.py` (SCN-006). Un test par propriétés le vérifie sur des séquences tirées au hasard.
3. **Échauffement.** Le registre part de la première séance des données, quel que soit le début du run. La liste d'une séance ne dépend donc pas de la période demandée.
4. **Lecture à D−1.** Les détections exigent que le titre soit dans l'univers de la séance évaluée. Un candidat de D doit être dans l'univers de D. Les critères, les clés de classement et les niveaux sont lus sur la ligne de D−1. Une valeur manquante vaut INCONNU et élimine.
5. **Seuils d'achat de l'univers.** `price_min` et `dollar_volume_min` (MAR-002) forment un étage `tradable` placé avant le premier `rank`. L'univers des percentiles reste MAR-001. La passe A refuse tout autre univers que celui de référence, ainsi que `fixed_symbols` (P2).
6. **Critères ratés.** Chaque ligne du `funnel_log` porte :
   - la liste des critères FAUX et celle des critères INCONNUS, **tous** critères confondus ;
   - leur nombre ;
   - l'étage qui l'a arrêtée (filtre, troncature ou `regime`).

   Les valeurs et les seuils ne sont pas copiés dans le journal. Ils se relisent à la demande sur le magasin : `noam features explain` le fait aujourd'hui pour le catalogue de P1-06 (identique à V0), une option `--strategy` l'étendra à tout YAML.
7. **Régime.** Les conditions sont évaluées sur la ligne du SPY à D−1. Un nom sans préfixe désigne le SPY ; `VIX` vient de `base/market/vix.parquet`. La SA de Noam n'a en passe A que sa partie daily : comptes des conditions défavorables et blocage si une donnée manque. Le multiplicateur, qui dépend de la note de séance, relève des passes B et C.
8. **Verrou des périodes.** `noam funnel` applique `check_run_period` (D62). Un run qui touche la validation est refusé sans `--unlock-validation`. Chaque déverrouillage est journalisé dans `DATA_ROOT/logs/validation_unlocks.jsonl`.

## Conséquences

- Le YAML de Noam (`strategies/noam_breakout_long/`) redonne la cascade de P1-06 ligne à ligne : mêmes candidats, même liste, mêmes rangs. Un test le vérifie sur un marché synthétique, un autre sur les données réelles de 2018 à 2024 (passe A en 30 s, BACKLOG P1-08).
- **Variantes V0 à V3 (D66).**
  - Les quatre variantes s'écrivent dans le YAML : V0 (règles actuelles), V1 (`base_len(5, 25, least(4 * ADR20, 35))` et de même pour `base_high` et `base_updown`), V2 (TEC-007 en `bonus`, clé `-BONUS`), V3 (`dollar_volume_min: 10000000`).
  - Pour V1, le langage a reçu deux ajouts génériques : `least(a, b, …)` et `greatest(a, b, …)`, minimum et maximum d'une même séance, et une expression sans dimension, lue à la séance évaluée, comme amplitude maximale des fonctions `base_*`.
- `features/cascade.py` reste l'outil de validation de P1-06. La passe A ne l'utilise pas.
- **Régime inconnu non bloquant** (`block_entries_if_unknown: false`, décision du 2026-12-13) : lecture défensive. En mode count, une condition inconnue compte comme défavorable ; en mode activation, le régime est lu `inactive`.

## Alternatives écartées

- **Réutiliser `retention.py` tel quel.** Il est propre aux scans de Noam (étiquettes SCN-003, SCN-004, SCN-006) : ce serait une règle de stratégie dans le moteur.
- **Copier valeurs et seuils de chaque critère raté dans le journal.** Le volume serait multiplié par dix, alors que `explain` les retrouve.
- **Échauffement limité à `warmup_sessions` avant le run.** La liste d'une séance dépendrait alors du début du run, et le test de causalité serait plus faible.
