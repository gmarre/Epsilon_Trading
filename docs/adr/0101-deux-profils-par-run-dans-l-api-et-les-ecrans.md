# 0101 — Deux profils par run dans l'API et les écrans

- Statut : Acceptée
- Date : 2026-12-15
- Exigences : décisions D74 (numérotation), D76, D77 ; complète les ADR 0019, 0026, 0028 et 0100

## Contexte

D77 sépare deux profils calculés à chaque run (ADR 0026) :

- **risque constant** : paliers désactivés, seul profil lu par le verdict ;
- **défensif** : paliers DD1 à DD4 et trades à blanc, rapporté à côté pour comparaison.

`noam backtest` les écrit tous les deux (ADR 0028) : `metrics.json`, `equity.json` et `trades.json` pour la référence, `metrics_defensive.json` et des Parquet dans `defensive/` pour l'autre. L'API ne montrait qu'un jeu de résultats, et l'ADR 0100 plaçait les paliers et les trades à blanc dans ce jeu unique.

## Décision

1. **La référence reste le résultat du run.** `metrics`, `by_year`, `by_regime` et `headline` gardent leur sens et portent sur le profil nommé par le nouveau champ `profile` (`constant_risk | defensive`, `null` sans résultats). Une stratégie dont les paliers ont `role: reference` a `profile: defensive` et pas de second profil.
2. **Le second profil est dans `companion`** (`profile`, `metrics`, `by_year`, `by_regime`), `null` s'il n'existe pas.
3. **`?profile=` sur `/runs/{id}/trades` et `/runs/{id}/equity`**, profil de référence par défaut. Un profil que le run n'a pas donne 404, jamais les chiffres de l'autre.
4. **Paliers et trades à blanc suivent leur profil.** `level` et les trades `shadow` viennent des fichiers du profil défensif. En risque constant, `level` vaut `null` et il n'y a pas de trade à blanc.
5. **Prix.**
   - `fill_price` (facultatif) est l'Open brut de la minute d'exécution (ADR 0027) ; l'écart avec `entry_price` est le slippage.
   - `exit_price` vaut `null` pour un trade à blanc : rien n'a été vendu.
6. **Écrans Résultats et Comparaison** : un sélecteur « Risque constant (référence du verdict) » et « Défensif (comparaison) ».
   - Le choix est dans l'URL (`?profile=defensive`), donc partageable et conservé au retour.
   - La frise des paliers et le panneau des trades à blanc n'existent que sur le profil défensif, avec la mention « Le verdict ne lit pas ce profil ».
   - La comparaison met côte à côte le même profil de chaque run, jamais deux profils différents.

`noam.api.run_profiles` lit le dossier du run sans rien recalculer : les trades du profil défensif passent par la même fonction que ceux de la référence.

## Conséquences

- Les runs antérieurs restent lisibles : `companion` vaut `null` et le sélecteur n'apparaît pas.
- La liste des runs et `headline` montrent le risque constant.

## Alternatives écartées

- **Un run par profil** : il doublerait le registre et le compteur d'essais pour un même calcul.
- **Les deux profils dans chaque réponse** : la liste des trades serait envoyée deux fois alors qu'un seul profil est affiché.
- **Les deux profils superposés sur la même courbe** : l'écran mettrait au même niveau la référence et la comparaison.
