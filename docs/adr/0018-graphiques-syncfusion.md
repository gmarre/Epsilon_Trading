# 0018 — Graphiques de l'application : Syncfusion plutôt que Lightweight Charts

- Statut : Acceptée
- Date : 2026-12-14
- Exigences : BACKLOG P1-15 (choix des composants graphiques) et P1-16 (écrans) ; ARCHITECTURE §8

## Contexte

Les écrans de P1-16 demandent : courbe d'equity contre le SPY avec drawdown, graphique d'un
trade (bougies daily et 5 min avec entrée, stops et sorties), barres de l'entonnoir, nuage
MAE/MFE (Diagnostic), courbes superposées (Comparaison). L'application est web en P1 et
mobile en P3, en thèmes sombre et clair, en français.

Deux candidats : **Syncfusion Flutter Charts** (widget Flutter, licence Community) et
**TradingView Lightweight Charts** 5.4 (bibliothèque JavaScript, Apache-2.0) intégrée par une
vue de plateforme (`HtmlElementView` + `dart:js_interop`). Le prototype est l'écran
`#/labo/graphiques` : mêmes données (run 128 des fixtures) dans les deux bibliothèques, et un
test de charge sur des bougies 5 min synthétiques.

## Constats du prototype

| Critère | Syncfusion | Lightweight Charts |
|---|---|---|
| Intégration | widget Flutter ordinaire | vue de plateforme : un `<div>` DOM, script chargé à la demande, ~150 lignes d'interop |
| Thème | couleurs `NoamColors` passées directement | couleurs converties en chaînes CSS ; à reconstruire au changement de thème |
| Polices | celles de Flutter (JetBrains Mono embarquée) | ne voit pas les polices de Flutter : `@font-face` ajouté dans `web/index.html` |
| Format français | `axisLabelFormatter` en Dart | prix au format anglais par défaut ; rappel JS `priceFormatter` nécessaire |
| Tests | rendu dans `flutter test` (écran de résultats et labo testés) | invisible hors navigateur : remplacé par un bouchon dans les tests |
| Mobile (P3) | même code | web seulement ; une WebView et un second chemin de code sur mobile |
| Ergonomie finance | bonne : bougies, bandes de prix, marqueurs, réticule, zoom et défilement | excellente d'emblée : échelle de temps et de prix, étiquettes d'axe, marqueurs, panneaux synchronisés |
| Pièges rencontrés | axe de séances sans trous (`DateTimeCategoryAxis`) : le formateur reçoit un index, pas une date ; axe des prix à bornes explicites sinon il part de 0 ; equity et drawdown sont deux graphiques dont le zoom n'est pas lié | graphique créé avant que le `<div>` ait sa taille (largeur nulle, `fitContent` faux) ; `minBarSpacing` à baisser pour voir 1 826 séances ; molette et glisser captés par le graphique (la page ne défile plus dessus) |
| Charge (bougies 5 min, première image) | voir tableau ci-dessous | voir tableau ci-dessous |
| Licence | Community : gratuite sous conditions (revenu, effectif), inscription chez Syncfusion ; aucune clé ni bandeau pendant le prototype | Apache-2.0 ; attribution TradingView exigée (logo affiché par défaut) |
| Poids | compilé dans l'application | 200 Ko de JS, chargés à l'ouverture du graphique |

Charge mesurée sur le build release, Chrome sans interface avec rendu logiciel (SwiftShader) :
des ordres de grandeur, pas des chiffres de poste de travail.

| Bougies 5 min | Syncfusion | Lightweight Charts |
|---|---|---|
| 2 000 | 0,22 s et 0,34 s | 0,55 s et 0,73 s |
| 20 000 (≈ un an) | 5,8 s et 15,9 s | 1,4 s et 1,7 s |
| 100 000 | 196 s, 205 s et 235 s | 7,6 s |

Syncfusion construit le graphique dans le fil principal : l'onglet est figé pendant ce temps.
Lightweight Charts tient beaucoup mieux les gros volumes ; sur de petits
volumes, son chargement et sa vue de plateforme coûtent plus que le dessin Syncfusion.
Mesure : `#/labo/graphiques?stress=N`, temps écrits dans la console (`LAB_STRESS`).

## Décision

1. **Syncfusion** pour tous les graphiques de P1 (et du mobile en P3).
2. Les écrans n'importent jamais Syncfusion directement : ils utilisent des widgets maison de
   `lib/core/charts/` (`EquityChart`, `TradeChart`, style commun `ChartStyle`). Changer de
   bibliothèque reste une affaire locale.
3. Les volumes de P1 restent dans la zone où Syncfusion est le plus rapide : un trade
   s'affiche sur quelques centaines de barres (daily, ou 5 min sur la fenêtre du trade), une
   courbe d'equity sur ~2 500 séances. **Règle** : un graphique ne reçoit pas plus de
   ~5 000 points ; au-delà, agréger (barres plus longues, une valeur par séance) ou réduire la
   fenêtre avant l'affichage.
4. Lightweight Charts n'est pas retenu. Le labo (`lib/features/lab/`, `web/vendor/lightweight-charts/`)
   reste jusqu'à la fin de P1-16 comme référence de comparaison, puis est retiré.

## Conséquences

- Licence : le propriétaire réclame la licence Community de Syncfusion (gratuite) et vérifie
  qu'il en remplit les conditions ; chaque autre développeur du dépôt en fait autant. Le paquet
  vient de pub.dev : rien de Syncfusion n'est versionné dans le dépôt.
- P1-16 doit lier le zoom de l'equity et du drawdown (un seul graphique à deux axes, ou
  synchronisation des plages visibles) et garder les bornes explicites de l'axe des prix.
- À rouvrir si un écran doit vraiment montrer des dizaines de milliers de barres d'un coup
  (Syncfusion : ~6 à 16 s pour 20 000 bougies), ou si les conditions de la licence Community
  ne sont plus remplies : Lightweight Charts derrière les mêmes widgets, pour le web.

## Alternatives écartées

- **Lightweight Charts** : meilleure ergonomie financière, bien plus rapide sur de gros
  volumes et licence plus simple, mais web seulement, intégration par vue de plateforme (thème, polices, format, événements, tests à
  traiter à part) et second chemin de code pour le mobile.
- **fl_chart ou `CustomPainter`** : non prototypés ; axe de séances, zoom, réticule et marqueurs
  seraient à écrire.
