# 0102 — Écran du verdict

- Statut : Acceptée
- Date : 2026-12-15
- Exigences : P1-17 ; décisions D62, D64, D67, D72, D74 (numérotation), D77 ; complète l'ADR 0029

## Contexte

L'ADR 0029 fixe les calculs du verdict, la commande `noam verdict` et la réponse de `GET /runs/{id}/verdict`. Il laisse à la session app le soin de publier la route dans `app/openapi.json`. Reste à décider ce que l'écran montre, et ce qu'il s'interdit.

## Décision

1. **La route entre dans le schéma OpenAPI** et le client Dart est régénéré. Le contrat est celui du backend, décrit dans `app/assets/fixtures/README.md`. Le test de contrat valide la fixture avec le modèle `RunVerdict`.
2. **Le backend décide critère par critère.** L'écran affiche `status` et ne compare jamais lui-même la valeur au seuil : +0,15 R à l'écran peut être 0,1499.
3. **Le verdict global est déduit des dix statuts**, avec la même règle que le backend, et un garde-fou de plus : un critère absent de la réponse empêche « Rempli ». Un test vérifie que les deux donnent le même résultat.
4. **Les seuils ne se règlent pas** dans l'écran, qui le rappelle (D64).
5. **Quels runs.** L'écran propose seulement ceux que `noam verdict` accepte : terminés, sur l'entraînement seulement, à coûts normaux. Pour un autre run, il dit pourquoi il n'y a pas de verdict. Pour un run accepté mais pas encore jugé, il donne la commande. Il ne lance pas le calcul.
6. **Entrée au hasard** : histogramme des 200 tirages par pas de 0,05 R, la stratégie en trait nommé. La variante « premier déclenchement du jour » est dite « pour information, hors critère ».
7. **Sensibilité** : coûts ×1, ×2, ×3, puis sans les 5 meilleurs trades, et la plus longue période sous l'eau en face de sa limite. La lecture « mêmes trades, coûts recalculés » est donnée pour information.
8. **Essais de la famille** : le plus grand numéro d'essai des runs de la famille, sur `research.max_trials` du fichier. La réponse du verdict ne les contient pas, car ils changent après son calcul.
9. **Sur un téléphone**, chaque critère tient sur deux lignes : la valeur, le seuil et l'état se lisent sans défilement latéral.

## Conséquences

- La fixture `api/runs/125.verdict.json` est une illustration avec un critère manqué. L'écran le dit en tête : ce n'est pas le verdict de la stratégie.
- Le profil défensif (`companion`, `companion_value`) est dans la réponse mais pas sur cet écran, pour ne pas mêler deux lectures. Il se lit dans Résultats et Comparaison (ADR 0101).
- Les trois lectures `TODO(RULE?)` de l'ADR 0029 restent à confirmer par le propriétaire. Les changer ne changerait pas l'écran.

## Alternatives écartées

- **Un score global** : D64 demande que chaque critère soit rempli ; une moyenne ferait compenser un échec.
- **Comparer valeur et seuil dans l'application** : deux endroits décideraient, avec des arrondis différents.
- **Lancer `noam verdict` depuis l'écran** : il faudrait un nouveau type de job ; hors du périmètre de cette étape.
