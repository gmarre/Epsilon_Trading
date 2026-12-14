# 0022 — Deux échelles de prix pour les barres d'un titre

- Statut : Acceptée
- Date : 2026-12-14
- Exigences : D63 (corrections de données) ; ADR 0006 (prix bruts pour l'exécution, ajustés pour les indicateurs), 0009 (ajustement des splits), 0020 (vues de l'API, point 6)

## Contexte

L'ADR 0020 servait les barres d'un titre (`GET /instruments/{id}/bars?prices=`) à trois échelles :
- `session` : chaque séance à son échelle, corrections D63 appliquées ;
- `adjusted` : ajustées des splits ;
- `raw` : la base telle que reçue, avant les corrections.

Le propriétaire a relevé que « brut » et « à l'échelle du jour » sont la même chose pour une barre : il n'y a qu'un prix coté par séance. En daily, les deux échelles donnaient d'ailleurs déjà les mêmes barres (la correction de plage D63 est dans `daily_raw`). Seules quelques barres minute différaient, celles qu'une correction D63 touche.

## Décision

Deux échelles seulement :

| `prices=` | Libellé dans l'app | Contenu |
|---|---|---|
| `session` (défaut) | « Bruts (tels que cotés) » | Chaque séance à son échelle, corrections D63 appliquées, barres corrigées marquées `corrected`. |
| `adjusted` | « Ajustés (continus) » | Ajustées des splits à l'échelle de la dernière séance, volumes multipliés (ADR 0009). |

- `prices=raw` est retiré de l'API : il renvoie 422.
- La valeur reçue avant une correction reste lisible dans `corrections[]` de la fiche du titre (`raw`, `corrected`, `reason`) et dans la note sous le graphique (« High corrigé le … : 195,95 reçu → 21,01 »).
- Le nom `session` est gardé dans le contrat : il dit à quelle échelle sont les prix ; le libellé de l'interface dit ce qu'ils sont pour le lecteur.

Le point 6 de l'ADR 0020 est modifié en ce sens ; le reste de l'ADR 0020 est inchangé.

## Conséquences

- Un choix de moins dans l'écran Données, sans perte d'information : la correction reste marquée et sa valeur d'origine reste affichée.
- L'API factice marque elle aussi `corrected` sur les barres qu'elle corrige, comme le backend.

## Alternatives écartées

- **Garder `raw` sous un autre libellé** (« avant corrections ») : l'option ne servait qu'à revoir un bad tick, ce que la note et la fiche montrent déjà ; elle ajoutait une troisième échelle à expliquer.
