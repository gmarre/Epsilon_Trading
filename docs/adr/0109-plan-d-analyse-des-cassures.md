# 0109 — Plan d'analyse de l'étape suivante : des cassures inventoriées aux mesures qui les annoncent

- Statut : Proposée (24/12/2026), **rien n'est lancé**
- Date : 2026-12-24
- Décision du propriétaire : D88 (analyse en deux étapes : d'abord sans résultat de trade, ensuite avec l'entrée et la gestion de Noam), D90 (inventaire des cassures, contre-exemples, sélection de mesures stables, multi-titres normalisé, familles d'entrée A, A' et B), D91 (inventaire jour par jour d'abord, marques du propriétaire en complément, jugement par l'espérance nette, SA à 09:30 comme clé de découpage, réglage 2018–2020, contrôle 2021–2022, test une seule fois), D62 et D83 (périodes, famille `breakout_lab`, 10 essais au plus), D64 (critères du verdict) ; demande du 24/12 : préparer le plan pendant les séances de rejeu, sans tâche lourde et sans aucun résultat de trade
- S'appuie sur : ADR 0032 (jeu `candidates_v3`), ADR 0107 (rejeu et protocole des alertes), ADR 0108 (inventaire et confirmation des cassures), `noam.lab.explore` (critères d'une « bonne » mesure, fixés le 19/12)

## Contexte

L'inventaire des cassures (ADR 0108) et les deux revues du propriétaire (60 rejeux, 300 confirmations à l'aveugle) donnent bientôt tout ce qu'il faut pour l'étape suivante : savoir quelles configurations précèdent les cassures qui rapportent, et lesquelles précèdent les fausses cassures.

Le risque principal de cette étape est de choisir la méthode après avoir vu les résultats : définition de la cassure, horizon, seuil de « gagnant », découpages. Avec une centaine de mesures et plusieurs définitions, on trouve toujours une combinaison qui semble marcher. Ce document fixe donc la méthode **avant** toute lecture d'un résultat de trade, comme `noam.lab.explore` l'a fait pour les mesures le 19/12. Ce qui change ensuite se note ici, daté, avec sa raison, et compte comme un essai s'il touche au R.

## Décision

### 0. Préalables (aucun calcul de cette ADR ne part avant)

1. Les **60 rejeux** sont finis (protocole des alertes, ADR 0107 § 1 bis). Le rejeu d'essai DK reste exclu.
2. Les **300 confirmations** sont faites (`breakout_verdicts` : une réponse en cours par ligne).
3. Le propriétaire a validé ce plan, avec ses réponses aux questions ouvertes (dernière section).
4. Une seule commande lourde à la fois (verrou `heavy.lock`), jamais pendant une séance de revue du propriétaire.

### 1. Étape 1, sans résultat de trade : ce que disent les revues

Tout ce qui suit se calcule sur les marques et les bougies jusqu'à D. Aucun trade n'est simulé et aucune séance après D n'est lue, hors du rejeu lui-même. Ces comptes peuvent être montrés au propriétaire dès qu'ils sont prêts.

**1.a Accord sur la définition de la cassure (300 confirmations).**

- Tableau par strate (C, B hors C, A hors B, rejet, sans franchissement, par le bas) : oui, non, douteux.
- Pour chaque définition A, B, C : la part de « oui » parmi ses lignes (précision vue par l'œil) et la part de « oui » des contre-exemples (ce que la définition rate). Les « douteux » sont comptés à part, ni oui ni non.
- **Règle de choix, fixée maintenant** : on retient la définition la plus large dont au moins 80 % des lignes reçoivent « oui », les douteux exclus, avec un intervalle de Wilson à 95 % dont la borne basse dépasse 70 %. Si aucune ne passe, on corrige les seuils sur les 300 réponses : réglage sur les lignes de 2018–2020, contrôle sur 2021–2022, et la correction n'est gardée que si elle passe la règle sur le contrôle.
- Les rejets que le propriétaire voit comme des cassures, et les cassures qu'il refuse, sont listés avec leur graphique pour une lecture qualitative. Ils ne servent pas à régler un seuil hors de la règle ci-dessus.

**1.b Le détecteur et les marques du rejeu (D88, étape 1).**

- **Trait de la résistance** : écart entre `pivot_line_v1` et les résistances tracées dans les rejeux, en ADR, à la séance du tracé. Ce sont des traits à l'aveugle au sens de D86 : le futur n'était pas visible. Médiane et part sous 0,25 ADR. Réglage de `pivot_line_v1` sur 2018–2020 (36 rejeux), contrôle sur 2021–2022 (24).
- **Moment** : la séance de chaque « setup prêt » et de chaque résistance tracée, comparée aux lignes de l'inventaire du même titre (cassure A, B ou C dans les k séances suivantes ; k = 1, 3, 5). Constat de D86 à vérifier sans R : combien de setups le propriétaire marque-t-il avant la cassure mécanique, et combien après ? Pour ceux marqués après, quel critère de l'entonnoir élargi écartait le titre les jours d'avant ?
- **Franchissements en 5 minutes** : heure du franchissement de la résistance, part des E et des N, raisons des N, par SA à 09:30 et 09:35. Ce sont des comptes de décisions, pas de résultats.
- **Anticipations (A)** : nombre, séances avant la cassure mécanique, distance du stop au bas de la consolidation en ADR.

**1.c Ce que les revues ne disent pas.** D91 rappelle que l'œil peut rater des occasions. Les marques servent de contrôle des mesures retenues (§ 3), pas de cible principale.

### 2. Étape 2 : la cible, avec l'entrée et la gestion de Noam

Elle ne part qu'après l'étape 1 et les préalables. Elle tourne sur l'**entraînement seulement** (`LabTable` refuse tout autre jeu).

**Population.** Les lignes de `candidates_v3` (entonnoir élargi, D87) où la définition retenue en 1.a se produit, plus les trois sortes de contre-exemples comme population de contrôle. L'entonnoir strict reste un sous-ensemble repéré (`noam_strict`), jamais un filtre caché.

**Entrée et gestion, celles du moteur (aucune règle nouvelle).**

- **Entrée** : déclencheur de D68 (seuil T = max(plus haut de 09:30–09:35, pivot) + 1 tick, actif dès 09:35 ; gap négatif ; réarmement ; fin à 15:30).
- **Gestion** : stop au plus bas du jour, gestion D71 à D80.
- **Coûts** : ceux de `config/costs.yaml`.
- **Pivot** : celui de la définition retenue, à défaut `pivot_body5`.

C'est la passe B du moteur, telle que `candidates_v3` la calcule déjà dans ses colonnes « après ».

**Cibles, fixées maintenant :**

| Cible | Définition | Sert à |
|---|---|---|
| `R` | résultat net du trade, en R | critère principal : espérance = taux de réussite × gain moyen − taux de perte × perte moyenne (D91) |
| `win` | R net > 0 | taux de réussite |
| `false_breakout` | entrée déclenchée, puis stop touché le jour même (retour sous le plus bas du jour) | la fausse cassure du constat de D88, avec son heure |
| `no_trigger` | cassure à la clôture sans déclenchement intraday valide | ce que l'entrée de Noam ne prend pas |
| MFE, MAE | en R, sur la durée du trade | lecture seulement |

Pour la famille A (anticipation, D90), chaque séance d'une consolidation est une ligne, avec la cible « une cassure de la définition retenue dans les 10 séances, sans clôture sous le bas de la consolidation avant ». Le R d'une entrée A se calcule à l'ouverture suivante, avec un stop sous le bas de la consolidation, comme dans le rejeu.

### 3. Étape 3 : les mesures qui annoncent les cassures gagnantes

**Mesures admises.** Seulement les colonnes connues avant l'entrée (`known_at` ∈ D−1, open, 09:35, entry : 442 colonnes de `candidates_v3`). Jamais une colonne « après » (178). La liste est figée dans un fichier daté (`dataset/candidates_v3_mesures_0109.json`) **avant** le premier calcul de l'étape 2. Toutes sont relatives : ADR, ATR, rapports, rangs du jour (D90, 4).

**Méthode, celle de `noam.lab.explore` (fixée le 19/12), sur le réglage 2018–2020.**

- Déciles de chaque mesure contre R : nombre de trades, taux de réussite, espérance nette, par année et par SA à D−1, 09:30 et 09:35.
- Une mesure est **bonne** si deux conditions tiennent :
  1. sa corrélation de rang avec R dépasse le hasard (p < 0,05, contre 500 rotations des résultats dans le temps à l'intérieur de chaque année, ce qui garde la dépendance des lignes d'une même séance) ;
  2. son signe est le même au moins 3 années sur 3 dans 2018–2020. Une année de moins de 20 trades compte comme un signe différent.
- On compare le nombre de bonnes mesures au nombre attendu par hasard (moyenne sur les rotations). Si le premier n'excède pas nettement le second (au-delà du 95e centile des rotations), on considère qu'aucune mesure n'annonce rien. On le dit, on n'ajuste pas la méthode.

**Stabilité entre groupes (D90, 4).** Une bonne mesure doit garder son signe :

- par secteur (SIC point-in-time de `base/reference/sic`, absent du jeu et à joindre, regroupé en grandes divisions) ;
- par tranche de prix (terciles) ;
- par tranche de capitalisation (terciles de `mkt_cap`).

On exige le même signe dans au moins 2 groupes sur 3 de chaque découpage. Sinon, elle est écartée.

**Contrôle 2021–2022.** Les mesures retenues sont relues une fois sur 2021–2022 : même signe sur chacune des deux années. Celles qui ne tiennent pas sont écartées, sans recherche de remplaçante sur le contrôle.

**Contrôle par l'œil (D91).** Les mesures retenues doivent séparer aussi les « oui » des « non » du propriétaire (revue classique et confirmations), dans le même sens, avec une AUC ≥ 0,60 ou ≤ 0,40 selon le sens. C'est un contrôle : une mesure qui sépare les R sans séparer ses marques est signalée, pas écartée.

### 4. Étape 4 : l'hypothèse du SA (D91)

Hypothèse du propriétaire : en SA défavorable, davantage de fausses cassures.

- **Mesure** : taux de `false_breakout` parmi les trades déclenchés, par niveau de SA à 09:30 (0,25 ; 0,5 ; 1). Le SA à 09:35 est lu à part, comme découpage seulement : il contient les 5 premières minutes de D.
- **Test, fixé maintenant** : sur le réglage 2018–2020, le taux en SA ≤ 0,5 est supérieur au taux en SA ≥ 1, avec un intervalle à 95 % par bootstrap **par séance** (les lignes d'une même séance tirées ensemble) qui ne contient pas 0. Puis une seule vérification sur 2021–2022, même sens.
- **Si l'hypothèse tient**, la règle « pas d'entrée sous tel SA » devient une variante candidate (un essai, § 5). Sinon, le SA reste une clé de lecture.

### 5. Étape 5 : règles, modèle et comparaison des entrées

- **Règles simples** : 2 à 4 seuils sur les mesures retenues, réglés sur 2018–2020.
- **LightGBM** sur les mêmes mesures (plan v2, § 4), gardé seulement s'il bat nettement les règles.
- **Walk-forward interne** : 2018–2020 → 2021, 2018–2021 → 2022, coupure de 20 séances entre apprentissage et évaluation.
- **Comparaison des entrées** avec la même gestion et les mêmes garde-fous : A (anticipation), A' (cassure de la droite oblique, D84) et B (Noam). Pour chacune : R par trade, taux de réussite, espérance nette, part de fausses cassures, R gagné ou perdu par l'entrée plus tôt.
- **Références**, toujours affichées à côté :
  - l'entrée au hasard de D67 (200 tirages) ;
  - l'entonnoir strict avec `pivot_base` (V2) ;
  - les règles simples.
- **Essais** : chaque variante qui produit un R sur l'entraînement compte comme un essai de `breakout_lab`. 10 au plus, compteur affiché ; l'étape 1 n'en consomme aucun.

**Budget proposé (6 essais sur 10)**, dans l'ordre :

1. B avec la définition retenue ;
2. B avec les règles simples ;
3. B avec LightGBM (seulement si 2 est positif) ;
4. A ;
5. A' ;
6. la variante SA, si l'étape 4 la justifie.

Les 4 restants servent de réserve pour les corrections, chacune notée ici.

### 6. Sortie

- La configuration retenue doit remplir les critères de D64 sur l'entraînement : au moins 100 trades, espérance > 0,15 R avec borne basse > 0, profit factor ≥ 1,3, robustesse aux coûts × 2 et sans les 5 meilleurs trades, drawdown ≤ 27 %, 12 mois sous l'eau au plus, mieux que 90 % des entrées au hasard. Elle doit aussi battre V2 et le hasard **chaque année** de l'entraînement (plan v2, phase 3).
- Elle devient un YAML de `strategies/breakout_lab/`, joué **une seule fois** sur le test 2023–2024, puis sur la validation après déverrouillage journalisé.

### 7. Ce qui est montré, et quand

| Moment | Montré au propriétaire |
|---|---|
| Pendant les revues | Rien de cette ADR, hors son texte |
| Après les revues | L'étape 1 (comptes d'accord, moments, décisions), puis les étapes 2 à 5 avec leurs R |
| Toujours | Le compteur d'essais, les références, les résultats par année et par SA, jamais un résultat agrégé seul |

### 8. Coût sur le VPS (estimations, à confirmer)

| Calcul | Durée | Remarque |
|---|---|---|
| Étape 1 | moins d'une minute | lecture de la base SQLite et de `candidates_v3` |
| Étape 2 | 1 h à 1 h 30 | colonnes « après » déjà dans le jeu pour les pivots existants ; si la définition retenue demande un autre pivot, une reconstruction du jeu (pic mesuré : 6,1 Go) |
| Étape 3 | de l'ordre de 30 min | `noam lab explore` avec 500 rotations |
| Étapes 4 et 5 | minutes par variante, hors LightGBM | `lightgbm` à ajouter aux dépendances le moment venu (ADR à part) |

Chaque calcul est une commande lourde, une à la fois, en dehors des séances du propriétaire.

## Questions ouvertes au propriétaire (à trancher avant le lancement)

- `TODO(RULE?)` **Gagnant** : R net > 0 (proposé), ou R ≥ 1 ?
- `TODO(RULE?)` **Seuil d'accord** de 1.a : 80 % de « oui », avec une borne basse à 70 % (proposé) ?
- `TODO(RULE?)` **Horizon de la famille A** : une cassure dans les 10 séances (proposé), ou 5 ?
- `TODO(RULE?)` **Stabilité entre groupes** : même signe dans 2 groupes sur 3 de chaque découpage (proposé) ?
- `TODO(RULE?)` **Budget d'essais** : les 6 essais ci-dessus, 4 en réserve ?

## Conséquences

- La méthode est fixée avant les résultats. Une modification après coup est datée ici et, si elle touche au R, compte comme un essai.
- L'étape 1 ne consomme aucun essai et peut être montrée dès la fin des revues. Elle peut aussi changer la définition de la cassure avant tout R.
- Le code nouveau est limité :
  - un module de comptes pour l'étape 1 (`noam.lab.review_stats`, sans I/O de marché) ;
  - la population et les cibles de l'étape 2, à partir des colonnes « après » du jeu ;
  - le reste réutilise `noam.lab.explore` et le moteur.

## Alternatives écartées

- **Partir des marques du propriétaire comme cible principale** : D91 les met en complément. Son œil peut rater des occasions, et 60 rejeux donnent trop peu de lignes.
- **Choisir la définition de la cassure sur le R** : c'est la fourche de chemins que cette ADR veut éviter. La définition se choisit sur l'œil (1.a), avant tout R.
- **Lancer l'étape 2 tout de suite, en arrière-plan** : contraire à la demande du propriétaire (aucun calcul lourd pendant ses séances, aucun résultat avant la fin des revues). Un résultat calculé et non montré tenterait de toute façon d'ajuster la méthode.
