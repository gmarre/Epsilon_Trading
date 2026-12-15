# 0030 — Version fidèle au plan de Noam (0.7.0)

- Statut : Acceptée (cinq lectures à confirmer par le propriétaire, marquées TODO(RULE?))
- Date : 2026-12-15
- Exigences : SPEC v1.1 TEC-001 à TEC-007, CON-001 à CON-003, ENT-004, TG-004, TG-006, EXE-001 ; décisions D39, D72, D75, D78, D79, D80 ; source : plan de trading de Noam (document privé, hors du dépôt)

## Contexte

Le premier verdict (D78) portait sur la V2, dont plusieurs règles s'écartent du plan de Noam : critères obligatoires passés en bonus, base large, scans en top 10 %, sortie sous la MM20. D79 et D80 demandent une version fidèle au plan, **d'abord comptée sans lire aucun gain**.

## Décision

### Versions

- `strategies/noam_breakout_long/` passe en 0.7.0. La 0.6.0 (V2) est conservée sous `strategies/_drafts/noam_breakout_long_v2/`, dans la même famille : un seul compteur d'essais (D72).
- Les tests des cas de la SPEC (TG-002 à TG-006, ENT-004) lisent désormais la V2. La 0.7.0 a ses propres tests.

### Entonnoir

- **Scans 1M, 3M, 6M** : `rank_pct(PERFn) >= 95`, avec le socle et la clause `rank_pct(MOM) >= 90` déjà présente. Ces scans restent donc inclus dans SC-W04 (MOM top 10 %) : leur seuil change les étiquettes, pas la liste.
- **Scan en séance (`live_rvol`)** : tout titre négociable à D−1 est candidat le jour D, pour cette séance seulement. Les critères techniques suivent comme pour les autres candidats ; le RVOL est jugé en séance par ENT-002. Nouvelle option de branche `watchlist: false` : le titre n'entre pas dans la watchlist de la note de séance (SA, D39), comme un candidat Gap.
- **TEC-001** : `rising_pivots(2, 2, 60)`, les deux derniers sommets pivots et les deux derniers creux pivots strictement croissants, sur 60 séances. Moins de deux pivots : FAUX. Un pivot n'est connu qu'après ses deux séances de confirmation.
- **TEC-006** : au moins une des 5 dernières séances avec une bougie haussière dont le corps fait ≥ 80 % de l'amplitude, ou ≥ 1 ATR14, ou avale le corps d'une bougie baissière.
- **CON-002, CON-003** : moyenne des 5 dernières séances contre celle des 20 qui les précèdent.

### Gestion

- **J4 (D79)** : action de réexamen `stops_to_day_low`. Le niveau est le plus bas des barres de J4 closes avant 09:35, moins un tick. Le plus bas de la barre où l'action s'exécute n'est pas connu. Un stop n'est jamais abaissé ; un niveau au-dessus du prix vend tout de suite (EXE-001).
- **Stop suiveur MM10 (D80)** : règle générique `opening_range_stop`, sans rien de propre à Noam dans le moteur.
  - La condition (`C < AVGC10`) est lue à la clôture, si le trade est free à ce moment. Elle arme la séance suivante seulement.
  - À la première barre après 09:34, le stop vaut max(stops en place, plus bas de 09:30–09:34 − 1 tick), jusqu'à la clôture. Il ne peut pas être touché par les barres qui le définissent.
  - Les stops en place chez le courtier ne bougent pas : le « retour au BE à la clôture » est la disparition du stop logiciel.
  - Sans aucune barre dans l'opening range, pas de stop logiciel ce jour-là : le stop reste au BE.
  - `managed_by: software` : aucun ordre chez IBKR. Le live (P3) devra annuler les stops du courtier avant de vendre.
- **Ordres stop (D80)** : les stops de même prix sont un seul ordre (`blocks/orders.py: stop_orders`), et la somme des stops du courtier égale toujours la quantité détenue. `risk.tranches.merge_equal_stops` fait payer une seule commission à ces stops en passe C. L'option est `false` par défaut : les résultats de la V2 ne changent pas. Des stops à des prix différents restent des ordres séparés, même vendus au même Open après un gap.

## Conséquences

- Comptes par type de sortie : deux libellés nouveaux, « stop au plus bas du réexamen » et « stop suiveur sous MM ». `paths.parquet` gagne `follow_days` (séances passées sous la règle) et `soft_stops` (séances où le stop logiciel dépassait les stops en place).
- `funnel_log` contient environ 1 600 candidats par séance au lieu d'une centaine. La fiche d'un titre n'affiche « watchlist » que pour un candidat d'un vrai scan.
- L'entrée au hasard du verdict (D67) tire un jour dans la fenêtre de validité du candidat. Avec `live_rvol`, tout titre négociable est candidat chaque jour : cette fenêtre devra être redéfinie avant un verdict de la 0.7.0.

## Questions ouvertes (TODO(RULE?))

1. **Trade jamais remonté au BE après J3.** Les règles 1R et 2R s'arrêtent à J3. Un trade perdant à J4 (stops au plus bas de J4), ou jamais stoppé et déjà ≥ 3R à J4 sans être passé par 2R avant, ne devient plus jamais free. Le suivi MM10 ne s'active alors pas, et la sortie MM20 n'existe plus.
2. **Note de séance sans watchlist.** La liste ACTIONNABLE est presque toujours vide ou formée du seul titre `live_rvol`. La note est alors inconnue et bloque l'entrée (D75).
3. **Trade free au moment de la clôture** : c'est la lecture retenue pour armer le suivi MM10.
4. **Avalement (TEC-006)** : la SPEC ne le définit pas. Lecture retenue : corps contre corps, bougie précédente baissière.
5. **CON-002 et TEC-006** regardent les mêmes 5 séances : de petits corps en moyenne, et au moins une grande bougie haussière.

## Alternatives écartées

- Écrire le stop MM10 comme un stop ordinaire déplacé puis abaissé le soir : contraire à « un stop n'est jamais abaissé » (EXE-001), et le courtier le verrait.
- Fusionner les stops pour toutes les versions : cela changerait le coût des trades du premier verdict.
