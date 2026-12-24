# 0032 — Jeu de données du laboratoire breakout

- Statut : Acceptée (choix confirmés par le propriétaire le 2026-12-15, voir « Choix confirmés »)
- Date : 2026-12-15 ; complétée le 2026-12-16 (version 2, voir « Version 2 »)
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

Dans `DATA_ROOT/dataset/` (régénérable) : `candidates_v1.parquet`, `candidates_v1_colonnes.md` et `.json` (dictionnaire), `candidates_v1_rapport.md` (comptes seulement), `candidates_v1_manifest.json` (hash de la stratégie, commit, versions des données), `_candidates_v1_strategie/` (copie du YAML, pour recalculer une journée à l'identique, ADR 0104). Le dictionnaire dit pour chaque colonne quand elle est connue : `D-1`, `open`, `09:35`, `entry` ou `after`. Une colonne `after` est un résultat, ou une date constatée après coup : jamais une entrée d'un modèle.

### Causalité

Les tests remplacent par du bruit, ou retirent, toutes les données postérieures à une date : aucune colonne connue à D-1 ne change jusqu'à cette date. Ils vérifient aussi qu'un split postérieur ne change rien et que deux calculs donnent le même fichier à l'octet près.

## Version 2 (`candidates_v2`)

Demande du propriétaire, 2026-12-16, avant la phase 3 (D84). Mêmes lignes que `candidates_v1`, mêmes valeurs dans les colonnes communes, des colonnes en plus et quatre pivots en plus, avec les mêmes résultats que les trois premiers.

| Colonnes | Connu à | Définition |
|---|---|---|
| `or_range_atr` | 09:35 | (High - Low) de 09:30-09:35 / ATR14 de D-1, sur les barres corrigées qui donnent le seuil |
| `or_vol_to_avg20` | 09:35 | Volume de 09:30-09:35 / moyenne du même créneau sur les 20 séances précédentes du titre, ajusté des splits |
| `earn_last_sessions`, `earn_last_type` | D-1 | Séances depuis la première séance qui réagit à la dernière annonce connue (0 = D-1) ; type de la date |
| `earn_next_sessions`, `earn_next_type` | après | Séances de D-1 à la première séance qui réagit à la prochaine annonce (1 = D) ; type de la date |
| `close_d1`, `dvol20`, `mkt_cap` | D-1 | Clôture cotée à D-1 (sans ajustement postérieur), DVOL20, capitalisation D69 |
| `close_pos5` | D-1 | Moyenne de (C - L) / (H - L) sur 5 séances ; inconnue si H = L un de ces jours |
| `updown20_vol` | D-1 | Volume moyen des séances en hausse / celui des séances en baisse, 20 séances |
| `high252_dist_adr` | D-1 | Distance de la clôture au plus haut de 252 séances, en ADR ; inconnue avec moins de 252 séances |
| `sma20_slope_adr`, `sma50_slope_adr` | D-1 | Variation de la moyenne sur 5 séances, divisée par 5, en ADR par séance |
| `rsi14` | D-1 | RSI de Wilder (TEC-004) |
| `pivot_body3`, `pivot_body5` | D-1 | Plus haut des corps, max(Open, Close), des 3 et 5 dernières séances (D84) |
| `pivot_line5`, `pivot_line10` | D-1 | Droite de résistance sur les corps, prolongée jusqu'à D (ADR 0033) |
| `line{n}_slope_adr`, `line{n}_touches` | D-1 | Pente de cette droite et nombre de corps qui la touchent |
| `<pivot>_mkt_*` | entrée, après | Premier signal exécuté au marché |

**Dates de résultats.** Les dates sont celles des dépôts EDGAR, de types `8k_202`, `6k_exhibit` et `10q_proxy` (approchée). Une annonce après la clôture de D-1 est donc la prochaine, à 1 séance. Les 6-K gardent leur date de dépôt, sans l'avance d'une séance des garde-fous (D59).
- Une date approchée n'est gardée par `noam data events` que si aucun 8-K 2.02 ne la suit dans les 5 jours. Elle ne compte comme dernière annonce qu'après ce délai : sinon D-1 saurait qu'aucun 8-K ne viendra.
- **La prochaine date n'est pas connue à D-1** : c'est la date constatée, comme pour HR-04 (D31). Ses deux colonnes sont marquées `after` et ne servent jamais de mesure d'entrée (D85), tant qu'on n'a pas de calendrier des annonces daté au moment où il était connu. Pour les lignes de la fin de 2022, la date peut tomber en 2023 ; aucun prix de 2023 n'est lu.

**Séances en hausse et en baisse.** Définition de TEC-007, déjà dans le moteur : C > O et C < O, rapport des volumes moyens. Une séance C = O ne compte pas.

**Volume du créneau.** Une séance cotée sans transaction de 09:30 à 09:35 compte pour zéro. Une séance sans aucune barre minute du titre, ou moins de 20 séances de cotation, rend le rapport inconnu.

**Signal au marché (`mkt`).** Le signal est celui de `sig` : le premier du jour, filtres ignorés. L'achat se fait à l'Open de la minute suivante, quel que soit son prix ; sans barre dans cette minute, il n'a pas lieu. Stop, gestion, coûts et slippage sont ceux de `sig`. La quantité est celle prévue pour l'ordre à cours limité, car le prix d'exécution n'est pas connu à l'envoi ; R est rapporté au risque à l'exécution. Quand la limite est respectée, les deux trades sont donc identiques : ils ne diffèrent que sur les signaux laissés par la limite. Les colonnes du signal (minute, seuil, stop, filtres) se lisent dans `sig`.

**Contrôles ajoutés.** Changer toutes les barres minute à partir de 09:35 ne change aucune colonne connue à 09:35 ou avant. Retirer les annonces déposées après une date ne change aucune colonne connue à D-1 jusqu'à cette date. `noam lab dataset` refuse d'écrire sur un fichier d'une autre version.

L'application lit toujours `candidates_v1`.

## Version 3 (`candidates_v3`, à construire sur le VPS)

Code prêt, jeu non construit (D86) : il le sera sur le VPS, après DEP-07 et les corrections de données de D85. `noam lab dataset` écrit désormais la version 3 sous le nom `candidates_v3` par défaut ; il refuse d'écraser un fichier d'une autre version. Mêmes lignes que la v2, des colonnes en plus.

| Colonnes | Connu à | Définition |
|---|---|---|
| `pivot_line_v1`, `line_v1_slope_adr`, `line_v1_touches` | D-1 | Droite v1, dernier segment de l'enveloppe des corps de 20 séances (ADR 0033 amendée). C'est un pivot de plus, avec ses signaux et ses trades |
| `<pivot>_ceil60_dist_adr` | D-1 | Plafond : plus haut corps des 60 séances jusqu'à D-1, à l'échelle de D ; distance au pivot en ADR20, négative si tous les corps sont sous le pivot |
| `<pivot>_ceil60_age` | D-1 | Séances de ce plus haut corps à D-1 (0 = D-1) ; le plus récent en cas d'égalité |
| `<pivot>_ceil60_above` | D-1 | Séances, parmi les 60, dont le corps dépasse le pivot |
| `wick3_adr`, `wick5_adr` | D-1 | Mèche haute moyenne, 100 × (H / max(O, C) − 1), des 3 et 5 dernières séances, en ADR |
| `wick3_to_imp`, `wick5_to_imp` | D-1 | La même, rapportée à celle de l'impulsion d'échelle 10 |
| `r2_20`, `r2_50` | D-1 | R² de la régression des clôtures sur 20 et 50 séances ; inconnu si elles sont toutes égales |
| `er20` | D-1 | Ratio d'efficacité : \|C − C il y a 20 séances\| / somme des \|variations\| des 20 séances |
| `stair30` | D-1 | Escalier : cassures de petites consolidations sur les 30 dernières séances, D-1 comprise |
| `vol5_min_to_avg50` | D-1 | Assèchement : plus petit volume des 5 dernières séances / AVGV50 |

**Escalier.** Une cassure est une séance dont la clôture dépasse le plus haut corps des 5 séances précédentes, après 3 séances dont l'amplitude, 100 × (H / L − 1), est chacune sous l'ADR20 connu la veille de cette séance. Lecture de « contraction » confirmée par le propriétaire le 20/12 : des amplitudes strictement décroissantes seraient trop rares, et la contraction est déjà mesurée par `body*_to_imp` et `range*_to_imp`.

**Mesures propres à un pivot.** Les trois colonnes du plafond sont dans le groupe du pivot. La phase 2 (`noam lab explore`, ADR 0035) les teste avec ce pivot seulement, en plus des mesures communes.

## Version 4 (`candidates_v3`, construit sur le VPS le 23/12/2026)

Le nom reste `candidates_v3` (prochaine étape 3 de CLAUDE.md) ; le format est la version 4 (`DATASET_VERSION`). Il remplace la v2 dans l'application une seule fois, après validation du propriétaire (D85).

- **Données corrigées (D85)** : liens titre → société, nombres d'actions, résultats (`instrument_ciks_v2`, `shares_outstanding_v2`, `earnings_v2`, `docs/data_issues.md` § 13).
- **Entonnoir élargi (D87)** : `breakout_lab` 0.3.0, ADR20 > 3, note de momentum > 75 ; divergence baissière et extension ne bloquent plus. Chaque critère de Noam est une colonne booléenne connue à D-1 (`noam_tec002` … `noam_tec005`, groupe « critères de Noam (D87) »), avec `avgc20`, `avgc50`, `avgc200`, et `noam_strict` = tous vrais (logique de Kleene : inconnu si l'un l'est et qu'aucun n'est faux). L'entonnoir strict est le sous-ensemble `noam_strict`.
- **Mesures de D86 et droite v1** : celles de la version 3, ci-dessus.
- **Marché à l'ouverture (D91)**, groupe « marché à l'ouverture » :

| Colonnes | Connu à | Définition |
|---|---|---|
| `spy_gap`, `qqq_gap`, `iwm_gap` | open | Gap d'ouverture en % : ouverture de D / clôture de D-1 − 1 |
| `note_0930`, `sa_0930` | open | Note et SA de Noam (SPEC § 14) avec ce qui est connu à 09:30 : clôture et VIX de la veille (dans le SA journalier), gap de SPY ; les parts de la watchlist et du Top 10 en hausse, pas encore connues, valent 0,5 (`NEUTRAL_SHARE`, valeur neutre comme D81 ; proposition A validée par le propriétaire le 23/12) |
| `spy_dir5`, `qqq_dir5` | 09:35 | Direction des 5 premières minutes, en % : clôture de la barre de 09:34 / ouverture de celle de 09:30 − 1 |
| `wl_up_0935`, `top_up_0935` | 09:35 | Part de la watchlist de la note et de son Top 10 en hausse (dernier prix des barres de 09:30 à 09:34 strictement au-dessus de la clôture de D-1 ; un titre sans barre n'est pas en hausse) |
| `note_0935`, `sa_0935` | 09:35 | Note et SA de Noam avec les 5 premières minutes |

La watchlist de la note est celle des scans de watchlist, comme dans le moteur (`pass_b.note_watchlist`) : elle ne dépend pas des étages de l'entonnoir, donc l'élargissement de D87 laisse le SA de Noam tel qu'en v2. (Une première construction la restreignait à l'entonnoir strict : la note de clôture s'écartait de la v2 de 0,15 point en moyenne ; corrigé le 23/12.) Holdings reste neutre (un jeu de données ne tient aucune position). Contrôle de causalité : changer les barres minute à partir de 09:35 ne change aucune colonne connue à 09:35 ou avant, dont `sa_0930` et `sa_0935`.

**Contrôle de cohérence** : `scripts/lab/compare_datasets.py` compare `noam_strict` de la v4 avec la v2, en comptes seulement (aucun résultat de trade).

Résultat du 24/12/2026 (construction de 50 min, pic de 5,9 Go ; `~/logs/candidates_v3_compare.txt`) :

- **127 424 lignes**, 620 colonnes ; 199 lignes écartées (titres à deux lignes par séance, `data_issues.md` § 14).
- **Entonnoir strict** (`noam_strict`) : 39 541 lignes, toutes dans la v2 ; les 43 lignes de la v2 absentes sont celles des fenêtres écartées. `noam_strict` n'est jamais inconnu.
- **Colonnes connues avant l'entrée communes aux deux (108)** : égales, sauf les corrections de D85 (`mkt_cap` : 480 lignes, 22 titres ; `earn_last_sessions` : 352 lignes ; `earn_last_type` : 227) et `note_d1` sur 5 152 lignes : 87 séances dont la veille tombe dans une fenêtre écartée (le titre sort aussi de la watchlist de la note), écart moyen 0,004 point. `sa_d1` est identique.
- **Lignes ajoutées par l'élargissement** : 87 883 ; critère de Noam faux parmi elles : `noam_mom002` (momentum > 85) 24 296, `noam_mom003` (ADR20 > 4) 48 680, `noam_mom004` (extension < 5) 38 451, `noam_tec005` (pas de divergence baissière) 13 769 ; les autres jamais faux.
- **Lignes par SA** (toutes / strict) : `sa_d1` 0,25 : 50 248 / 17 299 ; 0,5 : 55 515 / 15 997 ; 1 : 21 038 / 6 053 ; 1,5 : 623 / 192. `sa_0930` 0,25 : 38 983 / 14 018 ; 0,5 : 57 108 / 16 499 ; 1 : 31 333 / 9 024 (jamais 1,5). `sa_0935` 0,25 : 55 844 / 18 636 ; 0,5 : 50 589 / 14 826 ; 1 : 19 629 / 5 657 ; 1,5 : 1 362 / 422.

**Reconstruit le 24/12** après la correction de la base journalière (une ligne par titre et par séance, `data_issues.md` § 14 ; magasin de features `1364fa60f1b1f2e2`, 1 h 15, pic de 6,1 Go). Contre la construction du matin, en comptes :

- **127 639 lignes** (+215), dont 39 603 dans l'entonnoir strict (+62) ; aucune ligne écartée pour doublon, aucune clé en double.
- **229 lignes nouvelles.** 217 tombent dans les fenêtres écartées jusque-là (199 lignes y passaient l'entonnoir, 217 maintenant, dont 62 dans l'entonnoir strict) : CHX 66, HWM 55, CVI 34, VALE 22, LTHM 19, LB et BBWI 13, ATUS 4, AAN et PRG 4. HWM revient aussi parce qu'un faux saut de type split ne l'écarte plus de l'univers. Les 12 autres sont 12 titres, un jour chacun, dont la note de momentum passe au-dessus de 75.
- **14 lignes disparues**, un jour chacune sur 14 grands titres de 2020–2021, toutes hors de l'entonnoir strict : la note de momentum passe sous 75.
- **Colonnes connues avant l'entrée**, sur les 127 410 lignes communes. Seules bougent les mesures calculées sur l'univers entier, dont la composition a changé :
  - rang de momentum : écart moyen 0,008, au plus 0,06 ;
  - `breadth50` : au plus 0,0007 ;
  - notes de séance `note_d1` et `note_0935` : écart moyen 0,003, au plus 0,11.

  `sa_d1`, `sa_0930` et `sa_0935` ne changent sur aucune ligne ; 10 lignes entrent ou sortent de l'entonnoir strict (5 et 5).
- **Les 60 rejeux et les 300 graphiques de l'ADR 0108** servent les mêmes bougies, au chiffre près (5 998 et 18 000), avec les mêmes identifiants.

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
