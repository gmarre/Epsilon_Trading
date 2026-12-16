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
| 10 | Nombres d'actions EDGAR aberrants (× 1 000) | Aucun : à décider | 82 lignes sur 39 584 de `candidates_v2` ; voir § 10 |
| 11 | Dépôts d'une ancienne société encore lus après son remplacement | Aucun : à décider | 163 lignes ; voir § 11 |
| 12 | Titre rattaché au CIK d'une autre société | Aucun : à décider | Au moins 5 titres, 115 lignes ; voir § 12 |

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

Traitement : aucun. Impact sur ENT-002 (seuil de 10 Md$) : WTW, VSLR et WWD, soit 19 lignes, sont dispensées à tort du RVOL. Un modèle qui lirait `mkt_cap` verrait ces valeurs telles quelles.

## 11. Dépôts d'une ancienne société encore lus

`attach_shares` relie un dépôt à tout instrument qui a porté son CIK, sans regarder jusqu'à quand. Quand un titre change de société (création d'une holding, fusion inversée), les dépôts de l'ancienne restent lus si elle continue d'en faire ou tant qu'ils ne sont pas trop vieux. Cas le plus net : APA depuis 2021, dont la filiale Apache déclare 1 000 actions.

Relevé dans `candidates_v2` : 163 lignes, 6 titres (APA 90, NNDM 22, ANGI 17, OCGN 16, MBOT 11, LLIT 7). Une partie est normale : la nouvelle société n'a pas encore déposé. Les dates de résultats utilisent les mêmes liens et n'ont pas été contrôlées sur ce point.

Traitement : aucun. Correction possible : ne lire un dépôt que pendant les mois où l'instrument porte ce CIK. Elle change `MKT_CAP`, donc les features et les runs.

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

Traitement : aucun. Correction possible : une table de corrections titre → CIK, comme pour les splits.
