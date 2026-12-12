# 0008 — Identité des instruments et univers point-in-time

- Statut : Acceptée
- Date : 2026-12-12
- Exigences : MAR-001 (D13), EXE-006 ; décisions du propriétaire du 12/12/2026

## Contexte

Les données de marché Massive (`day_aggs`, `minute_aggs`) sont indexées par **symbole**. Un symbole change de société dans le temps (FB a été Meta jusqu'en 2022, puis un ETF ProShares) et une société change de symbole (FB → META le 2022-06-09). L'univers MAR-001 doit être reconstruit à chaque date, radiés compris jusqu'à leur radiation, sans ETF, ETN, warrants, droits, SPAC, actions de préférence ni OTC.

Sources disponibles (inventaire du 12/12/2026) :

- 120 instantanés mensuels de la cote (2017-01-31 → 2026-12-07) et celui du 2026-12-12 : symbole, nom, type, place, CIK, FIGI composite et de classe ;
- détails de chaque titre de type action à sa dernière date de cotation connue, et événements de changement de symbole par FIGI (API Massive, téléchargés le 12/12/2026 avant la résiliation) ;
- `daily_raw` : présence de chaque symbole à chaque séance.

Les instantanés couvrent 99,8 à 100 % des lignes daily (symbole présent dans l'instantané du mois ou du précédent). Les titres radiés ont souvent peu d'identifiants (FIGI pour 26 % d'entre eux, type absent pour 28 % dans la liste des radiés), d'où la règle ci-dessous.

## Décision

1. **`instrument_id`, indépendant du symbole**, calculé sur les lignes des instantanés :
   1. les lignes de même `share_class_figi` forment un instrument (il distingue GOOG de GOOGL et suit FB → META) ;
   2. de même pour `composite_figi` ;
   3. un même symbole dans deux instantanés consécutifs reste le même instrument si aucun identifiant ne se contredit (CIK ou FIGI différents) et si un identifiant, ou à défaut le nom, est égal : un symbole réutilisé par une autre société devient un autre instrument ;
   4. sans FIGI : un symbole qui disparaît est continué par un symbole qui apparaît à l'instantané suivant s'ils ont le même CIK et que ce CIK n'a pas d'autre cotation qui change ce mois-là.

   L'identifiant reprend l'ancre du groupe : `figi:<share_class_figi>` (le plus ancien vu), sinon `cfigi:<composite_figi>`, sinon `cik:<cik>:<premier symbole>:<premier instantané>`, sinon `tkr:<symbole>:<premier instantané>`. Il ne dépend que des fichiers bruts : reconstruire à partir des mêmes fichiers donne les mêmes identifiants.
2. **Attribution d'une séance** : pour (séance s, symbole), on prend la ligne du dernier instantané ≤ s ; si le symbole n'y est pas (cotation du mois), celle du premier instantané ≥ s. Le type, la place et les identifiants d'une cotation sont connus dès sa première séance : ce n'est pas une fuite du futur. Si les deux instantanés désignent deux instruments (symbole réutilisé dans le mois), la bascule se fait à la date de l'événement de changement de symbole, sinon à la date d'introduction ; à défaut, l'ancien instrument garde le mois (compté dans le rapport).
3. **Cotations (`listings`)** : (instrument, symbole, première et dernière séance de négociation). Un titre est dans l'univers à toutes les séances de cet intervalle, suspensions comprises : la radiation est la dernière séance.
4. **Univers MAR-001** (`base/reference/universe/year=AAAA/`) : place ∈ `exchanges` (défaut XNYS, XNAS ; NYSE American exclu par défaut, paramètre conservé) ; catégorie ∈ {action ordinaire : CS, OS ; ADR : ADRC, NYRS, GDR} ; sans type = inconnu, donc exclu ; hors symboles de test ; hors cotations when-issued (symbole suffixé `w`, avant une scission : `TODO(RULE?)`, exclues par défaut, paramètre `--include-when-issued`) ; hors SPAC.
4 bis. **Anomalies transitoires des instantanés** : pour un instrument, une suite d'au plus 6 instantanés dont le type (ou la place) diffère de la même valeur avant et après reprend cette valeur. Cas constaté : environ 440 fonds fermés (FUND) typés CS dans les seuls instantanés du 2019-04-30 au 2019-07-31, qui faisaient entrer 440 titres dans l'univers pendant 5 mois. Un changement durable n'est jamais modifié ; le nombre de lignes lissées est dans le rapport.
5. **Symboles de test** : liste explicite (ATEST.G, ZXZZT…) et motifs des bourses (`[ACMNP]TEST(.x)`, `Z?ZZT`, `ZXIET`, `ZIEXT`, `ZXYZ.x`, `ZVV`, `ZBZX`, `ZTST`). Aucun n'apparaît dans un instantané, donc aucun n'est attribué ; la règle double cette protection. IBO en 2017–2018 (environ 23 $, absent de tout instantané, 404 à l'API au 2018-01-31) n'est pas attribué ; l'IBO de 2024–2026 est Impact BioMedical (NYSE American).
6. **SPAC** (heuristique acceptée par le propriétaire) : nom à la date (« Acquisition Corp », « Capital Corp IV »…), SIC actuel 6770 (Blank Checks, conservé par les SPAC jamais fusionnées), ou unité cotée par le même émetteur dans le même instantané. Le rapport donne les exclusions par année.
7. **SIC** : code actuel de SEC `submissions` (par CIK), avec la date du fichier. Massive ne fournit pas de SIC daté (CCIV au 2021-03-31, avant sa fusion avec Lucid, renvoie déjà 3711). Limite documentée, sans effet en V1 (tous les trades sont SWING, TYP-001).

## Question ouverte

`TODO(RULE?)` — **Titre successeur sous le même symbole** : 249 cas d'actions où le symbole continue d'un instantané au suivant mais le FIGI de classe change (réorganisation en holding : ODP, O-I Glass, Jacobs, DraftKings 2022 ; changement de domicile : Atlassian, Summit ; regroupement d'actions avec nouveau CUSIP ; sortie de faillite : Whiting). La règle 3 en fait deux instruments : l'historique est coupé, et le regroupement est rattaché au nouvel instrument, si bien que l'ancien historique n'est pas ajusté. 185 de ces cas se négocient sans interruption et sans saut de plus de 50 % ; la plupart des 59 sauts sont des regroupements (ln 10, ln 15). Décision demandée au propriétaire (voir le rapport de P1-03).

## Conséquences

- Les tables `base/daily_adj`, `base/reference/universe` et `base/reference/listings` sont indexées par `instrument_id` ; les données minute restent par symbole, la table `listings` fait le lien à une date.
- Un symbole absent de tout instantané (test, when-issued, unités d'un jour) n'est jamais dans l'univers ; ces lignes sont comptées dans le rapport (« non attribuées »).
- Un nouvel instantané qui apporterait un FIGI à un instrument qui n'en avait pas changerait son identifiant (`cik:` → `figi:`) : les runs enregistrent la version des données (règle d'or 6).

## Alternatives écartées

- **Symbole comme clé** : confond les sociétés successives d'un symbole et coupe les séries aux changements de symbole.
- **CIK seul** : une société a plusieurs classes d'actions (GOOG, GOOGL).
- **Liste des radiés seule** : une seule ligne par symbole (la dernière société), sans historique.
