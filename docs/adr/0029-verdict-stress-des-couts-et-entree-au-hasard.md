# 0029 — Verdict : stress des coûts, entrée au hasard et lecture des dix critères

- Statut : Acceptée (trois lectures à confirmer par le propriétaire, marquées TODO(RULE?))
- Date : 2026-12-15
- Exigences : SPEC v1.1 EXE-004, EXE-008 ; décisions D62, D64, D67, D75, D77 ; complète les ADR 0024, 0026 et 0028

## Contexte

D64 fixe dix critères et leurs seuils. D67 fixe l'entrée au hasard. Quelques points restent ouverts : comment rejouer des coûts doublés, quel intervalle à 95 %, ce qu'est la « fenêtre de validité » d'un titre, comment mesurer la durée sous l'eau. Un choix fait après avoir vu les résultats serait une façon de déplacer un seuil. **Les lectures ci-dessous ont donc été écrites et commitées avant le premier calcul de gains.**

## Décision

### Commande et garde-fous

- `noam verdict <run_id>` lit un run terminé de `noam backtest` et complète son dossier. Il refuse un run non terminé, un run du moteur `reference`, un run aux coûts ≠ 1, et tout run qui touche autre chose que l'entraînement.
- La passe B lue doit venir du même commit que le run. Les trades rejoués à coûts ×1 doivent être identiques à ceux du run, sinon le verdict s'arrête.
- Le verdict porte sur le profil de référence (D77). Le profil défensif est mesuré à côté, sans verdict.
- Les seuils de D64 sont des constantes de `research/verdict.py`. Ils ne sont dans aucun YAML, donc aucune variante ne peut les déplacer.
- **Graine du premier verdict : `20261215`**, passée à `noam backtest --seed`. Chaque usage a sa suite : 1 pour les tirages, 2 pour l'intervalle, 3 pour l'intervalle par mois.

### Stress des coûts (critère 5)

- La **passe C est rejouée** avec les commissions (minimum et plafond compris) et le slippage (minimum compris) multipliés par 2 puis 3. Le dimensionnement et le contrôle des 20 % (D75) voient ces coûts. Les chemins de la passe B ne changent pas : déclenchements, stops, objectifs et R restent ceux calculés à coûts normaux.
- Certains trades peuvent donc être refusés ou plus petits à ×2. Une seconde lecture est affichée pour information : **mêmes trades, mêmes quantités**, seuls les coûts sont recalculés.
- `TODO(RULE?)` : D64 dit « espérance toujours > 0 avec coûts × 2 » sans préciser laquelle des deux lectures juge. Le critère lit la passe C rejouée.

### Intervalle à 95 % (critère 3)

- Bootstrap par percentiles : 10 000 rééchantillonnages des trades du run, avec remise ; quantiles 2,5 % et 97,5 % de la moyenne des r.
- Pour information : le même calcul en tirant des mois d'entrée entiers, car les trades d'un même mois ne sont pas indépendants.
- `TODO(RULE?)` : D64 ne nomme pas la méthode. Le critère lit le tirage trade par trade.

### Entrée au hasard (critère 9, D67)

- **Fenêtre de validité** : bloc de `valid_sessions` séances consécutives (5 pour la stratégie de Noam) pendant lesquelles le titre reste candidat dans l'entonnoir, à partir de sa première séance de candidature. Un titre encore candidat après le bloc ouvre une nouvelle fenêtre.
- **Jour tiré** : un rang de 1 à `valid_sessions`, tiré uniformément dans chaque fenêtre. Si le titre n'est pas ACTIONNABLE ce jour-là, la fenêtre ne donne pas d'entrée. Chaque couple (titre, jour ACTIONNABLE) a la même probabilité, 1 / `valid_sessions`.
  - Tirer parmi les seuls jours ACTIONNABLES de la fenêtre utiliserait le futur : un titre qui casse le lendemain serait tiré plus souvent la veille.
  - `TODO(RULE?)` : D67 ne définit pas la fenêtre plus précisément.
- **Entrée** : Open de la barre de 09:35, qui sert aussi de déclencheur pour la bande limite du dimensionnement. Pas de barre à cette minute : pas d'entrée. Slippage et commissions normaux.
- **Stop** : E − k × ATR14 de D−1, arrondi au cent inférieur. k est la médiane de (E − stop initial) / ATR14 des trades du run.
- **Reste identique** : gestion, dimensionnement, hard rules, classement et passe C.
- **Cache** : les chemins de toutes les entrées possibles sont calculés une fois par la boucle de la passe B (`run_pass_b(source=…)`) dans `runs/random_entry/<stratégie>/`. Un tirage ne rejoue que la passe C.
- **Critère** : part des 200 tirages dont l'espérance est strictement inférieure à celle du run. Un tirage sans trade compte 0 R.
- **Variante pour information** : premier déclenchement exécuté de la stratégie le jour tiré, avec les chemins du run. Elle isole l'apport du choix du jour.

### Autres critères

- **6, meilleurs trades** : les 5 trades au r le plus élevé sont retirés, sans rejouer le portefeuille.
- **7, drawdown** : sur la valeur du compte en clôture, capital de départ compris.
- **8, sous l'eau** : du sommet au retour au sommet, en dates de calendrier ; rempli si le retour a lieu au plus tard 12 mois après le sommet. Une période non terminée compte jusqu'à la fin de l'entraînement.
- **10, test** : `not_evaluated` tant que la période de test n'est pas jouée.
- Une valeur impossible à mesurer rend le critère non rempli. Le résultat global est « rempli » seulement si les dix le sont.

### Sorties

- `verdict.json`, `verdict.html` (page autonome) et `verdict/` (trades à ×2 et ×3, tirages) dans le dossier du run. Même run et même graine : mêmes fichiers.
- `GET /runs/{id}/verdict` renvoie le JSON, 404 si le verdict n'a pas été calculé. La route est **absente du schéma OpenAPI** (`include_in_schema=False`) : `app/openapi.json` appartient à la session app, qui retirera ce drapeau et régénérera le schéma dans le même commit.

## Conséquences

- `noam backtest --costs 2` (ou 3) est accepté avec le moteur `fast` ; le moteur `reference` le refuse.
- `trades.parquet` a une colonne de plus, `slippage_bps`. `entry_price` est le prix réellement payé, égal au E du chemin à coûts normaux.
- Le verdict rend visibles des gains sur l'entraînement. La console n'affiche toujours que des comptes.

## Alternatives écartées

- **Recalculer la passe B avec un slippage doublé** : E changerait, donc les stops et les objectifs en R ; on comparerait deux stratégies au lieu de deux niveaux de coûts.
- **Intervalle par loi normale** : les r d'un breakout sont très asymétriques.
- **Un jour tiré parmi les jours ACTIONNABLES** : fuite du futur décrite plus haut.
