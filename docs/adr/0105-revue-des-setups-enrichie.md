# 0105 — Revue des setups : trait, étiquettes rapides, commentaire, jours voisins

- Statut : Proposée (demandée par le propriétaire ; les choix notés « à confirmer » attendent sa réponse)
- Date : 2026-12-16
- Décision du propriétaire : D84 ; complète l'ADR 0104 (revue aveugle) ; s'appuie sur l'ADR 0033 (droite du moteur, traits du propriétaire)

## Contexte

À la première séance de revue, « oui, non, bof » n'a pas suffi : les drapeaux ascendants et descendants sont mal vus, et la résistance se trace sur les corps, parfois en oblique (D84). Il faut que le propriétaire puisse dire ce qu'il voit et tracer sa résistance, pour régler le détecteur du moteur.

## Décision

1. **Deux vues.** La liste garde ses douze graphiques par page et ses réponses au clavier. « Agrandir » ouvre un graphique en grand (`?date=…&titre=…`), où l'on trace, étiquette et commente. La liste rappelle ensuite le trait, les étiquettes et le début du commentaire.
2. **Le trait** : deux clics, un clic prend la bougie sous le pointeur. Avec l'aimant (coché au départ), le prix est le haut du corps, max(Open, Close) ; sans lui, c'est celui du clic. Le trait est droit **par séance**, pas par jour de calendrier, et prolongé jusqu'à D. Chaque bout se déplace ; le trait s'efface ou se retrace. Il est enregistré par `/lab/drawn-lines` (ADR 0033).
3. **Les étiquettes rapides** : `ascending_flag`, `descending_flag`, `flat_base`, `triangle`, `other`, plusieurs possibles. À part, un décalage : `too_early` (le bon jour vient k séances **après** D) ou `too_late` (il est passé depuis k séances), k de 1 à 30. Les deux s'excluent. Sens à confirmer.
4. **Le commentaire** : texte libre, 2 000 caractères.
5. **Les lignes du moteur** n'apparaissent, et ne sont demandées à l'API, qu'**après la réponse** : les droites des deux échelles de l'impulsion (`/lab/lines`) et quatre pivots horizontaux (plus haut des 3 et 5 dernières séances, en mèches et en corps). Une case par ligne, toutes cochées au départ ; le choix vaut pour tous les graphiques.
6. **Les pivots horizontaux sont calculés par l'application** : un maximum sur les 3 ou 5 dernières bougies affichées. C'est la définition des colonnes `pivot3`, `pivot5`, `pivot_body3` et `pivot_body5` ; un test vérifie l'égalité avec le tableau du moteur.
7. **Jour précédent, jour suivant** sur le même titre, dans l'entraînement seulement (D62). Le graphique s'arrête toujours la veille du jour affiché. Réponse, trait, étiquettes et commentaire sont ceux du jour affiché.
8. **L'aveugle suit ce qui a été vu.** Passer au jour suivant montre la bougie de D : une réponse donnée ensuite pour D garde `rules_shown = true`. C'est aussi le cas en reculant d'un jour. L'écran prévient avant, et marque ces réponses « pas à l'aveugle ».
9. **Rien ne se perd en silence.** Chaque geste s'enregistre aussitôt (le texte après 0,6 s sans frappe). Un refus reste affiché avec son motif et « Réessayer ».

## API

| Route | Rôle |
|---|---|
| `GET /lab/charts/{instrument_id}/{session}` | Un titre à n'importe quelle séance de l'entraînement, sous la forme d'un graphique de revue |
| `GET /lab/notes?session=`, `PUT` et `DELETE /lab/notes/{session}/{instrument_id}` | Étiquettes rapides et commentaire, table `setup_notes` de `DATA_ROOT/db/noam.sqlite`, jamais dans le dépôt |

- Chaque graphique de revue porte `previous_session` et `next_session`, `null` au bord de l'entraînement.
- Un jour où l'entonnoir n'a pas retenu le titre, `measures` est vide et le verdict de la base V2 est absent. Celui de la 0.7.1 reste calculé.
- Hors entraînement : 404 pour un graphique, 422 pour une note.
- Code : `backend/src/noam/api/setup_charts.py` et `setup_notes.py`. Le graphique vient de `lab/review.py`, sans copie de sa logique ; un test vérifie qu'il est le même qu'à la revue, un autre qu'aucun prix de D n'est lu.

## Conséquences

- **Un trait tracé à l'aveugle** se reconnaît sans champ de plus : son `drawn_at` est antérieur au `labelled_at` de la réponse, et l'étiquette a `rules_shown = false`. Un trait corrigé après la réponse ne doit pas servir à régler le détecteur.
- La trace de ce qui a été vu dure le temps de l'application : elle est perdue si on la recharge (même limite que l'ADR 0104).
- Les étiquettes des jours voisins ne comptent pas dans l'avancement des séances tirées.
- Les graphiques d'un jour voisin n'ont pas été tirés au sort : à traiter à part dans une statistique.

## Alternatives écartées

- **Tracer sur les petits graphiques** : une séance y fait 4 pixels, deux clics ne suffisent pas.
- **Aimant limité aux clics proches du corps** : le même clic donnerait tantôt le corps, tantôt un prix libre.
- **Étiquettes et commentaire dans `setup_labels`** : cette table exige une réponse, et l'on veut pouvoir noter avant de répondre.
- **Calculer les jours voisins dans l'application** à partir de `/instruments/{id}/bars` : moyennes et échelle de prix seraient écrites en double.
