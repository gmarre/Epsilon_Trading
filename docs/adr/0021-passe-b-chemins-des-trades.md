# 0021 — Passe B, partie 2 : les chemins des trades

- Statut : Acceptée
- Date : 2026-12-14
- Exigences : BACKLOG P1-10 ; STRATEGY_TEMPLATE §6 ; SPEC v1.1 TG-001 à TG-006, MM-006, EXE-001, EXE-003, EXE-005, EXP-005 (HR-05), cas V03, V06, V09, V15 ; décisions D63, D65, D71, D73 ; complète les ADR 0003 et 0016

## Contexte

La passe B donne les signaux d'entrée exécutés (ADR 0016). Il faut suivre chaque trade jusqu'à sa sortie selon la section `management` de la stratégie et la hard rule HR-05, sans connaître le portefeuille : les quantités, le sizing et les coûts relèvent de la passe C (ADR 0003). Les règles de gestion de Noam dépendent pourtant du montage des stops : trois tranches (MM-006) ou un stop unique sous trois actions. Elles doivent aussi rester causales, déterministes et assez rapides pour dix ans de barres minute lues sur un disque USB.

## Décision

1. **Découpage.**
   - `strategy/blocks/management.py` contient les fonctions pures : arrondis au tick, stops des tranches, niveaux en R, prix du palier EXT50, palier de slippage, conditions du réexamen, stops visés par un passage au BE.
   - `guards/earnings.py` lit les paramètres de HR-05 (durcis par `account_rules`) et donne les séances de revue.
   - `engine/paths.py` porte l'automate d'un trade (`Path`). Il est testé sans disque.
   - `engine/path_book.py` ouvre et fait avancer les chemins séance par séance.
   - `engine/pass_b.py` lit les données et écrit les sorties.
2. **Deux chemins par signal exécuté**, un par montage : `tranches` (stops à E − f × D pour chaque fraction de `risk.tranches.stops`) et `single` (stop final seul, sous `min_qty_for_tranches` actions). La passe C choisit le chemin selon la quantité. Les fractions à quatre décimales d'une fraction simple sont lues comme elle (0,3333 → 1/3).
3. **Événements sans quantités.** Un chemin est une suite d'événements horodatés :
   - stop d'une tranche (100 % de la tranche) ;
   - vente partielle en % du restant ;
   - sortie de tout ;
   - déplacement de stop ;
   - passage à « libre » (tous les stops au BE ou au-dessus, HR-01).

   La passe C les convertit en quantités entières (plus grand reste). Un stop d'une tranche vidée par une vente partielle n'y fait rien.
4. **Prix.**
   - Tous les prix d'un chemin sont à l'échelle de J1 : une barre de la séance t est multipliée par F(t) / F(J1), conservé dans `scale`, qui est aussi le facteur des quantités après un split.
   - Un short est simulé sur les prix opposés.
   - E = Open de la minute du fill + slippage × 1 du palier DVOL20 de D−1, arrondi au cent supérieur. Le palier est gardé pour les autres ordres du trade, et la passe C applique le stress des coûts.
   - R_prix = E − stop initial et BE = E (TG-001).
   - Les stops des tranches sont arrondis au tick inférieur, les niveaux en R et EXT50 au tick supérieur.
5. **Une barre minute**, dans l'ordre d'EXE-005 :
   1. stops traversés à l'ouverture, exécutés à l'Open ;
   2. décisions prises à l'Open : revue HR-05, puis réexamen du jour ;
   3. stops touchés dans la barre, exécutés au stop ;
   4. prises de profit (objectif en R, puis paliers d'extension croissants). Ce sont des ordres limites posés à l'avance, exécutés au niveau si le High le dépasse d'au moins `through_ticks` tick, ou à l'Open si la barre ouvre au-delà (D71). Il n'y en a jamais dans une barre qui a touché un stop (cas défavorable, V09) ;
   5. seuils touchés par le High : passage au BE (D73 : par construction ou parmi les stops actifs, paramètre `select`) et stop suiveur. Leur effet commence à la barre suivante.

   Un stop relevé au niveau ou au-dessus du prix courant vend à ce prix (EXE-001 : « J4 temps »).
6. **Clôture d'une séance.** Les conditions de sortie (`exit_on_close_condition`, `time_exit`) vendent à l'Open officiel de la séance suivante, ou à cette clôture si `execute: close`. Les stops restent en place jusque-là. Le dernier jour du run, le reste est vendu à la clôture officielle (`period_end`). Un titre qui n'a plus de données sort au dernier prix connu (`data_end`). Aucune donnée postérieure à `--to` n'est lue.
7. **HR-05.**
   - La séance de revue est la veille de la séance de réaction : la veille d'une annonce avant l'ouverture (heure inconnue et dépôt en séance compris, D53), le jour même d'une annonce après la clôture.
   - Une date approchée est supposée tomber avant l'ouverture du jour situé `proxy_window_days` jours avant le dépôt.
   - Les dates 6-K passent par `guard_dates`.
   - La revue a lieu à `review_minutes_before_close` de la clôture, sur la clôture de la barre précédente, avec une sortie au marché à l'Open de la minute de revue.
   - Choix technique : un ADR20 de D−1 inconnu fait sortir le trade, car une donnée manquante ne garde jamais un risque.
   - Sans `events/earnings.parquet`, la passe B s'arrête.
8. **Résultats par chemin.**
   - Type de sortie : l'événement qui solde la position.
   - MAE et MFE en R : plus bas et plus haut depuis l'entrée. Dans la barre de sortie, seul le prix de sortie compte.
   - Heure de passage à libre.
   - Premier jour où 1R et 2R sont atteints, avec les marques `late_1r` et `late_2r` (seuil atteint après la fin de la règle, D71).
   - Revues HR-05.
   - Marque D63 : entrée marquée, ou stop ou objectif exécuté sur une barre corrigée ou exemptée hors Open.
9. **Une seule boucle de séances.** De la première séance des candidats jusqu'à `--to`, la lecture minute (pré-lue une séance à l'avance) porte sur les candidats de la séance et sur les titres détenus. On y ajoute les candidats de la veille, dont les fills ouvrent des chemins avant que la séance soit traitée. Dans une séance, un chemin saute en une opération numpy jusqu'à la prochaine barre où il peut se passer quelque chose (stop, niveau, minute de revue).
10. **Sorties** : `paths.parquet` (une ligne par chemin, avec les clés du signal) et `trade_paths.parquet` (événements). `stats.md` donne les comptes par type de sortie, sans résultat en R ni en dollars (D66).

## Conséquences

- La même gestion tourne sur les trades réels et fantômes (D65). La passe C n'a plus de barres à relire.
- Le statut libre et le réexamen J4 supposent des tranches non vides. Pour quelques actions, une vente partielle peut vider une tranche. La passe C recalcule alors le statut libre à partir des déplacements de stops et des quantités. Le choix de branche de J4 (« un stop a été exécuté ») reste celui du chemin : c'est une limite connue des très petites positions.
- Après un split, les niveaux sont arrondis au tick à l'échelle de J1, pas à celle de la séance.
- Exemple de TG-005 : le palier 8 (AVGC50 = 100, ATR14 = 2) vaut 114,04, premier tick où EXT50 ≥ 8 (à 114,03, EXT50 vaut 7,999). La SPEC r7 a corrigé son exemple, qui donnait 114,03 (D74).
- Restent à faire :
  - l'option `path_resolution: daily_with_minute_fallback`. Elle n'économise rien ici, puisque la partition minute de chaque séance est lue de toute façon pour les candidats ;
  - la parallélisation par blocs de séances ;
  - le cache des chemins, qui dépend du découpage du dossier de run de P1-13 ;
  - la limite de participation de 1 % du volume (EXE-004), qui relève de la passe C.

## Alternatives écartées

- **Simuler les quantités en passe B** : le chemin dépendrait de l'equity et du sizing, donc du portefeuille. Toute variante de risque ou de coûts imposerait de relire les barres minute.
- **Une passe séparée pour les chemins après les signaux** : elle relirait chaque partition minute une seconde fois sur le disque USB.
- **Boucle minute par minute pour chaque chemin** : simple, mais environ 390 itérations Python par jour détenu ; le saut au prochain événement donne le même résultat. La boucle minute par minute reste le mode de référence de P1-12.
