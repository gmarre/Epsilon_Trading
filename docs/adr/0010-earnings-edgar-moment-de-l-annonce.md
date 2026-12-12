# 0010 — Earnings depuis EDGAR : date et moment de l'annonce

- Statut : Acceptée
- Date : 2026-12-12
- Exigences : hard rules D25 (4) et (5) ; décision D31

## Contexte

Les hard rules interdisent un achat si des résultats tombent dans les 3 jours et imposent de sortir avant l'annonce sauf gain ≥ 3 ADR (D25). D31 retient les dates réelles des 8-K item 2.02 d'EDGAR ; une heure inconnue vaut « avant l'ouverture ». L'archive SEC `submissions` (déjà téléchargée) donne pour chaque dépôt son heure d'acceptation `acceptanceDateTime`, en UTC (vérifié : Apple dépose à 21:30Z en hiver et 20:30Z en été, soit 16:30 à New York).

## Décision

1. `events/earnings.parquet` (`noam data build-earnings`) : un 8-K (hors amendements 8-K/A) avec l'item 2.02 est une annonce. Lecture des pages récente et anciennes de chaque CIK, depuis le début de la période.
2. **Moment** : à partir de l'heure d'acceptation et du calendrier XNYS : `before_open` (avant l'ouverture de sa date à New York, ou un jour fermé : séance suivante), `during_session`, `after_close` (à la clôture ou après), `unknown` (sans heure : avant l'ouverture de la date de dépôt, D31). `session` est la séance de l'annonce, `reaction_session` la première séance dont les prix peuvent en tenir compte (la suivante pour `after_close`).
3. **Rattachement** : par CIK, à chaque instrument qui a porté ce CIK dans les instantanés (`base/reference/instrument_ciks.parquet`, qui garde les deux CIK d'un titre successeur relié, ADR 0008 règle 8), dans la vie de l'instrument ; une ligne par (instrument, séance).

## Conséquences

- Sur 2017–2026 : 168 352 annonces, toutes horodatées (aucune `unknown`) ; 57 % après la clôture, 36 % avant l'ouverture, 6 % pendant la séance. 71 à 77 % des titres de l'univers ont au moins une annonce dans l'année : les émetteurs étrangers (la plupart des ADR) déposent des 6-K sans items, et les fonds fermés typés CS ne publient pas de résultats.
- Contrôle par échantillon 2024 (10 sociétés, `tests/data/test_events_real.py`) : dates et moments conformes au calendrier publié (Apple, Microsoft, Nvidia, Amazon, Alphabet, Tesla après la clôture ; JPMorgan, Exxon, Walmart, Coca-Cola avant l'ouverture).
- Tout 8-K item 2.02 compte : Tesla y dépose aussi ses livraisons trimestrielles, d'autres sociétés des résultats préliminaires. C'est plus prudent pour la règle des 3 jours.
- `during_session` : l'heure est celle du dépôt, souvent postérieure au communiqué de presse publié avant l'ouverture. Pour HR-05, une telle annonce est traitée comme avant l'ouverture : sortie à la clôture de la veille (D53, `intraday_filing: before_open`).
- Titre sans aucune date connue (D52) : pas bloqué à l'achat (`unknown_date_blocks: false`) ; trades marqués `earnings_unknown` et rapportés à part ; variante bloquante conservée. Ces titres peuvent traverser une annonce sans protection HR-04 ni HR-05.
- Limite connue (CR-06) : la date réelle peut différer de la date annoncée à l'avance ; approximation acceptée (D31).

## Alternatives écartées

- **Date de dépôt seule** : un dépôt accepté après 17:30 prend la date du jour ouvré suivant chez EDGAR ; l'heure d'acceptation est plus juste.
- **Calendrier d'earnings commercial** : payant, rarement point-in-time.
