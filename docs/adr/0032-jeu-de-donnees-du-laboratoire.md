# 0032 — Jeu de données du laboratoire breakout

- Statut : Acceptée (choix confirmés par le propriétaire le 2026-12-15, voir « Choix confirmés »)
- Date : 2026-12-15
- Décision du propriétaire : D83 ; plan : `docs/PLAN_V2.md`, phase 1
- Code : `backend/src/noam/lab/`, `strategies/breakout_lab/`

## Contexte

D83 garde l'entonnoir de Noam (univers, tendance, momentum de la V2), son entrée et sa gestion, et revoit seulement la détection de la consolidation. Pour l'apprendre sur l'entraînement, il faut un tableau : pour chaque candidat, ce qu'on sait à la clôture de D-1, puis ce qui s'est passé le jour D.

## Décision

`noam lab dataset` écrit ce tableau pour la stratégie `breakout_lab`, sur l'**entraînement seulement** : le code refuse toute période qui touche le test ou la validation.

### Lignes

- Une ligne = un titre × une séance D, si le titre passe à la clôture de D-1 l'univers (MAR-001, C ≥ 5, DVOL20 ≥ 20 M$), la tendance (TEC-002, TEC-003) et le momentum (MOM-001 à MOM-004, TEC-004, TEC-005) de la V2.
- Aucun scan ni aucune base n'est exigé. Dans le YAML, l'étage des scans garde ceux de la 0.7.1, qui forment la watchlist de la note de séance (D81), et une branche `tous` laisse passer les autres titres. La colonne `scans` dit quels scans ont retenu le titre, pour information.

### Unités

- **1 ADR = l'ADR20 de D-1** du titre, en % du cours. Une distance de 2 vaut deux amplitudes quotidiennes ordinaires.
- Prix ajustés des splits. Chaque mesure est un rapport : un split postérieur ne la change pas.
- n vaut 3, 5, 10, 15 et 20 séances, D-1 compris.

### Mesures à D-1

| Colonnes | Définition |
|---|---|
| `imp{n}_rise_adr` | Hausse de la dernière jambe creux pivot → sommet pivot, (sommet / creux - 1), en ADR |
| `imp{n}_days`, `imp{n}_age` | Durée de la jambe ; séances écoulées depuis son sommet |
| `imp{n}_top_dist_adr` | Distance de la clôture au sommet de la jambe (négative au-dessus) |
| `chan{n}_slope_adr` | Pente de la droite de régression des n dernières clôtures, en ADR par séance |
| `chan{n}_width_adr` | Écart-type des résidus autour de cette droite, en ADR (somme des carrés divisée par n) |
| `range{n}_to_imp`, `body{n}_to_imp` | Amplitude moyenne (H/L - 1) et corps moyen (valeur absolue de C/O - 1) des n séances, rapportés à ceux de l'impulsion |
| `nr4`, `nr7` | Amplitude H - L de D-1 strictement sous celle des 3 ou 6 séances précédentes |
| `inside_bar` | Bougie de D-1 incluse dans celle de D-2 (égalité admise) |
| `vol{n}_slope` | Pente de la régression du volume, divisée par le volume moyen des n séances |
| `vol{n}_to_imp`, `vol{n}_to_avg50` | Volume moyen des n séances, rapporté à celui de l'impulsion et à AVGV50 |
| `high3_dist_adr`, `high5_dist_adr`, `high20_dist_adr` | Distance de la clôture au plus haut des 3, 5 et 20 dernières séances |
| `sma10_dist_adr`, `sma20_dist_adr`, `sma50_dist_adr` | Distance de la clôture à sa moyenne mobile (positive au-dessus) |
| `base_len` | Durée de la base CON-001 de la V2 ; 0 sans base |
| `rs25`, `ext50`, `adr20`, `mom_rating` | Comme dans la V2 |

**Impulsion à l'échelle n.** Le sommet pivot est un plus haut strictement au-dessus des n séances qui précèdent et des 2 qui suivent : un pivot n'est connu que 2 séances plus tard (TEC-001, D61). Le creux pivot se lit de même sur les plus bas ; c'est le dernier avant le sommet. La jambe reste la même jusqu'au prochain sommet confirmé. Elle est inconnue tant qu'aucune n'est complète.

**Impulsion de référence.** Les rapports d'amplitude, de corps et de volume comparent toutes les fenêtres à une seule jambe, celle de l'échelle 10, sur les séances après le creux et jusqu'au sommet. Une jambe par fenêtre aurait mélangé deux changements.

### Marché à D-1

- `vix_close`, `proxies_up`, `spy_extension` et les trois conditions daily `sa_vix`, `sa_participation`, `sa_extension` : valeurs de la passe A.
- `note_d1`, `sa_note` : la vraie note de séance se calcule pendant la séance D, donc après D-1. La valeur connue à D-1 est la **note de la séance D-1 à sa clôture** : gap du SPY, part en hausse de la watchlist des scans et de son Top10 par RVOL, Holdings neutre (0,5).
- `sa_unfavourable`, `sa_d1` : nombre de conditions défavorables et SA qui en découlent.
- `breadth50` : part des titres de l'univers au-dessus de leur SMA50.

### Séance D

- `hr03` (veille d'un événement macro) et `gap_pct` (connu à l'ouverture).
- Trois pivots : `pivot3` et `pivot5` (plus haut des 3 et 5 dernières séances), `pivot_base` (plus haut de la base CON-001). Ce sont les niveaux du YAML : en ajouter un ajoute ses colonnes.
- Pour chaque pivot, deux signaux au plus :
  - **`sig`** : le premier signal du jour, **quels que soient ENT-002 et ENT-003**, dont les résultats sont des colonnes ;
  - **`ent`** : le premier signal exécuté qui passe les deux filtres, c'est-à-dire l'entrée de la stratégie.
- Pour chacun : minute, seuil, stop, distance en ATR, RVOL, filtres, exécution (EXE-003), note et SA à l'exécution, HR-04, rapport coûts / risque.

### Trade simulé

- Dès qu'un signal est exécuté, son trade est simulé avec les règles de gestion du YAML (D71 à D81) et le code des passes B et C (`engine.paths`, `engine.portfolio`).
- **Aucune contrainte de portefeuille** : budget fixe de 1 % de 28 000 USD (SA = 1), sans limite d'espèces, d'exposition ni de participation, sans refus pour coûts, au moins une action. HR-03 et HR-04 sont des colonnes, pas des refus. HR-05 fait partie de la gestion.
- `r_net` = résultat net (commissions IBKR Fixed et slippage) / (risque à l'exécution + coûts prévus), comme en passe C (D75). `mfe_r`, `mae_r`, `exit_type`, `exit_session` et `days` viennent du chemin.
- **Exécution au stop ou dessous** (l'Open de la minute suivante saute sous le stop) : le trade sort aussitôt, en un seul ordre (EXE-001). Le risque à l'exécution est nul : `r_net` ne divise alors que par les coûts prévus (D75 appliquée à la lettre), `mfe_r` et `mae_r` sont inconnus. Ces lignes se repèrent par `mfe_r` inconnu et `exit_type` connu. Elles sont **exclues de l'analyse et comptées à part** (décision du propriétaire) : elles restent dans le fichier, et le rapport les compte.
- Un trade encore ouvert à la fin de la période est clos à la dernière clôture (`period_end`) : aucune donnée de 2023 n'est lue.

### Sorties

Dans `DATA_ROOT/dataset/` (régénérable) : `candidates_v1.parquet`, `candidates_v1_colonnes.md` et `.json` (dictionnaire), `candidates_v1_rapport.md` (comptes seulement), `candidates_v1_manifest.json` (hash de la stratégie, commit, versions des données), `_candidates_v1_strategie/` (copie du YAML, pour recalculer une journée à l'identique, ADR 0104). Le dictionnaire dit pour chaque colonne quand elle est connue : `D-1`, `open`, `entry` ou `after`. Une colonne `after` est un résultat, jamais une entrée d'un modèle.

### Causalité

Les tests remplacent par du bruit, ou retirent, toutes les données postérieures à une date : aucune colonne connue à D-1 ne change jusqu'à cette date. Ils vérifient aussi qu'un split postérieur ne change rien et que deux calculs donnent le même fichier à l'octet près.

## Choix confirmés

Réponses du propriétaire, 2026-12-15.

1. **Base du troisième pivot** : D83 dit « base CON-001 ». Le fichier prend celle de la V2 (5 à 25 séances, amplitude ≤ min(4 × ADR20, 35 %)), comme le reste de l'entonnoir. Celle de V0 (5 à 20 séances, 15 %) donnerait moins de lignes avec un pivot connu.
2. **Trade simulé même si un filtre est faux** (`sig`) : cela permet de mesurer l'apport d'ENT-002 et ENT-003. Les entrées de la stratégie se lisent dans `ent`.
3. **Impulsion de référence** : échelle 10.
4. **Trades exécutés au stop ou dessous** : exclus de l'analyse, comptés à part.
5. **Deux SA** : celui connu à D-1 (`sa_d1`) et celui de l'exécution (`<pivot>_<signal>_sa`) sont gardés.

## Conséquences

- L'ouverture, la vente et la clôture d'un trade sortent de la classe `Portfolio` en fonctions (`new_trade`, `apply_event`, `settle`), appelées par la passe C et par le laboratoire. Un test vérifie que les deux donnent le même R.
- Deux trades d'un même titre peuvent se chevaucher dans le tableau : les lignes ne sont pas indépendantes. La phase 2 doit en tenir compte.
- Le calcul ne compte pas comme un essai : il porte sur l'entraînement et ne juge aucune version.

## Alternatives écartées

- Rejouer `noam backtest` par pivot : le portefeuille refuse des trades, et le tableau aurait des trous qui dépendent des autres titres.
- Mesures dans le langage des stratégies : les jambes et les régressions n'y existent pas encore. Celles que la phase 2 retiendra y seront ajoutées, avec un test d'égalité.
