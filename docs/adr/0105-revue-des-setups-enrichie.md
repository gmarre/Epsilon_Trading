# 0105 — Revue des setups : trait, étiquettes rapides, commentaire, jours voisins

- Statut : Acceptée (D85, 18/12/2026, après relecture de la session moteur)
- Date : 2026-12-16, revue le 2026-12-18
- Décision du propriétaire : D84 et D85 ; complète l'ADR 0104 (revue aveugle) ; s'appuie sur l'ADR 0033 (droite du moteur, traits du propriétaire)
- Amendement (20/12/2026) : droite v1 (D86) et rappel de tracer
- Amendement (21/12/2026) : tracé libre, aimant retenu, indicateur « aimanté / libre »
- Amendement (23/12/2026) : supports

## Contexte

À la première séance de revue, « oui, non, bof » n'a pas suffi : les drapeaux ascendants et descendants sont mal vus, et la résistance se trace sur les corps, parfois en oblique (D84). Il faut que le propriétaire puisse dire ce qu'il voit et tracer sa résistance, pour régler le détecteur du moteur.

## Décision

1. **Deux vues.** La liste garde ses douze graphiques par page et ses réponses au clavier. « Agrandir » ouvre un graphique en grand (`?date=…&titre=…`), où l'on trace, étiquette et commente. La liste rappelle ensuite le trait, les étiquettes et le début du commentaire.
2. **Le trait** : deux clics, un clic prend la bougie sous le pointeur. Avec l'aimant (coché au départ), le prix est le haut du corps, max(Open, Close) ; sans lui, c'est celui du clic. Le trait est droit **par séance**, pas par jour de calendrier, et prolongé jusqu'à D. Chaque bout se déplace ; le trait s'efface ou se retrace. Il est enregistré par `/lab/drawn-lines` (ADR 0033).
3. **Les étiquettes rapides** : `ascending_flag`, `descending_flag`, `flat_base`, `triangle`, `other`, plusieurs possibles. À part, un décalage : `too_early` (le bon jour vient k séances **après** D) ou `too_late` (il est passé depuis k séances), k de 1 à 30. Les deux s'excluent. Sens confirmé (D85) et écrit en clair à l'écran : « Vue trop tôt : bon jour après D », « bon jour : k séances avant D ».
4. **Le commentaire** : texte libre, 2 000 caractères.
5. **Les lignes du moteur** n'apparaissent, et ne sont demandées à l'API, qu'**après la réponse** : les droites des deux échelles de l'impulsion (`/lab/lines`) et quatre pivots horizontaux (plus haut des 3 et 5 dernières séances, en mèches et en corps). Les pivots n'apparaissent qu'avec les droites, une fois que l'API les a servies. Une case par ligne, toutes cochées au départ ; le choix vaut pour tous les graphiques.
6. **Les pivots horizontaux sont calculés par l'application** : un maximum sur les 3 ou 5 dernières bougies affichées. C'est la définition des colonnes `pivot3`, `pivot5`, `pivot_body3` et `pivot_body5` ; un test vérifie l'égalité avec le tableau du moteur.
7. **Jour précédent, jour suivant** sur le même titre, dans l'entraînement seulement (D62). Le graphique s'arrête toujours la veille du jour affiché. Réponse, trait, étiquettes et commentaire sont ceux du jour affiché.
8. **L'aveugle est prouvé par le serveur (D85).** Le serveur note, pour un titre, la première fois qu'il sert les droites du moteur pour D (`/lab/lines`) ou un graphique qui montre la bougie de D (`/lab/charts` d'un jour suivant, `/lab/review`, `/lab/days`). Une réponse, un trait ou une note n'est **à l'aveugle** (`blind`) que s'il a été enregistré **avant** cet instant (`shown_at`). Pour une réponse, il faut aussi `rules_shown = false` : l'application le met à vrai quand les mesures ou les verdicts, qu'elle cache elle-même, ont été vus. La marque vient de l'API : elle reste après un rechargement. L'écran l'affiche sous la réponse et sous le trait, et prévient avant de passer au jour suivant.
9. **Zoom** sur les 30 dernières séances (touche Z), vue entière au départ. Le trait et les droites gardent leurs points : un bout hors du zoom n'est pas déplaçable tant qu'on y reste.
10. **Rien ne se perd en silence.** Chaque geste s'enregistre aussitôt (le texte après 0,6 s sans frappe). Un refus reste affiché avec son motif et « Réessayer ».

## API

| Route | Rôle |
|---|---|
| `GET /lab/charts/{instrument_id}/{session}` | Un titre à n'importe quelle séance de l'entraînement, sous la forme d'un graphique de revue |
| `GET /lab/notes?session=`, `PUT` et `DELETE /lab/notes/{session}/{instrument_id}` | Étiquettes rapides et commentaire, table `setup_notes` de `DATA_ROOT/db/noam.sqlite`, jamais dans le dépôt |
| (aucune route) | Table `setup_reveals` : titre, séance, `lines` (droites de D) ou `bars` (bougies jusqu'à cette séance), premier instant seulement |

- Chaque graphique de revue porte `previous_session` et `next_session`, `null` au bord de l'entraînement.
- Un jour où l'entonnoir n'a pas retenu le titre, `measures` est vide et le verdict de la base V2 est absent. Celui de la 0.7.1 reste calculé.
- Les réponses, traits et notes portent `shown_at` (`null` tant que rien n'a été montré) et `blind`.
- Hors entraînement : 404 pour un graphique, 422 pour une note.
- Code : `backend/src/noam/api/setup_charts.py`, `setup_notes.py` et `setup_reveals.py`. Le graphique vient de `lab/review.py`, sans copie de sa logique ; un test vérifie qu'il est le même qu'à la revue, un autre qu'aucun prix de D n'est lu.

## Conséquences

- Seul ce qui porte `blind = true` sert à régler le détecteur (D85). Un trait corrigé après la réponse perd la marque, puisqu'il est enregistré à nouveau après les droites.
- Les mesures et les verdicts arrivent avec le graphique : leur affichage reste du ressort de l'application (`rules_shown`), pas prouvé par le serveur. Les écrans Données et Titre × jour hors laboratoire ne sont pas suivis, sauf `/lab/days`.
- Les marques posées avant ce changement n'ont pas d'instant : elles comptent comme à l'aveugle si `rules_shown` est faux. La revue était suspendue (D85, point 6), il n'y en a pas ou très peu.
- Les étiquettes des jours voisins ne comptent pas dans l'avancement des séances tirées.
- Les graphiques d'un jour voisin n'ont pas été tirés au sort : à traiter à part dans une statistique.

## Alternatives écartées

- **Tracer sur les petits graphiques** : une séance y fait 4 pixels, deux clics ne suffisent pas.
- **Aimant limité aux clics proches du corps** : le même clic donnerait tantôt le corps, tantôt un prix libre.
- **Étiquettes et commentaire dans `setup_labels`** : cette table exige une réponse, et l'on veut pouvoir noter avant de répondre.
- **Calculer les jours voisins dans l'application** à partir de `/instruments/{id}/bars` : moyennes et échelle de prix seraient écrites en double.

## Amendement du 20/12/2026 : droite v1 (D86) et rappel de tracer

- La revue montre aussi la droite **v1** du moteur (`pivot_line_v1`, dernier segment de l'enveloppe des corps des 20 dernières séances, ADR 0033 amendée), servie par la même route `/lab/lines`. Elle a sa propre case, cochée au départ, et apparaît comme les autres **après la réponse seulement**. Elle est tracée en trait plein, les droites de l'impulsion en tirets longs.
- Tant qu'aucune réponse n'est donnée, un rappel discret, « Trace ta résistance avant de répondre », est affiché au-dessus des réponses, sur le grand graphique et sur chaque petit graphique (un clic l'agrandit). Il ne bloque rien.

## Amendement du 21/12/2026 : tracé libre, aimant retenu, indicateur « aimanté / libre »

Retour du propriétaire : les deux points étaient toujours pris sur un sommet de bougie. L'aimant se recochait à chaque visite.

- **Aimant décoché** : chaque point se pose au **prix exact du curseur**, au cent, sur la séance sous le curseur, quelle que soit la bougie : au-dessus, en dessous ou dans la mèche. Le prix reste au-dessus de zéro ; un clic dans la zone du volume vaut le bas du graphique. Le trait reste droit par séance (point 2), D exclu.
- **Aimant coché** : haut du corps, comme avant.
- **Le dernier choix est retenu** d'une visite à l'autre (réglage `resistance_magnet` de l'application), pour la revue comme pour le rejeu (ADR 0106). Coché à la toute première visite.
- **Chaque bout garde ce que l'aimant a fait** : `snapped` vrai (aimanté) ou faux (libre). Un bout déplacé prend l'état de l'aimant au moment du glisser, l'autre garde le sien. L'écran l'écrit après chaque point : « (aimanté) » ou « (libre) ».
- **Enregistrement** : date, prix et `snapped` de chaque point. Le schéma `DrawnPoint` de l'API (`snapped: bool | null`, facultatif) porte le drapeau à l'entrée (`points`) et en sortie (`start`, `end`) ; deux colonnes de `setup_lines` le gardent, `null` pour les traits enregistrés avant (session moteur, 7dea5d4, servi depuis le redémarrage de `noam-api` du 22/12). L'application l'envoie depuis.
- **Le mode tracé se voit** (22/12) : un clic sur le grand graphique hors du mode tracé n'y fait rien. Il affiche maintenant comment tracer : « Tracer la résistance » (T), puis deux points. Les petits graphiques de la liste ne se tracent pas : « Agrandir » d'abord.

## Amendement du 23/12/2026 : supports

La résistance n'est plus le seul trait : jusqu'à deux supports par graphique (bas de la consolidation, support large), chacun enregistré avec son type. Règles, aimant et contrat demandé à `/lab/drawn-lines` : ADR 0106, « Supports ». Tant que cette route ne les garde pas, l'écran ne les propose pas sur l'API réelle. La case de l'aimant s'appelle désormais « Aimanter sur les corps » : haut du corps pour la résistance, bas pour un support.
