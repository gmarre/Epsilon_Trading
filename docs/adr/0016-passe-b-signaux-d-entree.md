# 0016 — Passe B, partie 1 : les signaux d'entrée intraday

- Statut : Acceptée
- Date : 2026-12-14
- Exigences : BACKLOG P1-09 ; STRATEGY_TEMPLATE §2.4, §2.8 et §4 ; SPEC v1.1 ENT-001 à ENT-008, EXE-003, MAR-003, cas V01, V04, V05, V19, V28 ; décisions D63, D65, D67, D68 ; complète les ADR 0007, 0014 et 0015

## Contexte

La passe A donne, pour chaque séance D, la liste ACTIONNABLE et ses niveaux figés à D−1. La passe B doit trouver dans les barres minute de D les entrées de la stratégie :

- seuil ;
- nouveau franchissement ;
- filtres intraday ;
- stop initial ;
- ordre limite EXE-003.

Elle doit le faire sans règle propre à Noam dans `engine/`, sans fuite du futur, et assez vite pour dix ans de données sur un disque USB. Elle doit aussi rejouer les mêmes entrées sur les titres écartés par un seul critère (trajectoires fantômes, D65).

## Décision

1. **Découpage.**
   - `features/intraday.py` calcule l'état causal des barres d'une séance : VWAP et volume cumulé des barres avant m, LOD et HOD avec l'Open de m, clôture précédente, Open de la minute m + 1, OR, barres de 5 minutes.
   - `strategy/blocks/triggers.py` donne les seuils, le franchissement et le stop initial.
   - `strategy/blocks/orders.py` donne la limite EXE-003 et l'exécution.
   - `engine/signals.py` assemble une séance. C'est une fonction pure, testée sans disque.
   - `engine/pass_b.py` lit les données et écrit les sorties.
   - Les blocs sont des fonctions pures réutilisables par le runtime live.
2. **Un seul seuil par déclencheur et par séance (D68).** T = max(haut de l'OR, pivot) + 1 tick, arrondi au tick. Il est constant après son activation, d'où le franchissement en une expression vectorisée : un signal dans m ⇔ la barre atteint T et la clôture de la barre précédente est strictement de l'autre côté. Cette règle équivaut à l'automate « désarmé après un signal, réarmé par une clôture sous T » : une barre qui n'atteint pas T clôture forcément sous T.
3. **Gap contre le trade** : paramètre `against_gap` du déclencheur (`keep`, `level_only`, `skip`). Le gap compare l'ouverture officielle de D (day aggs) à la clôture de D−1, en prix ajustés, avec une tolérance relative de 1e-9 (une ouverture égale n'est pas un gap).
4. **Échelle.** Les niveaux et les valeurs de D−1 sont convertis à l'échelle de D par (F(D) / F(D−1))^e. L'exposant e est conservé par le compilateur dans `Program.scale`. Les barres minute restent en prix bruts. Les programmes `d1:<NOM>` du magasin donnent les valeurs de D−1 lues par l'entrée, dont `ATR14`, `ADR20`, `AVGV_RTH50` et `DVOL20` toujours.
5. **Tous les signaux sont gardés**, acceptés ou non, avec :
   - le statut de chaque filtre (`f:<id>`) ;
   - la liste des filtres ratés ;
   - l'issue : `refused`, `no_order`, `not_filled` ou `filled`.
   La passe C applique ensuite les règles de portefeuille : un trade par titre à la fois, réentrée après une sortie, hard rules.
6. **Exécution** à l'Open de la minute m + 1 seulement si cette barre existe. Sans barre dans la minute suivante, l'ordre réel aurait expiré après son délai : non exécuté.
7. **Qualité (D63).** Le signal est marqué (`flag_threshold`, `flag_signal_bar`, `flag_stop`, `flagged`) quand le seuil, la barre du signal ou le stop vient d'une barre corrigée ou exemptée. Un extrême n'est marqué que si aucune barre ordinaire ne l'atteint aussi.
8. **Lecture.**
   - Les barres minute d'une séance sont lues pour les seuls tickers candidats : filtre poussé au lecteur Parquet, partitions triées par ticker. La table de corrections de l'année est lue une fois.
   - La séance suivante est pré-lue dans un fil pendant le calcul de la séance courante (ADR 0007).
9. **Fantômes** (`--ghosts`) : lignes de la passe A avec `n_failed = 1`, marquées `ghost` avec le critère manqué (`ghost_reason`), mêmes déclencheurs et mêmes filtres.

## Conséquences

- Le journal des signaux sert d'entrée à P1-10 : chemin du trade depuis l'exécution. Il sert aussi à P1-11 (portefeuille) et à P1-18 (fantômes, refus par filtre).
- Avec une capitalisation toujours inconnue en P1, ENT-002 vaut VRAI ou INCONNU, jamais FAUX : l'INCONNU signifie « RVOL insuffisant, capitalisation inconnue ».
- Une barre qui touche T mais clôture dessous réarme aussitôt (règle D68 à la lettre) : plusieurs signaux d'affilée sont possibles sur un titre qui hésite au seuil. Chacun est évalué ; la passe C n'en exécute qu'un tant que le trade est ouvert.
- `daily_next_open` n'est pas exécuté par la passe B : il apparaît dans les blocs manquants (P2).
- Seul le facteur d'ajustement du titre est appliqué. Une série de référence (`SPY.C`) lue par un filtre d'entrée reste à l'échelle de D−1, sans effet tant que les ETF de référence n'ont pas de split sur la période.

## Alternatives écartées

- **Boucle minute par minute avec un automate d'armement** : équivalente pour un seuil constant (point 2), mais bien plus lente en Python. Elle reviendra avec le mode de référence P1-12, qui doit redonner les mêmes signaux.
- **Entrée estimée au prix de la barre plutôt qu'à T** : les filtres de la SPEC (ENT-003, ENT-004) portent sur l'entrée prévue. Le prix réel est l'Open suivant, contrôlé par la limite.
- **Ajuster les barres minute à l'échelle de D−1** : il faudrait réécrire toutes les barres. Convertir les quelques valeurs figées est plus simple et garde des prix minute cotés.
