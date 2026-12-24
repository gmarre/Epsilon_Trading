# Défauts de données connus

Registre des défauts de données relevés, avec leur impact estimé et leur traitement. Un défaut n'arrête pas le travail, sauf s'il fausse des trades : il est alors signalé au propriétaire. Règles de traitement : ADR 0014 (qualité minute et daily), ADR 0009 (splits).

| # | Défaut | Traitement | Impact estimé |
|---|---|---|---|
| 1 | High et Low aberrants isolés dans la base minute | Filtre bad tick (D63), table de corrections | Voir § 1 |
| 2 | High et Low de `day_aggs` hors de la séance normale | Plage daily à 1 % de `high_rth`/`low_rth` (D63) | Voir § 2 |
| 3 | Incident NYSE du 2024-06-03 (bandes LULD) | Barres ignorées de 09:30 à 10:00 | Une séance ; fenêtre validée le 13/12 |
| 4 | HAPP / PAVS : High à 2 669 $ dans `daily_adj` | Aucun : vrai mouvement | Nul sur l'entonnoir |
| 5 | Splits rejetés et sauts de type split sans split | Rapport `build-reference` ; hausses exclues 252 séances | Faible |
| 6 | Corrections minute sans `instrument_id` | Gardées par ticker | Nul sur l'entonnoir |
| 7 | VIX absent du magasin de features | À brancher en P1-08 | Bloque les régimes à base de VIX |
| 8 | Barres entièrement fausses (corps compris) | Pas de règle (D63) | Inconnu, non mesuré |
| 9 | Nombre d'actions des sociétés à plusieurs catégories d'actions | Aucun (D70) : limite notée | Faible sur le seuil de 10 Md$ ; voir § 9 |
| 10 | Nombres d'actions EDGAR aberrants (× 1 000) | Contrôle d'échelle à deux sources (D85), `config/share_counts.yaml` | Corrigé ; voir § 10 et § 13 |
| 11 | Dépôts d'une ancienne société encore lus après son remplacement | Liens bornés dans le temps (D85) | Corrigé ; voir § 11 et § 13 |
| 12 | Titre rattaché au CIK d'une autre société | Table `config/cik_links.yaml` (D85), 198 liens | Corrigé ; voir § 12 et § 13 |

## 1. Bad ticks minute (D63)

Construction du 13/12/2026 (`noam data build-quality`, `q1-803a510a8e7c`, 2017–2026) : 51 993 corrections (25 871 High, 26 122 Low), réparties sur 44 493 couples (séance, titre) et 2 498 séances.

| Année | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026* |
|---|---|---|---|---|---|---|---|---|---|---|
| Bad ticks | 2 160 | 2 057 | 2 059 | 4 680 | 3 272 | 6 304 | 7 120 | 7 570 | 8 350 | 8 421 |

\* 238 séances (jusqu'au 2026-12-11).

Écart corrigé (valeur brute / valeur corrigée − 1) : médiane 7,7 %, p90 16 %, p99 49 %. Le nombre de corrections par an a quadruplé entre 2017 et 2025 ; la cause n'est pas mesurée.

Impact : les trades qui dépendent d'une barre corrigée seront marqués par le moteur (P1-10). Leur nombre sera donné par chaque rapport de run.

## 2. Plage daily de `day_aggs` (D63)

`day_aggs` agrège parfois des impressions hors de la séance normale ou erronées. Exemple : NVDA le 2024-06-10, High de 195,95 $ (prix d'avant le split) pour une séance normale à 123,10 $. Ce titre est absent de la base minute ce jour-là ; la correction porte sur le daily seul.

Reconstruction du 13/12/2026 (`daily_raw` v2) :
- 149 658 lignes corrigées sur 24 870 349 (0,6 %) : 70 642 High et 79 428 Low ;
- 688 801 lignes n'ont pas de barre minute (`high_rth` nul) et ne sont pas contrôlées ;
- NVDA le 2024-06-10 : High ramené de 195,95 $ à 123,10 $.

| Année | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|---|
| Lignes corrigées | 7 242 | 8 295 | 10 757 | 16 429 | 10 796 | 24 997 | 17 111 | 15 202 | 16 576 | 22 253 |

`day_aggs` inclut les échanges hors séance normale. Une partie de ces corrections retire donc de vrais mouvements d'avant-ouverture ou d'après-clôture, et pas seulement des erreurs : c'est l'effet voulu de D63, car l'entonnoir travaille sur la séance normale. Les drapeaux `high_fixed` et `low_fixed` permettent de les retrouver.

## 3. Incident NYSE du 2024-06-03

Les bandes LULD publiées par la CTA étaient erronées en début de séance. Exemples : BRK.A affiché en baisse de 99,97 %, SMR à 0,13 $, GOLD à 0,25 $.

La fenêtre ignorée (09:30–10:00, heure de New York, titres cotés au NYSE) est un choix prudent fondé sur les barres observées, soit 45 869 barres. Une impression aberrante plus tardive reste prise par le filtre bad tick ; par exemple, le High de SMR à 11:32 passe de 9,11 $ à 8,47 $. Fenêtre validée par le propriétaire le 13/12/2026.

## 4. HAPP / PAVS (instrument `cik:0001751876:HAPP:2019-10-31`)

**Symptôme :** dans `daily_adj`, une séance avec un High à 2 669 $ pour une clôture à 102 $.

**Cause :** il ne s'agit pas d'un défaut de données.
- La séance est le 2026-06-09, quand le titre cotait sous le symbole PAVS. Le premier relevé l'avait cherché sous HAPP, d'où l'absence apparente de mèche dans `daily_raw`.
- `daily_adj` est à l'échelle de la dernière séance de la base. Le regroupement 1:100 du 2026-06-29 multiplie donc les prix antérieurs par 100 : 26,69 $ brut devient 2 669 $.
- Au total, l'instrument cumule quatre regroupements validés : HAPP 1:20 le 2022-10-11, puis PAVS 1:100, 1:12 et 1:100 en 2025–2026. Son facteur d'ajustement atteint 2,4 millions en 2019.
- Le mouvement est réel : le minute montre des corps à 20–23 $ entre 15:43 et 15:51 UTC, avec 1 à 1,8 million d'actions par minute, pour une clôture brute à 1,02 $.

**Impact :** nul sur l'entonnoir. Le titre est dans l'univers MAR-001, qui ne filtre pas le prix, mais la règle de négociabilité MAR-002 l'écarte : elle est évaluée sur la ligne du 2026-06-08 (D−1), à l'échelle de ce jour (D50, ADR 0009), avec C = 0,94 $ et DVOL20 = 1,2 M$. `noam features explain --ticker PAVS --date 2026-06-09` le montre. De même, le 2019-11-01, avec F = 2,4 millions, la clôture lue est 4,70 $, le cours brut du jour.

**Contrôle permanent ajouté** dans `build-reference` : pour chaque instrument, le rapport `close / close_raw` ne change qu'aux séances des splits appliqués et vaut F(s). Résultat sur la base du 13/12 : 24 920 instruments contrôlés, 0 en défaut.

## 5. Splits rejetés et sauts sans split

Le rapport de `build-reference` du 13/12 donne :
- 50 splits Massive rejetés par les prix, sur 44 instruments ; ils laissent une discontinuité dans la série ajustée ;
- 228 hausses de type split sans split validé. Ces instruments sortent de l'univers pour 252 séances ; 14 hausses concernaient un titre de l'univers ;
- 391 baisses de ce type, dont 74 dans l'univers, seulement signalées : vraies chutes ou scissions.

## 6. Corrections sans `instrument_id`

313 corrections minute portent sur des tickers absents des cotations de la séance (hors des places retenues, ou avant leur attribution). Elles s'appliquent par ticker et n'affectent pas l'entonnoir.

## 7. VIX hors du magasin de features

Le compilateur accepte `VIX.C`, utilisé par les conditions de régime du modèle et de la fiche short QQQ. Le magasin ne charge encore que SPY, QQQ et IWM : le branchement est prévu en P1-08.

## 8. Barres entièrement fausses

Le filtre (b) ne corrige que les mèches. Une barre dont le corps est faux n'est pas traitée (pas de règle sur le corps, D63). Son ampleur n'est pas mesurée.

## 9. Catégories d'actions multiples (capitalisation D69, D70)

Le fait `dei:EntityCommonStockSharesOutstanding` des companyfacts est publié sans dimension de catégorie d'actions. Pour une société qui en a plusieurs (GOOGL et GOOG, BRK.A et BRK.B, META avant la conversion de ses actions B, etc.), la valeur retenue peut être le total ou une seule catégorie, selon la façon dont la société remplit sa page de garde. La capitalisation `MKT_CAP` (clôture × nombre d'actions) est alors juste, sous-estimée ou surestimée.

Traitement : aucun (D70). Impact : faible, le nombre ne sert qu'au seuil de 10 Md$ d'ENT-002 et ces sociétés sont presque toutes bien au-dessus ou bien au-dessous. Une erreur ne fait que basculer un titre entre « dispensé du RVOL » et « RVOL exigé ».

## 10. Nombres d'actions aberrants dans EDGAR (D69)

Quelques sociétés ont publié sur leur page de garde un nombre d'actions 1 000 fois trop grand (erreur d'échelle du dépôt). `MKT_CAP` est alors 1 000 fois trop grande, jusqu'au dépôt suivant. Relevé dans `candidates_v2` (2018 à 2022) : BNTX (62 lignes), WTW (9), VSLR (7), WWD (3), CCL (1).

AZPN (12 lignes, 2022) est le cas inverse : le premier dépôt de la nouvelle société déclare 1 000 actions, celles de la coquille d'avant la fusion.

Impact avant correction sur ENT-002 (seuil de 10 Md$) : WTW, VSLR et WWD, soit 19 lignes, étaient dispensées à tort du RVOL.

Traitement (D85, 21/12/2026) : contrôle d'échelle à deux sources dans `noam data build-shares`, et table manuelle `config/share_counts.yaml` pour les premiers dépôts d'une société. Voir § 13.

## 11. Dépôts d'une ancienne société encore lus

`attach_shares` relie un dépôt à tout instrument qui a porté son CIK, sans regarder jusqu'à quand. Quand un titre change de société (création d'une holding, fusion inversée), les dépôts de l'ancienne restent lus si elle continue d'en faire ou tant qu'ils ne sont pas trop vieux. Cas le plus net : APA depuis 2021, dont la filiale Apache déclare 1 000 actions.

Relevé dans `candidates_v2` : 163 lignes, 6 titres (APA 90, NNDM 22, ANGI 17, OCGN 16, MBOT 11, LLIT 7). Une partie est normale : la nouvelle société n'a pas encore déposé. Les dates de résultats utilisent les mêmes liens et n'ont pas été contrôlées sur ce point.

Traitement (D85, 21/12/2026) : chaque lien titre → CIK reçoit une fenêtre de validité, et un dépôt n'est lu que s'il est déposé pendant cette fenêtre (nombre d'actions et dates de résultats). Voir § 13.

ANGI et LLIT ne changent pas : leurs lignes de `candidates_v2` avaient déjà une capitalisation inconnue, le dernier dépôt lu ayant dépassé l'âge maximal de FON-001 (D70).

## 12. Titre rattaché au CIK d'une autre société

Les instantanés de référence donnent parfois le CIK d'une société sans rapport. Le nombre d'actions et les dates de résultats sont alors ceux de cette autre société. Trouvé en comparant le nom du titre à celui de la société dans companyfacts, sur les titres de `candidates_v2` :

| Titre | Société du CIK | Lignes |
|---|---|---|
| ARRY (Array BioPharma) | Gadsden Properties | 74 |
| NNDM (Nano Dimension, jusqu'en 2019) | American Superconductor | 22 |
| MDSO (Medidata) | ICF International | 11 |
| WRD (WildHorse Resource) | Weingarten Realty | 7 |
| ARQL (ArQule) | Pfizer | 1 |

La comparaison des noms ne voit pas tout : deux noms proches passent, et 22 liens n'ont pas de fichier companyfacts. Les autres titres de l'univers n'ont pas été contrôlés.

Traitement (D85, 21/12/2026) : audit de tous les liens de l'univers 2017-2026 (`scripts/data/audit_cik_links.py`) et table de corrections `config/cik_links.yaml`, relue à la main. Voir § 13.

## 13. Traitement de D85 (21/12/2026)

Les tables d'origine restent en place, intactes, pour rejouer les runs passés à leur commit. Les corrections produisent de nouvelles versions, lues par le code depuis D85 :

| Table | Commande | Remplace |
|---|---|---|
| `base/reference/instrument_ciks_v2.parquet` | `noam data build-links` | `instrument_ciks.parquet` (liens bruts des instantanés) |
| `base/fundamentals/shares_outstanding_v2.parquet` | `noam data build-shares` | `shares_outstanding.parquet` |
| `events/earnings_v2.parquet` | `noam data build-earnings` | `earnings.parquet` |

Les trois commandes prennent le verrou des commandes lourdes. Le magasin de features change de clé avec la nouvelle table des nombres d'actions ; `candidates_v2` n'est pas modifié (D85 : `candidates_v3` sur les données corrigées).

**Liens titre → société.** `scripts/data/audit_cik_links.py` compare, pour chaque lien d'un titre de l'univers, les noms du titre aux noms actuel et anciens de la société dans SEC submissions. Un lien sans mot distinctif commun ni ticker commun est suspect ; il est remplacé seulement si une seule société porte exactement le nom du titre et a déposé des rapports périodiques pendant le lien. 8 568 liens contrôlés, 207 suspects, dont 198 corrigés dans `config/cik_links.yaml` : 151 remplacés, 42 retirés (aucune société sûre ; nombre d'actions et dates de résultats inconnus), 5 anciennes sociétés (APA, ANGI, QDEL, MTAL, OCGN). Les 9 autres suspects sont de vraies sociétés aux noms traduits ou abrégés (COPEL, O2Micro, GOL, Unit, etc.).

**Fenêtres de validité.** Les liens d'un titre sont rangés par premier instantané. Un lien vaut jusqu'au premier instantané du lien suivant, et à partir du dernier instantané du lien précédent (le changement a eu lieu entre deux instantanés mensuels). Un dépôt, ou une date de résultats, n'est attribué au titre que s'il tombe dans la fenêtre.

**Contrôle d'échelle (causal).** Un nombre de page de garde est comparé à deux sources connues à sa date de dépôt : les comptes du même dépôt (moyenne pondérée du nombre d'actions et nombre au bilan, us-gaap ou ifrs-full) et le dernier nombre accepté de la même société, déposé moins de 550 jours avant. Il n'est corrigé que si le nombre précédent et au moins un des nombres des comptes concordent sur un rapport de 1 000^k (à un facteur 2 près) : division par 1 000^k si k > 0, nombre ignoré si k < 0 (le dépôt précédent reste en vigueur). Une seule source ne suffit pas : les comptes des sociétés étrangères sont souvent publiés en milliers ou en millions (DB, SUZ, RY, GFS, PAGS seraient faussement corrigés). Un nombre inférieur à 10 000 actions est ignoré (coquille, AZPN). Un premier dépôt n'a pas de dépôt précédent : les deux 20-F de BNTX (2019, 2020) sont corrigés par `config/share_counts.yaml`. Résultat : 173 dépôts divisés, 26 ignorés pour l'échelle, 466 ignorés car inférieurs à 10 000, 2 corrigés à la main ; `raw_shares` garde la valeur publiée et `fix` la raison.

**Effet sur l'univers 2018-2022** (6 087 348 lignes, `scripts/data/d85_impact.py`) : `MKT_CAP` de D−1 modifiée sur 54 098 lignes (176 titres) ; connue sur 4 996 415 lignes avant, 5 005 711 après ; dispense du RVOL d'ENT-002 sur 789 743 lignes avant, 785 666 après (5 740 retirées, 1 663 ajoutées). Cinq titres passent en capitalisation inconnue sur toute la période (FCNCA, IMKTA, BELFB, BATRK, NBN) : ils portaient le nombre d'actions d'une autre société, et la bonne société, à plusieurs catégories d'actions, ne publie pas de total sans dimension (§ 9).

**Effet sur `candidates_v2`** (39 584 lignes) : `MKT_CAP` modifiée sur 480 lignes (22 titres) ; connue sur 32 923 lignes avant, 33 066 après, aucune ne devient inconnue ; dispense du RVOL sur 5 100 lignes avant, 5 145 après : retirée sur 40 (WTW 15, VSLR 12, ARRY 9, WWD 3, ARQL 1), ajoutée sur 85 (APA 73, AZPN 12).

**Dates de résultats 2018-2022** : 100 587 avant, 100 404 après ; 746 retirées (66 titres, dates d'une autre société), 563 ajoutées (61 titres), 71 attribuées à une autre société pour la même séance.


## 14. Deux lignes pour un titre la même séance (constaté le 23/12/2026)

**Constat.** Le magasin de features (donc la base journalière dont il vient) a 947 couples (titre, séance) en double, sur 30 titres, dont 632 entre 2018 et 2022 : deux symboles du même `instrument_id` ont coté le même jour. Trois cas : cotation « when-issued » à côté du titre (`ATUSw`, `IFFw`, `BBWIw`|`LB`, symboles suffixés `V`), chevauchement d'un changement de symbole (`AAN`|`PRG`, `ARNC`|`HWM`, `ADEA`|`XPER`), fusion de fonds (`ZF`|`ZTR`, 724 séances). L'univers MAR-001 écarte les when-issued (D48), mais le magasin garde leurs barres sous l'identifiant du titre. Les deux lignes faussent les indicateurs glissants du titre (deux barres pour une séance), jusqu'à ce que la plus longue fenêtre soit sortie de la zone.

**Effet.** Déjà présent dans le magasin de `candidates_v2` (43 lignes de la v2 dans ces fenêtres, aucune sur un jour en double). L'entonnoir élargi retient des jours en double : chaque jointure les doublait, jusqu'à 1 024 copies d'une ligne, et la construction de `candidates_v3` manquait de mémoire (arrêtée trois fois le 23/12).

**Traitement provisoire (23/12, validé par le propriétaire le 24/12).** `noam lab dataset` écarte un titre touché, candidats et watchlist de la note, de sa première séance en double jusqu'à `warmup_sessions` (252) séances après la dernière (`duplicated_windows`), et compte ces lignes dans le manifeste (`excluded_duplicated_rows`) : 199 lignes de la v3 (127 424 gardées), 8 titres. Toute table jointe aux candidats doit avoir une ligne par clé : sinon la construction s'arrête avec le nom de la table (`check_unique`).

**Correction préparée (24/12 ; ordre revu à l’application, voir plus bas).** `noam data reference` garde une ligne par (titre, séance) dans `daily_adj`, une fois toutes les années écrites (`data/reference/one_row.py`, version 5 du référentiel). La ligne gardée est, dans l'ordre : celle du symbole de l'univers point-in-time ; sinon celle qui n'est pas when-issued (suffixe `w`, D48) ; sinon celle du symbole que le titre garde à sa séance suivante sans doublon ; sinon le plus fort volume ; sinon le premier symbole par ordre alphabétique. Les originaux (`daily_raw`, `raw/`) ne changent pas.

Effet mesuré sur la base actuelle, sans rien écrire (`scripts/data/one_row_report.py`, `~/logs/one_row_report.txt`) :

- `daily_adj` : 24 843 593 lignes ; 1 065 clés en double sur 44 titres ; **1 065 lignes retirées** (0,004 %), dont **aucune n'est dans l'univers** ;
- par année : 2017 306, 2018 292, 2019 275, 2020 79, 2021 48, 2022 20, 2023 20, 2025 21, 2026 4 ;
- règle qui décide : symbole qui dure 754, univers 304, non when-issued 7 ; le volume et l'ordre alphabétique ne décident jamais.

Choix du propriétaire (24/12) :

- **When-issued** : le symbole normal passe avant celui de l'univers (`AIMCV`, `NMRKV`, `DISHV`, `FVEVV`, `ANGIV`, `FTV.WD` ; 39 séances), et la règle de D48 reconnaît désormais ces suffixes : quatre lettres et un `V` final (when-issued du Nasdaq), `.WD` et `.WI` (NYSE), en plus du `w` de Massive. Ces symboles ne sont plus dans l'univers. Contrôle sur l'univers 2017–2026 : les 44 symboles de cinq lettres finissant par `V` ont tous coté de 1 à 30 séances autour d'une scission ou d'un regroupement ; `MKC.V` (actions avec droit de vote de McCormick) contient un point et reste.
- **`ZF` et `ZTR`** : perte de l'historique de `ZF` acceptée (fonds fermés, hors univers). Pas de correction de l'attribution : `ZF` reste mêlé à `ZTR` dans le référentiel, seule sa ligne en double disparaît de `daily_adj`.
- **`TWO` le 2017-11-01** : noté pour plus tard. Le saut de 47 % sur une séance vient de la date du regroupement d'actions (1 pour 2), pas de la règle.

**Appliquée le 24/12** (référentiel version 5, commits `be45e25`, `69c36a3`, `0a90f0c`). Deux défauts trouvés en l'appliquant, corrigés avant la reconstruction finale :

- **Sauts de type split lus sur les deux lignes.** Les hausses « de type split » sans split validé (qui écartent un titre de l'univers 252 séances) étaient détectées sur les lignes brutes, doublons compris, dans un ordre aléatoire. Trois faux sauts écartaient à tort FVE (fin 2019), HWM (avril 2020) et SAFE (mars 2023), et ils changeaient d'une construction à l'autre. La ligne gardée est maintenant choisie **avant** la passe 3, sur toutes les années : les sauts, les facteurs d'ajustement et l'univers ne voient qu'elle. L'univers ne peut donc plus entrer dans ce choix, puisqu'il en est construit. L'ordre devient : symbole normal avant when-issued, puis symbole que le titre garde, puis premier symbole par ordre alphabétique. La construction vérifie qu'aucun membre de l'univers ne porte le symbole d'une ligne retirée (0 sur 2017–2026).
- **Départage instable dans l'univers.** Deux symboles d'un même titre qui commencent le même jour (`ZF` et `ZTR`, 2017-01-03) étaient départagés par un tri instable : 106 séances de 2019 changeaient de symbole d'une construction à l'autre. Le symbole départage maintenant l'égalité, et `first_ticker` comme `last_ticker` suivent la même règle. Deux constructions de suite donnent les mêmes fichiers (28 sur 28).

Effet, contre la construction précédente :

- `daily_adj` : 24 842 528 lignes, 1 065 retirées, aucune clé en double.
- `instruments`, `listings`, `splits`, `successors`, `instrument_ciks`, `sic` : identiques. `split_jumps` : 619 → 615 (les faux sauts de FVEVV, ARNC|HWM et SAFE).
- Univers : 12 475 441 → 12 475 868 titre-séances ; 332 sortent (uniquement des when-issued `V` et `.WD`, dont 243 sur l'entraînement) ; 759 entrent (FVE du 2019-12-30 au 2020-12-29, HWM du 2020-04-03 au 2021-04-06, SAFE du 2023-03-29 au 2024-04-01, 253 séances chacun) ; 39 changent de symbole (les six when-issued remplacés par leur symbole normal).

