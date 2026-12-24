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
4. **Univers MAR-001** (`base/reference/universe/year=AAAA/`) : place ∈ `exchanges` (défaut XNYS, XNAS ; NYSE American exclu par défaut, paramètre conservé) ; catégorie ∈ {action ordinaire : CS, OS ; ADR : ADRC, NYRS, GDR} ; sans type = inconnu, donc exclu ; hors symboles de test ; hors cotations when-issued (symbole suffixé `w`, avant une scission : doublons du titre définitif, exclues, décision D48 ; depuis le 24/12/2026, aussi quatre lettres et un `V` final du Nasdaq, `.WD` et `.WI`, `data_issues.md` § 14 ; paramètre `--include-when-issued`) ; hors SPAC.
4 bis. **Anomalies transitoires des instantanés** : pour un instrument, une suite d'au plus 6 instantanés dont le type (ou la place) diffère de la même valeur avant et après reprend cette valeur. Cas constaté : environ 440 fonds fermés (FUND) typés CS dans les seuls instantanés du 2019-04-30 au 2019-07-31, qui faisaient entrer 440 titres dans l'univers pendant 5 mois. Un changement durable n'est jamais modifié ; le nombre de lignes lissées est dans le rapport.
5. **Symboles de test** : liste explicite (ATEST.G, ZXZZT…) et motifs des bourses (`[ACMNP]TEST(.x)`, `Z?ZZT`, `ZXIET`, `ZIEXT`, `ZXYZ.x`, `ZVV`, `ZBZX`, `ZTST`). Aucun n'apparaît dans un instantané, donc aucun n'est attribué ; la règle double cette protection. IBO en 2017–2018 (environ 23 $, absent de tout instantané, 404 à l'API au 2018-01-31) n'est pas attribué ; l'IBO de 2024–2026 est Impact BioMedical (NYSE American).
6. **SPAC** (heuristique acceptée par le propriétaire) : nom à la date (« Acquisition Corp », « Capital Corp IV »…), SIC actuel 6770 (Blank Checks, conservé par les SPAC jamais fusionnées), ou unité cotée par le même émetteur dans le même instantané. Le rapport donne les exclusions par année.
7. **SIC** : code actuel de SEC `submissions` (par CIK), avec la date du fichier. Massive ne fournit pas de SIC daté (CCIV au 2021-03-31, avant sa fusion avec Lucid, renvoie déjà 3711). Limite documentée, sans effet en V1 (tous les trades sont SWING, TYP-001).
8. **Titre successeur sous le même symbole** (décision D49 du 12/12/2026, règle appliquée après l'attribution, `successors.py`) : quand un symbole passe d'un instrument A à un instrument B d'une séance à la suivante (réorganisation en holding, changement de domicile, regroupement d'actions avec nouveau CUSIP, action traçante devenue société), sans que A ne soit plus jamais négocié ni que B l'ait été avant, B continue A si les deux sont des actions ordinaires ou des ADR et si le prix est continu (|ln(clôture A / ouverture B)| ≤ ln 1,5) ou si le saut s'explique par un split Massive du symbole à ±2 séances. L'instrument relié garde l'identifiant de A ; le split de la frontière est alors validé et appliqué. Garde-fou contre les sorties de faillite (l'ancienne action est annulée, une nouvelle est émise) : pas de lien si le type Massive change (ADR → action ordinaire), si l'un des deux côtés n'est pas sur une bourse (OTC), si A ou B (par CIK) a déposé un 8-K item 1.03 (faillite) dans les 2 ans avant la bascule ou le mois suivant, si le nouveau nom l'indique (« reorganized », « successor », « /NEW »), ou si le nom **et** le CIK changent (noms comparés sur leur premier mot distinctif, formes juridiques et « Holdings » retirés : Xerox Corp → Xerox Holdings reste relié ; Office Depot → The ODP Corporation aussi, le CIK étant le même). Chaque candidat et sa décision sont dans `base/reference/successors.parquet`.

   Résultat sur la base (2017–2026), 199 candidats actions : 158 reliés à prix continu (ODP, O-I Glass, Jacobs, DraftKings 2022, Atlassian, Broadcom 2018, Xerox, Marvell, Exxon 2026…) et 8 par un split (Celldex 1:15, Microbot 1:15, Sirius XM 1:10, Altus 1:20…) ; bloqués : 4 faillites (Bonanza Creek 2017, Whiting 2020, Noble 2022, Wolfspeed 2025), 6 changements de type (ADR → action : Summit, Piedmont, AngloGold…), 19 changements de nom et de CIK (21st Century Fox → Fox Corp, Avidity → Atrium, fusions de SPAC, mais aussi des continuations réelles comme Liberty Interactive → Qurate ou Cedar Fair → Six Flags) ; 4 sauts de prix non expliqués (IAC 2020, Antero Midstream 2019, Dime 2021, Avita 2020).

   Limites connues : les émetteurs étrangers ne déposent pas de 8-K à items (Seadrill, sortie de faillite en 2018, est relié) ; 5 liens gardent un saut de 10 à 46 % à la frontière (conversions de mutuelles bancaires FFBW 1,11 et Lake Shore 1,30, recapitalisation de Biglari 1,46, Chesapeake 1,11, Lionsgate 0,88) ; Noble 2022 est bloqué par sa faillite de 2020 alors que la bascule de 2022 est un rapprochement.

## Conséquences

- `base/reference/instrument_ciks` garde chaque paire (instrument, CIK) vue dans les instantanés : les événements SEC (earnings, ADR 0010) d'un titre successeur relié sont pris sous ses deux CIK.
- Les tables `base/daily_adj`, `base/reference/universe` et `base/reference/listings` sont indexées par `instrument_id` ; les données minute restent par symbole, la table `listings` fait le lien à une date.
- Un symbole absent de tout instantané (test, when-issued, unités d'un jour) n'est jamais dans l'univers ; ces lignes sont comptées dans le rapport (« non attribuées »).
- Un nouvel instantané qui apporterait un FIGI à un instrument qui n'en avait pas changerait son identifiant (`cik:` → `figi:`) : les runs enregistrent la version des données (règle d'or 6).

## Alternatives écartées

- **Symbole comme clé** : confond les sociétés successives d'un symbole et coupe les séries aux changements de symbole.
- **CIK seul** : une société a plusieurs classes d'actions (GOOG, GOOGL).
- **Liste des radiés seule** : une seule ligne par symbole (la dernière société), sans historique.
