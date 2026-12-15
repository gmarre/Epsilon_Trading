# 0027 — Mode de référence minute par minute et équivalence avec les passes B + C

- Statut : Acceptée
- Date : 2026-12-15
- Exigences : SPEC v1.1 EXE-003, EXE-005 ; décisions D63, D76, D77 ; complète les ADR 0003, 0021 et 0024

## Contexte

Le moteur rapide sépare les chemins de prix (passe B) du portefeuille (passe C, ADR 0003). Cette séparation n'est sûre que si elle donne les mêmes décisions qu'une simulation qui avance minute par minute, comme le fera le runtime live. P1-12 demande ce mode de référence et un test d'équivalence : sur 3 mois et 20 titres, mêmes trades et même equity.

En l'écrivant, un décalage est apparu dans le moteur rapide : la note de séance (D75) et les marques de prix étaient lues à la minute du signal, alors que la décision d'entrée se prend quand l'ordre est exécuté, à l'Open de la minute suivante.

## Décision

- **Minute de décision = minute du fill** (minute du signal + 1). La passe B écrit la note de séance et les marques à cette minute ; la passe C les lit à cette minute (`Candidate.decision_minute`). Ce changement touche le moteur rapide et précède le mode de référence.
- **Mode de référence** (`engine/reference.py`, commande `noam reference`) : une boucle d'événements par séance et par barre 1 min.
  - À la fin de la barre k, l'état intraday est recalculé sur les barres connues jusqu'à k, jamais sur la séance entière.
  - Un signal de la barre k pose un ordre limite ; il est exécuté à l'Open de la barre k + 1 si cette barre existe et si l'Open est dans la limite (EXE-003). Sinon, c'est une non-exécution, comptée.
  - Le portefeuille décide à l'instant du fill, avec les mêmes contrôles et le même sizing que la passe C.
  - Seuls les trades pris et les trades à blanc (D76) sont suivis, barre par barre, par le même automate `Path` que la passe B ; leurs événements vont au portefeuille au fil de l'eau.
  - Tous les profils de la stratégie (D77) tournent dans la même boucle, chacun avec son portefeuille et ses chemins.
- **Mêmes blocs, découpés pas à pas** : `Path` (`begin_day`, `on_bar`, `run_bars`, `end_day`), le carnet de chemins et le portefeuille (`push_candidate`, `push_close`, `push_event`, `run_until`, `finish`) servent aux deux modes. Le moteur rapide appelle les mêmes étapes en bloc.
- **Conventions communes**, gardées identiques pour pouvoir comparer :
  - le plafond de participation lit le volume de la barre du fill ;
  - à un même instant, les événements des trades détenus passent avant les nouvelles entrées, et un nouveau trade joue sa barre de fill avant l'entrée suivante (EXE-005, ADR 0024) ;
  - les corrections de mauvais ticks des barres minute (D63) sont celles de la base.
- **Équivalence** (`engine/equivalence.py`) : sur une période et N titres choisis parmi les plus souvent ACTIONNABLES (ou donnés), la passe B restreinte, la passe C de chaque profil et le mode de référence tournent sur les mêmes candidats. On compare les trades (valeurs à 1e-6 USD), l'equity quotidienne et les décisions (signal, motif, trade à blanc). Sortie : `runs/reference/<id>/<période>_<hash>_<n>t_<capital>usd/equivalence.md` et `manifest.json`, en comptes et écarts seulement.

## Conséquences

- Vérifié (comptes seulement, aucun gain) :
  - données synthétiques (test unitaire, 3 titres, une semaine) : 82 décisions et 4 trades par profil, identiques ;
  - T1 2021, 20 titres les plus souvent ACTIONNABLES, 28 000 $ : 438 candidats, 2 trades et 11 décisions par profil, écarts nuls ;
  - T1 2022, 20 titres les plus exécutés : 330 candidats, 285 décisions par profil, 18 trades en risque constant et 7 en profil défensif, écarts nuls.
- Le mode de référence est environ deux fois plus lent que les passes B + C sur 20 titres (6 min 18 s contre 3 min 21 s au T1 2022), et son coût croît avec le nombre de titres. Il sert à valider, pas à chercher.
- Sur l'entraînement complet, la correction de la minute de décision fait passer le profil défensif de 8 à 9 trades à 28 000 $ ; le profil de référence reste à 236 (D64 remplie).
- Les fixtures de chemins rejouent chaque chemin barre par barre et vérifient qu'il donne les mêmes événements que le mode en bloc.

## Alternatives écartées

- **Décider à la minute du signal** : la note et les prix auraient précédé l'exécution d'une barre. Ce n'est pas une fuite du futur, mais ce n'est pas l'instant où l'ordre est exécuté, ni celui du live.
- **Un second moteur écrit à part** : il aurait validé une autre implémentation que celle du moteur rapide. Le découpage pas à pas des mêmes blocs teste le code qui tourne.
- **Suivre tous les signaux en mode de référence** : inutile, seuls les trades pris et les trades à blanc agissent sur le portefeuille.
