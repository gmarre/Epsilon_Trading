# Plan v2 — Laboratoire breakout (proposition du 15/12/2026)

Statut : validé par le propriétaire le 15/12/2026 (D83), complété le 20/12/2026 (D86 à D88 : retard de l'entonnoir, entonnoir élargi, revue en rejeu à deux niveaux), puis les 21 et 22/12/2026 (D90 : anticipation ou cassure ; D91 : analyse automatique d'abord, SA à l'ouverture). On garde ce qui fait la force de la méthode de Noam (entonnoir de tendance et de momentum, entrée RVOL + opening range de 5 min, gestion) ; seule la détection de la consolidation est revue et apprise sur les données.

## 1. Pourquoi repartir

- Le moteur, les données et l'application sont solides : données nettoyées, moteur rapide équivalent au mode de référence, runs reproductibles, verdict D64, application web.
- Ce qui bloque, c'est la détection de la consolidation. V2 achète des bases larges (16,5 % de gagnants, espérance −0,09 R). Les versions fidèles 0.7.x n'ont presque aucun titre actionnable (1 à 2 trades en 5 ans). Noam juge la consolidation à l'œil, et la plupart de ses setups sont des drapeaux, que nos règles ne savent pas voir.
- Objectif reformulé : une stratégie de breakout rentable, pas forcément identique à Noam.

## 2. Ce qu'on garde, ce qu'on change

| On garde | On change |
|---|---|
| Univers, données, coûts IBKR Fixed, hard rules | La définition de la consolidation : apprise et réglée sur données |
| Entonnoir de Noam : tendance et momentum (un des avantages de la méthode) | Le pivot : pour un drapeau, la résistance récente (plus haut des 3 à 5 dernières séances ou bord haut du canal), pas le sommet du mât |
| Entrée : RVOL et cassure du plus haut de l'opening range de 5 min au-dessus du pivot, stop au plus bas du jour, 3 stops | Le régime (SA) : on mesure s'il vaut mieux ne pas trader en SA 0,25 ou 0,5, plutôt que réduire la taille |
| Gestion de Noam (1R, 2R, 3R, J4, paliers d'extension, suivi MM10) | Nouvelle famille de stratégie (`breakout_lab`), avec son propre compteur d'essais |
| Périodes D62 : entraînement 2018–2022, test 2023–2024, validation 2025–2026 (2017 sert d'échauffement) | |
| Critères du verdict D64 | |

## 3. La consolidation, définie largement

Une consolidation = après une impulsion, le cours, une fois le bruit retiré, évolue dans un canal qui se resserre, à plat, en légère baisse (drapeau) ou en triangle, pendant que le volume diminue ; puis une bougie de cassure avec du volume.

Mesures candidates, toutes normalisées par l'ADR, sur plusieurs fenêtres (3, 5, 10, 15, 20 séances) :
- impulsion : hausse du creux au sommet de la dernière jambe, en ADR, et sa durée ;
- canal de régression des clôtures : pente (ADR par jour, négative pour un drapeau) et largeur (écart des résidus, en ADR) ;
- resserrement : amplitude et corps des dernières séances rapportés à l'impulsion ; NR4 / NR7, bougie incluse dans la précédente ;
- volume : pente du volume dans la base, volume des dernières séances rapporté à l'impulsion et à la moyenne 50 j ;
- position : distance au pivot et au sommet de l'impulsion, en ADR ; distance aux MM10/20/50 ;
- contexte : RS, extension, ADR, momentum, SA et ses 4 conditions, largeur du marché.

## 3bis. Revue en rejeu à deux niveaux (D88)

Constat de la première revue (D86) : le bon moment était souvent 1 à 5 séances avant le jour montré, et l'entonnoir écartait encore le titre ces jours-là (critères qui ne passent qu'après la cassure). D'où l'entonnoir élargi (D87) et une revue qui marque le **moment** et pas seulement la qualité du setup.

- **Échantillon** : environ 60 titres de l'entonnoir élargi, entraînement seulement (2018–2022), répartis par année et par SA ; fenêtre d'environ 40 séances commençant avant l'impulsion.
- **Niveau 1, journalier** : le graphique avance bougie par bougie, sans jamais montrer le futur. Marques : « début de consolidation », « setup prêt : j'achète demain si ma ligne casse » (avec le trait sur les corps), « raté / trop tard ». Un jour sans marque vaut « pas encore » (exemple négatif). Le serveur horodate chaque révélation.
- **Niveau 2, intraday** : le jour qui suit un « setup prêt », rejeu en bougies de 5 min depuis 09:30. Marques : « j'entre ici » (bougie et niveau, stop au plus bas du jour par défaut) ou « pas d'entrée ». Point critique relevé par le propriétaire : fort momentum sur les 5 premières minutes, entrée juste après, poursuite puis retour sous le plus bas du jour.
- **Analyse en deux étapes** :
  1. sans aucun résultat de trade : un détecteur qui reproduit les marques (réglé sur 2018–2020, vérifié sur 2021–2022) ;
  2. ensuite seulement, avec les résultats : application à tout l'entraînement avec l'entrée et la gestion de Noam ; R gagné par une entrée plus précoce ; part des cassures qui reviennent sous le plus bas du jour, à quelle heure, et mesures connues à l'instant de l'entrée qui les annoncent ; variantes d'entrée (opening range 5, 15 ou 30 min, clôture de bougie 5 min au-dessus du seuil, retest, confirmation du marché), chacune comptée comme un essai de `breakout_lab`.

## 3ter. Feuille de route : anticipation ou cassure (D90, 21/12)

**La question centrale.** Deux façons d'entrer sur une consolidation, comparées avec la même gestion :

| Famille | Entrée | Stop | Force | Faiblesse |
|---|---|---|---|---|
| **A. Anticipation** | pendant la consolidation, avant la cassure | sous le bas de la consolidation | prix d'entrée bas, gros mouvement capté en entier | beaucoup de consolidations ne cassent jamais par le haut ; capital immobilisé plus longtemps |
| **A'. Cassure de la droite oblique** (D84) | quand la droite du drapeau, sur les corps, est franchie | plus bas du jour ou bas du drapeau | plus tôt que B, déjà une confirmation | dépend de la qualité du tracé |
| **B. Cassure (Noam)** | résistance franchie, après l'opening range de 5 min | plus bas du jour | confirmation par le prix et le volume | entrée tardive, fausses cassures qui reviennent sous le plus bas du jour |

**Étapes.**
1. **Inventaire des cassures** : le moteur détecte les cassures de consolidation candidates sur tout l'entraînement. Définition en unités relatives : clôture au-dessus du plus haut des corps de la consolidation d'au moins k ADR, volume nettement au-dessus de sa moyenne, après une phase de resserrement. On mesure en ADR et pas en pourcentage : +3 % est énorme pour un titre calme et banal pour un titre nerveux.
2. **Confirmation par le propriétaire** : l'app montre chaque cassure candidate, le propriétaire la confirme ou l'infirme. Les étiquettes deviennent la cible. On montre aussi des **exemples négatifs** : consolidations semblables qui n'ont pas cassé, ou qui ont cassé par le bas. Sans eux, toute mesure semble annoncer la cassure.
3. **Ce qui précède les vraies cassures** : pour chaque jour d'une consolidation, les mesures connues ce soir-là, et la question « une vraie cassure a-t-elle lieu dans les k séances ? ». Analyse par déciles, puis sélection des mesures utiles : stables par année, par secteur, par tranche de prix et de capitalisation. Les autres sont écartées.
4. **Apprentissage** sur les mesures retenues (règles simples, puis LightGBM), réglé sur 2018–2020, contrôlé sur 2021–2022.
5. **Comparaison A / A' / B** avec la même gestion : R par trade, taux de réussite, R gagné ou perdu par l'entrée anticipée, chacune comptée comme un essai de `breakout_lab`.
6. **Test 2023–2024 une seule fois** sur la version retenue, puis validation.

**Principe multi-titres.** Aucun paramètre propre à un titre. Toutes les mesures sont relatives (ADR, ATR, rapports, rangs parmi les titres du jour). Une règle qui ne marche que sur quelques titres, une année ou un secteur est rejetée.

**Analyse automatique d'abord (D91).** La base est l'inventaire systématique, jour par jour : titres de l'entonnoir élargi, cassures qui s'y produisent, configurations qui précèdent les cassures gagnantes, distinguées des fausses cassures. Les marques du propriétaire (revue, rejeu) servent de complément et de contrôle. Jugement avec l'entrée de Noam (opening range 5 min, stop sous le plus bas du jour) et le critère d'espérance : taux de réussite × gain moyen − taux de perte × perte moyenne, nette de coûts.

**Régime à l'ouverture (D91).** Deux mesures de SA, chacune n'utilisant que ce qui est connu à son heure : **SA à 09:30** (clôture et VIX de la veille, gap d'ouverture de SPY, QQQ et IWM) et **SA à 09:35** (plus les 5 premières minutes : direction de SPY et QQQ, part des titres de la watchlist en hausse). Les résultats sont découpés par régime ; hypothèse à vérifier : en régime défavorable, davantage de fausses cassures.

## 4. Apprentissage automatique : simple d'abord

- Pas de réseau de neurones au départ : les données sont tabulaires et bruitées, on aura de l'ordre de 10 000 à 20 000 signaux sur l'entraînement. Un réseau surapprendrait plus et ne s'expliquerait pas.
- Étape 1 : analyse par déciles de chaque mesure contre le résultat (espérance, taux de réussite), par régime.
- Étape 2 : règles simples (2 à 4 seuils) déduites de l'étape 1.
- Étape 3 : modèle d'arbres boostés (LightGBM), avec importance des variables (SHAP), comparé aux règles simples. On ne garde le modèle que s'il fait nettement mieux.
- Réseau de neurones (1D sur 60 séances) : seulement plus tard, en challenger, si le pipeline le permet.

Ce qu'on prédit : pour chaque titre qui passe tendance et momentum le soir D−1, le résultat en R du trade simulé le jour D avec notre entrée et notre gestion (sans contrainte de portefeuille), plus « la cassure a-t-elle eu lieu », le meilleur et le pire moment (MFE, MAE).

Garde-fous :
- tout l'apprentissage sur l'entraînement, en walk-forward interne (2018–2020 → 2021, 2018–2021 → 2022), avec une coupure de 20 séances entre apprentissage et évaluation ;
- nombre d'essais fixé à l'avance (10 au plus) et affiché ;
- toujours comparer à : entrée au hasard, V2, règles simples ;
- résultats par régime de marché : un modèle qui ne marche qu'en 2020 est rejeté ;
- la période de test n'est jouée qu'une fois, sur la version retenue ; la validation est jouée une seule fois ensuite. Test et validation sont considérés comme vierges : aucun résultat n'y a été lu (les 11 trades de Noam de 2025 n'ont servi qu'à vérifier la sélection). Le verrou logiciel reste en place comme garde-fou contre un run par erreur, il se lève par une commande au moment voulu. Le paper trading IBKR vient en plus.

## 5. Le laboratoire dans l'application

1. **Entonnoir visuel** : pour une séance, chaque étape et les titres éliminés, en bougies.
2. **Occasions manquées** : titres qui ont fait une vraie cassure avec volume (par exemple +3 R en 10 séances) sans être actionnables, avec l'étape qui les a écartés.
3. **Revue des setups** : grille de graphiques finissant à D−1, étiquettes oui / non / bof, règles masquées par défaut.
4. **Titre × jour** : bougies 5 min, pivot, opening range, seuil, chaque signal avec ses filtres, et le trade s'il est pris (stops en escalier, ventes, suivi MM10).
5. **Trades** : rejeu, MAE/MFE, type de sortie.
6. **Régime** : SA dans le temps, résultats par niveau, simulation « pas de trade sous tel SA ».
7. **Explorateur de mesures** : déciles de chaque mesure contre le résultat, par régime, corrélations.
8. **Atelier modèle** : entraînement, importance des variables, courbe de calibration, résultat du meilleur décile, comparaison aux références, puis création d'un YAML.
9. **Biais** : contrôles de lecture du futur, survivants, défauts de données, nombre d'essais, coûts.

## 6. Étapes

| Phase | Contenu | Livrable | Critère de sortie |
|---|---|---|---|
| 0. Assainir | Nouvelle famille, plan validé (D83) ; test de conformité D82 reporté après la phase 3 | Journal à jour (D83) | Fait |
| 1. Jeu de données | Candidats tendance + momentum, mesures, trade simulé, régime | `dataset/candidates_v1.parquet` (39 584 lignes, ADR 0032) | Fait le 15/12 : contrôles de causalité verts |
| 1bis. Jeu v3 | Corrections de données (D85), entonnoir élargi (D87), mesures de D86, SA à 09:30 et 09:35 (D91) | `dataset/candidates_v3.parquet` | Contrôles de causalité verts |
| 2. Laboratoire | Écrans 1 à 7, revue classique (5 séances), revue en rejeu à deux niveaux (D88) | Marques du propriétaire, constats écrits | Détecteur fidèle aux marques sur 2021–2022 ; 3 à 5 mesures qui séparent les gagnants, stables par régime |
| 2bis. Cassures | Inventaire automatique des cassures jour par jour (D91), confirmation par le propriétaire, exemples négatifs, sélection des mesures (D90) | Cassures étiquetées, liste des mesures retenues | Mesures stables par année et par groupe de titres |
| 3. Modèle | Règles simples puis LightGBM, walk-forward interne ; comparaison des entrées A, A' et B | 1 YAML candidat | Bat V2 et le hasard sur chaque année de l'entraînement |
| 4. Test | Un run sur 2023–2024 | Verdict D64 | Tous les critères |
| 5. Paper trading | IBKR paper | Journal de trades | Quelques mois conformes au backtest |
