# 0024 — Passe C : le portefeuille

- Statut : Acceptée
- Date : 2026-12-14
- Exigences : BACKLOG P1-11 ; SPEC v1.1 section 14 (SA), MM-001 à MM-009, EXP-001 à EXP-004 (HR-01 à HR-04), EXP-006, EXE-004, EXE-005, cas V02, V10, V11, V12, V13, V16, V17, V18, V20 ; décisions D12, D52, D53, D66, D70, D75 ; complète les ADR 0003, 0010, 0011 et 0021

## Contexte

La passe B donne, pour chaque signal exécuté, deux chemins sans quantités : trois stops ou un stop unique (ADR 0021). La passe C doit en faire un portefeuille :

- choisir les entrées autorisées ;
- fixer les quantités et le montage ;
- convertir les événements en ordres ;
- payer les coûts ;
- tenir l'equity, les paliers défensifs et le journal des refus.

Elle doit rester rapide (rejouable seule pour comparer des règles de risque), causale et déterministe. Les termes de la SA qui ne dépendent pas du portefeuille (gap du SPY, watchlist, Top10) demandent les barres minute de toute la watchlist : ils ne peuvent être lus qu'en passe B.

## Décision

1. **Découpage.**
   - `strategy/blocks/sizing.py` : budget, montage, coûts et contrôles, fonctions pures.
   - `strategy/blocks/progressive.py` : paliers défensifs (MM-004) et permission exceptionnelle (MM-009).
   - `strategy/blocks/regime.py` : note de séance et valeur de la SA (section 14).
   - `guards/entry.py` : paramètres de HR-01 à HR-04, séances bloquées par HR-03, index des earnings pour HR-04.
   - `engine/portfolio.py` : simulateur pur. Il ne lit rien sur le disque et est testé sans données.
   - `engine/pass_c.py` : lecture des sorties des passes A et B, écriture des résultats, `noam portfolio`.
2. **Ajouts à la passe B.** Ils restent indépendants du portefeuille.
   - `session_note.parquet`, à chaque minute de décision (minute d'un fill ACTIONNABLE), pour la SA :
     - gap du SPY ;
     - taille de la watchlist, nombre de membres avec un prix, nombre de membres en hausse ;
     - membres du Top10 en hausse.

     La watchlist regroupe les lignes ACTIONNABLE qui portent au moins un scan non calculé à l'ouverture. Un membre sans trade depuis l'ouverture compte « pas en hausse ». La note est inconnue, et les entrées sont alors bloquées, seulement si la watchlist est vide ou si aucun membre n'a de prix (D75).
   - `marks.parquet` : prix ajusté et clôture de la veille des chemins ouverts, à chaque minute de décision et à la clôture. Le prix est le dernier cours avant la minute, sinon l'Open de la minute.
   - Le volume de la barre sur chaque sortie, et le facteur de J1 dans le résumé des chemins.
3. **Ordre d'un pas** (EXE-005). Une file triée par (instant, classe, rang). À un même instant :
   1. les événements des trades détenus, dans l'ordre de la passe B ;
   2. les nouvelles entrées, classées par `risk.priority` : `-QG_SCORE`, `-MOM_RATING`, `instrument_id`. Les clés sont lues à D−1, une valeur inconnue passe en dernier. Ce classement est littéral : ce n'est pas le rang `BONUS` de la passe A ;
   3. la clôture de séance.
4. **Contrôles d'une entrée**, à l'instant de son fill. Le premier échec est le motif ; tous les échecs sont journalisés.
   1. Un seul trade par titre (`already_held`).
   2. HR-03 : veille d'un événement macro, ou calendrier absent.
   3. HR-04 :
      - intervalle de 72 h depuis l'horodatage d'acceptation EDGAR ; une annonce déjà passée le matin ne bloque pas ;
      - 6-K et horodatage absent : ouverture ou clôture de la séance ;
      - date approchée : bloquante sur les 7 jours qui précèdent le dépôt ;
      - titre sans date à ±100 jours : marqué `earnings_unknown`, non bloqué (D52).
   4. Régime : donnée daily inconnue (`regime_blocked`) ou note de séance inconnue (`sa_unknown`).
   5. HR-01 (trades risqués ouverts) et HR-02 (nouvelles positions dans la séance).
   6. Sizing.
5. **Sizing** (MM-001, MM-005 à MM-007, EXP-006, EXE-004).
   - Le sizing se fait au prix limite de l'ordre.
   - Budget = equity × min(taux × SA, `cap_pct`). Le taux est celui du palier défensif, ou de MM-009 si la permission s'applique.
   - La quantité retenue est la plus grande qui respecte toutes les contraintes, dans cet ordre :
     - risque + coûts estimés (commissions et slippage) ≤ budget ;
     - commissions prévues (entrée + un ordre par stop non vide) ≤ 20 % de Σ q × (limite − stop). Le slippage n'entre pas dans ce ratio (D75) ;
     - espèces ;
     - plafond par titre et exposition totale ;
     - risque agrégé : Σ q × max(0, E − stop) ≤ 3 % de l'equity. Un trade libre compte 0 (D75) ;
     - 1 % du volume de la minute du fill (D75).
   - Montage : trois stops si Q ≥ 3 (floor(Q / 3) par tranche, le reste sur le stop final), sinon stop unique. Si le contrôle des coûts refuse trois stops, la passe C essaie 2 puis 1 action sur stop unique.
   - Q plafonnée par le volume : le reste est annulé, et le montage et les coûts sont recalculés sur la Q plafonnée. Sous une action, l'entrée est refusée.
   - Sans quantité admissible, le motif est la contrainte qui échoue.
   - Les plafonds ne sont contrôlés qu'avant un nouvel ordre.
6. **Exécution des événements.**
   - Les quantités sont en actions à l'échelle de J1 : un split les multiplie par le `scale` du chemin.
   - Un stop de tranche vend sa tranche. Une vente partielle vend floor(pct × détenu), au moins 1 action et au plus le détenu, répartie entre tranches au plus grand reste (à égalité, le stop le plus éloigné d'abord).
   - Prix de sortie : prix du chemin moins le slippage du palier de l'entrée, arrondi au cent à l'échelle de la séance.
   - Une commission est payée par ordre exécuté.
   - Les sorties ne sont pas plafonnées par le volume, mais les dépassements de 1 % sont comptés.
7. **Résultats d'un trade.**
   - R_monétaire = Σ q × (E − stop) au fill + coûts estimés du plan, figé au fill.
   - r = PnL net / R_monétaire, compté à la clôture complète du trade (MM-008).
   - Paliers défensifs (MM-004) :
     - dette de pertes L = max(0, L − r) ;
     - descente d'un palier après 2 pertes de suite ou dès que L ≥ 4 R ;
     - remontée après 6 R de gains et 3 gains au palier ;
     - compteurs remis à zéro à chaque changement.

     Les paliers sont activés dans le YAML de Noam (0.4.0). MM-009 est codée et désactivée (D12).
8. **Equity.**
   - Equity = espèces + positions au dernier cours connu, lu dans les `marks` de la passe B. Tant qu'un titre n'a pas traité dans la séance, la clôture de D−1 sert de cours.
   - Le terme Holdings de la note de séance se calcule sur ces mêmes cours.
   - Une ligne d'equity est écrite par séance.
9. **Sorties** dans `runs/portfolio/<id>/<du>_<au>_<hash12>_<capital>usd/` :
   - `trades.parquet` (quantités, montage, R_monétaire, r, marque `earnings_unknown`) ;
   - `fills.parquet` ;
   - `decisions.parquet` (chaque signal, pris ou refusé, avec le motif, tous les échecs, le budget et la contrainte limitante) ;
   - `equity.parquet` ;
   - `ladder.parquet` ;
   - `manifest.json` ;
   - `stats.md`, qui ne contient que des comptes : trades par mois, refus par motif, montages, contraintes limitantes, types de sortie, cas D75, marques D63. Il ne donne aucun gain (D66).
10. **Commande** : `noam portfolio --strategy <id> --from --to --capital 10000 --capital 50000`.
    - Elle relit le run de la passe B de la même version de la stratégie et de la même période ; sans ce run, elle s'arrête.
    - Le verrou de la période de validation (D62) s'applique.
    - Une stratégie short est refusée.

## Écart entre backtest et live : le VIX

La partie daily de la SA lit le VIX à la **clôture de D−1**, comme tout indicateur daily d'entrée (règle d'or 1). En live, l'opérateur voit le VIX courant au moment de la décision.

Un VIX qui franchit le seuil `vix_max` dans la séance change donc la SA en live, mais pas en backtest. Le backtest réagit avec une séance de retard aux chocs de volatilité intraday, dans les deux sens :

- il reste trop agressif le premier jour d'un choc ;
- il reste trop prudent le jour d'une détente.

Ce choix est validé par le propriétaire (D75). Le runtime live (P3) devra soit lire aussi la clôture de D−1, pour que le live reste équivalent au backtest, soit journaliser les deux valeurs pour mesurer l'écart.

## Conséquences

- La passe C se rejoue seule en quelques secondes pour comparer des règles de risque, des hard rules ou des coûts. Les ajouts à la passe B changent son hash : un run de la passe B antérieur à la version 0.4.0 doit être relancé.
- Le compte des trades par mois (D66, D70) se lit dans `stats.md` sans exposer de gain.
- Limites connues :
  - pas de stress des coûts de sortie (slippage ×2, ×3) ;
  - long seulement ;
  - les quantités ne servent qu'à la passe C. Une petite position à stop unique peut donc atteindre la règle « J4 STOPPED » de la passe B autrement que la même position en trois tranches. Les deux chemins sont calculés, et la passe C prend celui de son montage.

## Alternatives écartées

- **Calculer toute la note de séance en passe C** : il faudrait relire les barres minute de la watchlist, et la passe C perdrait sa rapidité.
- **Equity à la clôture de D−1 seulement** : plus simple, mais le budget d'un trade pris en séance ignorerait les gains et pertes latents du jour, que le live voit.
- **Plafonner aussi les sorties à 1 % du volume** : il faudrait fractionner les sorties sur plusieurs barres, ce qui n'est ni dans la SPEC ni dans les décisions. Les dépassements sont comptés à la place.
- **Classer par le rang `BONUS` de la passe A** : EXE-005 nomme explicitement Quality Growth, le rating de momentum puis `instrument_id`.
