# 0011 — Calendrier macro : événements programmés, source sur chaque ligne

- Statut : Acceptée
- Date : 2026-12-12
- Exigences : EXP-003 (hard rule HR-03) ; décisions D31, D54

## Contexte

HR-03 interdit toute nouvelle entrée pendant la séance qui précède un événement macro majeur : FOMC, CPI, PCE, Jackson Hole. EXP-003 demande un calendrier historisé construit depuis les sources officielles pour 2016–2026, avec la source de chaque ligne. D54 restreint ce calendrier aux événements programmés et connus à l'avance : pas les réunions d'urgence.

## Décision

1. `config/macro_calendar.csv`, versionné : `date, time_et, type, source_url, note`. Une ligne par événement, `date` en heure de New York, `time_et` vide si la source ne donne pas d'heure. `noam data build-macro` le valide (colonnes, dates, heures `HH:MM`, types, source https, doublons, ordre) et le copie tel quel dans `DATA_ROOT/events/`. Le lecteur ajoute `reaction_session` (la date elle-même si c'est une séance, sinon la séance suivante) et `eve_session`, la dernière séance strictement avant l'événement : celle que bloque HR-03, y compris pour un événement un jour de bourse fermée (`closed_day_event: last_session_before`).
2. **FOMC** (federalreserve.gov, pages du calendrier et historiques par année) : réunions programmées, communiqué le dernier jour à 14:00. Sont exclus :
   - les réunions non programmées (2019-10-04, 2020-03-03, 2020-03-15) ;
   - les votes par écrit (notation votes) ;
   - la réunion des 17 et 18 mars 2020, annulée le 15 mars : la veille de la date prévue, on savait déjà qu'elle n'aurait pas lieu.
3. **CPI** : dates de publication du BLS relevées par ALFRED (Fed de Saint-Louis, `release/downloaddates?rid=10`). bls.gov refuse les requêtes automatiques et ce refus n'est pas contourné. En février, ALFRED liste aussi la révision des coefficients saisonniers, quelques jours avant le CPI de janvier : seule la date la plus tardive du mois est gardée. Heure 08:30, l'heure habituelle du BLS : ALFRED ne la donne pas.
4. **PCE** (bea.gov, Personal Income and Outlays) :
   - jusqu'en 2024, date et heure lues sur la ligne d'embargo de chaque communiqué (l'archive du BEA donne des dates de mise en ligne inexactes) ;
   - en 2025 et 2026, date et heure lues sur le calendrier annuel du BEA ;
   - les mises à jour de données hors calendrier sont exclues.
5. **Jackson Hole** (kansascityfed.org, une page par édition) : le jour du discours du président de la Fed, le vendredi (le jeudi en 2020, symposium virtuel). Pas d'heure : les pages n'en donnent pas.
6. **Publications reportées** par un shutdown (2019, 2025) : date réelle, annoncée avant elle, avec une note. Une publication annulée (CPI d'octobre 2025) n'a pas de ligne.

## Conséquences

- 359 événements de 2016-01-20 à 2026-12-23 : 87 FOMC, 131 CPI, 130 PCE, 11 Jackson Hole.
- Années incomplètes :
  - FOMC 2020 : 7 réunions ;
  - CPI 2025 : 11 publications ;
  - PCE 2019 : 11 publications, 2025 : 10.
  - PCE 2026 : 13 publications, avec le rattrapage du shutdown.
- Trois publications tombent un Vendredi saint, bourse fermée (CPI 2017-04-14 et 2020-04-10, PCE 2024-03-29) : leur séance de réaction est le lundi ; HR-03 bloque le jeudi qui précède.
- Contrôle de 10 événements tirés au hasard (graine 2026) en relisant leur source : 10 sur 10 conformes (`tests/unit/events/test_macro.py`). Les 6 CPI de l'échantillon ne sont contrôlés que contre ALFRED.
- Mise à jour : ajouter les lignes de l'année suivante avec leur source, puis relancer `build-macro`.

## Alternatives écartées

- **Calendriers économiques commerciaux** : sans source officielle par ligne, rarement point-in-time.
- **Garder la date programmée d'une réunion annulée** : la veille de cette date, on savait qu'elle n'aurait pas lieu ; le calendrier décrit ce qui était connu la veille de chaque événement.
