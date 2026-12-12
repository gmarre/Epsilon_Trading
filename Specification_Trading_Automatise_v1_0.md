Version 1.0 \| 23 octobre 2026 \| SPEC MOM US 001 \| Référence fonctionnelle pour développement et backtest

# Objet du document

Cette spécification définit les comportements retenus pour sélectionner les titres, déclencher les entrées, dimensionner le risque et gérer les positions. La version 1.0 intègre les décisions prises lors de la revue de la v0.3 et du dossier ARCH MOM US 001 version 1.0. Elle sert de référence au développement et aux vérifications du futur moteur.

Le périmètre est une stratégie long momentum sur actions américaines, avec signaux en cinq minutes, déclenchement intraday causal et conservation possible sur plusieurs jours ou semaines. Le swing utilise trois tranches ou un stop final unique pour une ou deux actions. Quality et Growth servent au classement. Toutes les ventes de 30 % utilisent le restant. La progressive exposure réduit le risque après les pertes ; une permission exceptionnelle après gains consécutifs **peut** autoriser un seul trade jusqu’à 3 % de risque, sous conditions et plafonds nominaux.

Les définitions et paramètres de cette référence sont retenus pour permettre des essais reproductibles. Leur mise sous configuration ne démontre ni rentabilité ni robustesse économique. Les mécanismes d’ordres, données historiques et profils de déploiement **doivent** être qualifiés selon les exigences avant activation réelle.

| **Référentiel** | **Contenu**                                                                                                           |
|-----------------|-----------------------------------------------------------------------------------------------------------------------|
| Sources métier  | S1 Plan de Trading ; S2 Noam_Capture_Merge ; S3 Dashboard WSA ; v0.3 annotée ; ARCH MOM US 001 v1.0                   |
| Structure       | 76 exigences ; identifiants antérieurs conservés ; MM-008 et MM-009 ajoutées ; algorithmes, contrats et vérifications |
| Statut          | Version 1.0 du 23 octobre 2026 ; référence fonctionnelle retenue pour développement et backtest                       |
| Étape suivante  | Mettre les profils sous configuration, développer puis qualifier données, moteur et ordres avant mise en service      |

## Lecture recommandée

Lire les conventions, le profil et les décisions, puis les exigences par thème. Les identifiants des 74 exigences antérieures sont conservés ; MM-008 et MM-009 complètent la gestion du risque, portant le total à 76. Les sections 13 à 19 donnent les contrats, algorithmes, vérifications et conditions de mise sous configuration. Le dossier d’architecture précise les composants techniques sans remplacer les règles du présent document.

# 1 Conventions et template des exigences

Chaque exigence suit le même schéma. Les termes DOIT et NE DOIT PAS expriment une obligation du profil actif. PEUT exprime une option ou un bonus ; une option activée possède elle aussi une règle déterministe. L’expression « doit obligatoirement » est normalisée en DOIT, sans niveau d’obligation supplémentaire.

| **Champ**               | **Règle de rédaction**                                                                                                                       |
|-------------------------|----------------------------------------------------------------------------------------------------------------------------------------------|
| Identifiant et objet    | Identifiant unique stable, préfixé par thème. Une modification de seuil conserve l’identifiant et change la version.                         |
| Thème et hiérarchie     | Thème \> sous-thème \> sous-sous-thème 1 \> sous-sous-thème 2. Les niveaux inutilisés sont omis.                                             |
| Description             | Sujet explicite + doit, ne doit pas ou peut + comportement mesurable + condition éventuelle.                                                 |
| Paramètres              | Nom stable, unité ou type, valeur par défaut et traitement des bornes. Valeurs retenues dans le profil v1.0.                                 |
| Timeframe et évaluation | Unité de calcul et instant auquel le résultat devient disponible ; le déclencheur peut avoir une résolution différente.                      |
| Source et statut        | S = origine formation ; V = décision ; P = formalisation quantitative. Ces lettres n’indiquent pas un arbitrage ouvert dans cette référence. |
| Vérification            | Exemple d’acceptation ou de rejet permettant de préparer les tests du futur moteur.                                                          |

## Logique de décision

Les filtres obligatoires activés sont combinés par ET. Les branches d’entrée sont combinées par OU ; une seule entrée est autorisée par symbole à la fois. Un score ou bonus ne compense jamais un filtre obligatoire échoué. Chaque évaluation retourne VRAI, FAUX, INCONNU ou NON_APPLICABLE. INCONNU sur un filtre obligatoire bloque l’entrée ; un score fondamental inconnu suit le traitement neutre de FON-009.

Tous les paramètres des fiches sont variables, typés et versionnés. S, V et P décrivent leur origine historique : source de formation, décision utilisateur ou formalisation quantitative. Dans la version 1.0, ces lettres ne désignent plus un arbitrage en attente : les règles actives et leurs valeurs sont celles retenues dans le profil. Une option désactivée ne devient active qu’avec une nouvelle configuration identifiée. Toute modification d’un seuil ou d’une politique **doit** conserver l’identifiant et changer la version de configuration.

## Périmètre fonctionnel et architecture

Interactive Brokers est le courtier retenu ; Python est privilégié pour les calculs et l’automatisation selon ARCH MOM US 001 version 1.0. La présente spécification impose les comportements et preuves attendus. Elle laisse au dossier d’architecture le choix du stockage, des fournisseurs et des composants. TC2000, TradingView, les captures d’écran et les interventions de ChatGPT ne sont pas des dépendances du moteur cible.

# 2 Définitions communes et profil initial

| **Terme**             | **Définition normative**                                                                                                                                                                                                                                                              |
|-----------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 1D et 1W              | Séance quotidienne et semaine de marché closes. Les calculs d’entrée quotidiens utilisent D−1. Une fenêtre de n séances ignore les jours sans cotation.                                                                                                                               |
| Prix et volume        | OHLC de séance normale, mêmes ajustements de splits au même instant ; volume en actions. Prix négociables distincts des séries analytiques.                                                                                                                                           |
| ATR                   | True Range = maximum de High−Low, abs(High−Close précédent), abs(Low−Close précédent). ATR14 de Wilder : première moyenne simple de 14 TR puis lissage (13 × ATR précédent + TR) / 14.                                                                                                |
| MM et EMA             | MM = SMA des clôtures sauf mention explicite. EMA : coefficient 2 / (n+1), initialisée par SMA sur n clôtures.                                                                                                                                                                        |
| R_prix et R_monétaire | R_prix = entrée moins stop final ; R_monétaire = risque initial réel des tranches et coûts estimés, figé. Résultat r = PnL trade net / R_monétaire. Les seuils de prix 1R 2R 3R utilisent R_prix ; la progressive exposure utilise r. R_palier des versions antérieures est supprimé. |
| J1 à J4               | J1 est la séance de première exécution. J4 est la quatrième séance de détention, indépendamment des week-ends.                                                                                                                                                                        |
| LOD                   | Plus bas de séance normale observé jusqu’au signal ; jamais plus bas de la séance entière calculé a posteriori.                                                                                                                                                                       |
| Percentile            | Pour N valeurs valides, percentile = 100 × (rang moyen croissant − 1) / (N−1). Inverser le sens pour un ratio où plus bas est meilleur. N \< 2 : inconnu.                                                                                                                             |
| Pairs fondamentaux    | Même secteur et même date d’information, dans l’univers historique d’actions. Au moins 20 observations par métrique ; sinon score inconnu. Financials exclus de ce modèle initial et marqués non comparables.                                                                         |

Pour RSI14, les gains et pertes sont calculés sur les variations de clôture et lissés selon Wilder. Une période initiale de 200 séances est nécessaire aux filtres longs ; aucun signal n’est éligible avant disponibilité de toutes les métriques requises. Les historiques de calcul commencent avant la période de mesure de performance.

## Profil de référence et pilote réel

Le profil de référence active la progressive exposure défensive, le SA sans terme B14, X50 \> 5 et Prix \> VWAP. HH HL, pente des moyennes, contraction des amplitudes corps et volumes restent des bonus non éliminatoires de poids nul initial. Prix au-dessus de MM20 MM50 MM200, alignement, RSI, RS, ADR et présence de base restent obligatoires. Les branches IPO, nouveau bull market et EP restent désactivées au départ ; le pilote traite les entrées éligibles en SWING.

La règle de permission exceptionnelle est définie par MM-009 et étudiée dans le profil de recherche. Elle reste désactivée dans le pilote réel jusqu’à qualification séparée. Les signaux simultanés sont classés par Quality Growth, puis rating, puis instrument_id. Les détecteurs quantitatifs sont retenus avec leur domaine d’activation explicite ; ils restent à évaluer économiquement. Les arbitrages D01, D02 et A05 sont fermés par les décisions de cette version.

# 3 Décisions de la version 1

Les décisions suivantes remplacent les dispositions contradictoires des versions antérieures. Les formulations source restent conservées dans leurs documents historiques ; elles ne constituent plus des alternatives actives à la présente référence.

| **Réf** | **Écart ou manque**                                                                      | Décision de référence v1.0                                                                                                           |
|---------|------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| A01     | Potentiel : S1 indique \> 60 % ; S2 p 10 indique ≤ 60 %.                                 | CLOS : décision utilisateur ≤ 60 %. ENT-003 ; divergence historique de S1 conservée en traçabilité.                                  |
| A02     | VWAP optionnel dans S1, obligatoire dans S2 p 11.                                        | CLOS : filtre Prix \> VWAP activé par défaut. ENT-004.                                                                               |
| A03     | La capture SA p 6 montre des valeurs et une note, pas la formule complète.               | CLOS : u = 0 ; formule SA et métriques définies en section 14. Watchlist complète, Top10 interne, données inconnues bloquantes.      |
| A04     | Multiplicateurs et seuils DD DU incompatibles ou incomplets.                             | CLOS : START DD1 à DD4 ; baisse après deux pertes ou dette 4R ; retour +6R et trois gains ; permission exceptionnelle unique MM-009. |
| A05     | Swing p 1 : pourcentages J4 ambigus, quatre ventes de 30 %, gestion du reliquat absente. | CLOS : ventes de 30 % du restant ; 100 → 70 → 49 ; stops jamais abaissés ; reliquat sous stop et sortie MM20.                        |
| A06     | Position p 2 : réaction naturelle, troisième jambe, parabole et trendline non chiffrées. | CLOS pour le profil : détecteurs TG-007 à TG-009 retenus ; POSITION inactif tant qu’aucune branche d’entrée qualifiée n’est activée. |
| A07     | Extension : signe \> 5 et formule « ATR x From 50MA » non précisés.                      | CLOS : X50 = (prix − SMA50) / ATR14 ; filtre obligatoire \> 5 activé. L’exemple à 3 ATR illustre le calcul, pas le seuil.            |
| A08     | EP majeur, IPO récente, nouveau bull market et traction restent discrétionnaires.        | CLOS par périmètre : EP IPO bull désactivés au départ ; traction faux ; biotech prioritaire. Activation future versionnée.           |
| A09     | Entrée « 0 à 5 min » avec High définitif de la première bougie.                          | CLOS : entrée OR au plus tôt après cinq minutes, sans connaissance anticipée du High final.                                          |
| A10     | S1 : LOD partout ; S2 p 8 : Low première bougie pour OR.                                 | CLOS : LOD courant dans tous les scénarios ; variante Low OR désactivée.                                                             |
| A11     | Valeurs, horizons et formules techniques absents ou visuels.                             | CLOS pour définition : fenêtres et seuils quantitatifs retenus ; bonus non éliminatoires ; efficacité à évaluer au backtest.         |

Décisions principales : overnight ; répartition entière des trois stops ; stop unique pour une ou deux actions ; Quality Growth en classement ; distance entrée stop ≤ 0,60 ATR ; VWAP obligatoire ; LOD courant partout ; X50 \> 5 obligatoire ; ventes de 30 % du restant ; stops jamais abaissés à J4 ; suppression de B14 ; paliers défensifs et bonus de risque unique ; achat limite après franchissement, coûts et exposition contrôlés.

# 4 Exigences Marché

## MAR-001 Instruments

**Hiérarchie** Marché \> Univers \> Instruments

**Description** Le système **doit** sélectionner uniquement des actions ordinaires cotées au NYSE ou au NASDAQ et des ETF explicitement autorisés, en USD. Il **doit** exclure les ventes à découvert, options, OTC et ETF à levier ou inverses du profil initial.

**Paramètres variables** exchanges : liste = \[NYSE, NASDAQ\] ; include_etf : bool = vrai ; allow_leverage_etf : bool = faux.

**Timeframe et évaluation** 1D ; constitution de l’univers avant chaque séance.

**Source et statut** S1 Marché ; exclusions formalisées en v1.0. \| P

**Vérification** Une action NASDAQ long est admissible ; un titre OTC est rejeté.

## MAR-002 Négociabilité

**Hiérarchie** Marché \> Univers \> Négociabilité

**Description** Le système **doit** vérifier les permissions effectives du compte IBKR et la négociabilité du contrat à l’instant de décision, ainsi que les filtres de liquidité activés. Il **doit** bloquer une entrée pendant une suspension ou si le titre n’est pas achetable par ce compte. Il **doit** conserver la protection des positions existantes.

**Paramètres variables** price_min : USD = 5 ; dollar_volume_min : USD/j = 20 M ; liquidity_window : séances = 20 ; spread_max : points de base = 30 ; contract_permission_required : vrai.

**Timeframe et évaluation** 1D pour la liquidité ; cotations courantes pour le spread.

**Source et statut** Complément automatisation. \| P

**Vérification** Un volume dollar moyen de 19 M est rejeté ; sans spread réel ou simulé, l’entrée est bloquée.

## MAR-003 Séance

**Hiérarchie** Marché \> Calendrier \> Séance

**Description** Le système **doit** utiliser le calendrier de la place et le fuseau America/New_York. Il **doit** rechercher les entrées après formation de l’opening range et avant l’heure limite. Il **doit** autoriser la conservation overnight des positions.

**Paramètres variables** opening_range : minutes = 5 ; last_entry_before_close : minutes = 30 ; overnight : bool = vrai, confirmé.

**Timeframe et évaluation** Intraday ; heures normales de cotation, séances écourtées incluses.

**Source et statut** S1 Entrées ; S2 p 8 ; décision utilisateur U1. \| V

**Vérification** Aucune entrée à 09 h 34 ; une entrée à 09 h 35 **peut** être examinée.

# 5 Exigences Type de Trade

## TYP-001 Priorité

**Hiérarchie** Type de Trade \> Classification \> Priorité

**Description** Le système **doit** figer le type avant l’entrée. Il **doit** choisir SWING si le titre est une biotech ou si le mode traction est actif ; sinon POSITION si au moins un signal activé et valide de type EP majeur, sortie de base IPO ou nouveau bull market existe ; sinon SWING. Une branche désactivée ne **doit** pas influencer le type.

**Paramètres variables** traction_mode : faux ; biotech_codes : liste sectorielle versionnée ; ep_branch_enabled : faux au départ ; ipo_branch : faux ; bull_branch : faux.

**Timeframe et évaluation** Préentrée ; signaux disponibles à cet instant.

**Source et statut** S1 Type de trade ; S2 p 13. \| S

**Vérification** EP activé valide et biotech donnent SWING ; EP activé valide seul donne POSITION ; EP désactivé ne donne pas POSITION.

## TYP-002 Episodic Pivot

**Hiérarchie** Type de Trade \> Classification \> Episodic Pivot

**Description** Si la branche EP est activée dans un profil qualifié, le système **doit** marquer EP majeur uniquement si un catalyseur public horodaté est associé à un gap et une participation suffisants. Sans donnée de catalyseur, il **doit** produire INCONNU et ne pas attribuer POSITION sur ce seul motif. La branche **doit** rester désactivée dans les profils initiaux sans flux de catalyseurs qualifié.

**Paramètres variables** ep_branch_enabled : faux au départ ; ep_gap_min : % = 8 ; ep_rvol_day_min : ratio = 2 ; ep_age_max : séances = 3 ; catalyst_required : vrai ; proxy interne distinct du scan TC2000.

**Timeframe et évaluation** Gap à l’ouverture ; RVOL cumulé courant / moyenne journalière D−1.

**Source et statut** S1 EP Catalyst ; définition formalisée en v1.0. \| P

**Vérification** Un gap de 9 % sans catalyseur connu ne suffit pas.

## TYP-003 IPO et marché haussier

**Hiérarchie** Type de Trade \> Classification \> IPO et marché haussier

**Description** Le système **peut** activer les branches IPO et nouveau bull market lorsque leurs détecteurs sont configurés. Il **doit** maintenir ces branches désactivées dans le profil initial tant que leur définition et les exceptions aux historiques longs ne sont pas validées.

**Paramètres variables** ipo_branch : bool = faux ; bull_branch : bool = faux ; ipo_age_max : séances = 252 ; base_min : séances = 10. Seuils de référence v1.0.

**Timeframe et évaluation** 1D ; révision après clôture.

**Source et statut** S1 Type de trade ; périmètre A08 fermé par désactivation initiale. \| P

**Vérification** Une IPO sans MM200 ne reçoit pas une exemption implicite.

# 6 Exigences Money Management

## MM-001 Risque de base

**Hiérarchie** Money Management \> Budget \> Risque de base

**Description** Le système **doit** calculer le budget autorisé à partir de l’equity courante avant ordre et du taux du niveau défensif START ou DD. Il **doit** appliquer SA puis le plafond de MM-005. Il **doit** distinguer ce budget, le risque monétaire effectivement engagé, R_prix pour la gestion et le résultat normalisé r de MM-008.

**Paramètres variables** initial_capital : USD = 10 000 pour essais ; start_risk_pct : % = 1 ; equity_basis : equity courante valide ; taux START DD : section 15 ; levier économique = 1.

**Timeframe et évaluation** Avant chaque ordre ; equity valorisée avec les données disponibles.

**Source et statut** Décisions utilisateur et ARCH MOM US 001 chapitres 10 à 12 ; référence v1.0. \| V

**Vérification** Avec 10 000 USD et 1 %, le budget de base vaut 100 USD.

## MM-002 Indicateurs

**Hiérarchie** Money Management \> Situational Awareness \> Indicateurs

**Description** Le système **doit** calculer VIX, position des proxys SPY QQQ IWM par rapport à SMA20, extension SPY à SMA50, gap SPY, part de watchlist en hausse, part de Top10 en hausse et état Holdings. Il **doit** utiliser les définitions causales de la section 14. Le Top10 **doit** provenir de la watchlist ACTIONNABLE complète, sans sélection silencieuse des seuls titres cotés disponibles.

**Paramètres variables** market_proxies : \[SPY,QQQ,IWM\] ; vol_leaders_n : 10 ; top10_scope : ACTIONNABLE figé avant ouverture ; market_extension_proxy : SPY ; gap_proxy : SPY ; source_old_up_term : 0.

**Timeframe et évaluation** 1D clos D−1 pour MM20 et MM50 ATR ; VIX courant ; données de séance reçues pour parts en hausse et RVOL ; évaluation au pas d’une minute.

**Source et statut** S1 routine SA ; S3 Dashboard F3 F13 ; décisions D01 et ARCH MOM US 001 chapitre 8. \| V

**Vérification** L’instantané de 09 h 45 ne contient aucune valeur de clôture du jour.

## MM-003 Décision du risque

**Hiérarchie** Money Management \> Situational Awareness \> Décision du risque

**Description** Le système **doit** calculer la note et le nombre de conditions défavorables selon la section 14. Il **doit** appliquer SA = 0,25 avec au moins deux conditions défavorables, 0,5 avec une, 1,5 si aucune n’est présente et que les trois proxys sont favorables avec extension \< 5 ATR et note ≥ 3, sinon 1. Une donnée obligatoire inconnue ou périmée **doit** bloquer l’entrée. NO_TRADE **doit** rester une interdiction indépendante.

**Paramètres variables** sa_enabled : vrai ; VIX défavorable : \> 20 ; proxys favorables : au moins 2 sur 3 ; extension défavorable : ≥ 5 ATR ; note défavorable : \< 1,5 ; note agressive : ≥ 3 ; u : 0 ; no_trade_override : bloquant.

**Timeframe et évaluation** Avant ouverture et avant nouvelle entrée.

**Source et statut** S3 Dashboard F3 F13 ; retrait de B14 et métriques normalisées retenus en v1.0, section 14. \| V

**Vérification** VIX 19,58 ; deux proxys YES ; extension 6,75 ; note 1,25 : deux conditions défavorables donnent SA = 0,25.

# 6 Exigences Money Management

## MM-004 États

**Hiérarchie** Money Management \> Progressive exposure \> États défensifs

**Description** Le système **doit** démarrer à START et utiliser les niveaux START, DD1, DD2, DD3, DD4. Après clôture d’un trade, il **doit** descendre d’un niveau si la dette de pertes atteint 4 R ou après deux trades perdants consécutifs. Dans un niveau DD, il **doit** remonter d’un seul niveau après un cumul net de récupération ≥ 6 R et au moins trois trades gagnants clôturés à ce niveau. La baisse **doit** primer sur la remontée. Au changement ou sur nouveau seuil bas en DD4, il **doit** remettre les compteurs à zéro sans reporter le dépassement. Les taux plus élevés permanents DU1 DU2 DU3 ne **doivent** pas être utilisés.

**Paramètres variables** rates_pct : START=1 ; DD1=0,5 ; DD2=0,25 ; DD3=0,125 ; DD4=0,0625 ; loss_debt_threshold_R : 4 ; consecutive_losses : 2 ; recovery_R : 6 ; recovery_wins : 3 ; normalization : MM-008.

**Timeframe et évaluation** Après clôture complète et rapprochement ; nouveau niveau applicable à la prochaine entrée, jamais élargissement du risque détenu.

**Source et statut** Décision de conception PE-01 ARCH MOM US 001 chapitre 10, retenue à la demande utilisateur. \| V

**Vérification** Deux pertes à START donnent DD1 ; trois gains totalisant +6 R à DD1 donnent START ; une série gagnante ne crée pas de DU permanent.

## MM-005 Combinaison et plafond

**Hiérarchie** Money Management \> Budget \> Combinaison et plafond

**Description** Le système **doit** calculer risque_effectif_pct = min(taux_du_niveau × SA, 2,5 %), puis budget = equity courante × risque_effectif_pct. Si et seulement si MM-009 autorise un trade exceptionnel, il **doit** employer le taux exceptionnel 2 % avant SA et le plafond exceptionnel 3 % après SA. Les plafonds de cash, risque agrégé et exposition nominale restent applicables. SA nul ou equity invalide **doit** interdire l’entrée.

**Paramètres variables** normal_cap_pct : 2,5 ; exceptional_rate_pct : 2 ; exceptional_cap_pct : 3 ; SA : 0,25 / 0,5 / 1 / 1,5 ; order : taux puis SA puis plafond ; exceptional_gate : MM-009.

**Timeframe et évaluation** Préentrée ; réservation atomique du budget.

**Source et statut** Décision PE-02 ARCH MOM US 001 chapitres 11 et 12 ; remplace la règle absolue antérieure des 2,5 %. \| V

**Vérification** START 1 % × SA 0,25 donne 0,25 % ; DD1 0,5 % × SA 1,5 donne 0,75 % ; exception qualifiée 2 % × SA 1,5 donne 3 %, avant plafonds nominaux.

# 6 Exigences Money Management

## MM-006 Trois stops swing

**Hiérarchie** Money Management \> Dimensionnement \> Trois stops swing

**Description** Le système **doit** tester les quantités entières admissibles. Pour Q ≥ 3, il **doit** affecter q = partie entière de Q/3 à chacun des stops E − D/3 et E − 2D/3, et Q − 2q au stop final E − D, avec D = E − stop_final. Pour Q = 1 ou 2, il **doit** protéger toute la position au stop final. Le dimensionnement **doit** utiliser la somme réelle des risques et des coûts.

**Paramètres variables** quantity_step : action = 1 ; stop_fractions : \[1/3, 2/3, 1\] ; allocation : \[floor(Q/3), floor(Q/3), Q−2floor(Q/3)\] ; fallback_if_Q_lt_3 : stop final unique.

**Timeframe et évaluation** Préentrée avec E égal au prix limite maximal autorisé ; contrôle aux prix moyens réellement exécutés.

**Source et statut** Répartition utilisateur confirmée ; contrôle au prix limite maximal selon ARCH MOM US 001 chapitre 12. \| V

**Vérification** Dimensionnement isolé, hors coûts et plafonds nominaux : E = 100, stop final = 97, budget = 100 ; Q = 49 se répartit \[16,16,17\] et risque 99 USD.

## MM-007 Quantités et coûts

**Hiérarchie** Money Management \> Dimensionnement \> Quantités et coûts

**Description** Le système **doit** retenir la plus grande quantité entière satisfaisant risque, coûts, cash mobilisable et exposition, selon MM-006. Un POSITION **doit** utiliser un seul stop. Un repli technique du SWING vers un stop final unique **doit** faire l’objet d’un dimensionnement sur la distance complète et d’un profil distinct rebacktesté ; il ne **doit** jamais conserver la quantité calculée pour trois stops si le risque augmente au-delà du budget. Une protection non conforme après fill **doit** déclencher EXE-001.

**Paramètres variables** fractional_shares : faux ; leverage : 1 ; min_qty : 1 action ; swing_three_stops_min_qty : 3 ; quantity_step : 1 ; cost_gate : EXE-004 ; technical_fallback_profile : distinct.

**Timeframe et évaluation** Préordre puis à chaque exécution partielle.

**Source et statut** S2 p 2 ; complément automatisation. \| P

**Vérification** Deux actions autorisées sont protégées par un stop final unique. Si une seule action excède encore le budget, aucune entrée n’est créée.

# 6 Exigences Money Management

## MM-008 Résultats et compteurs

**Hiérarchie** Money Management \> Progressive exposure \> Résultats et compteurs

**Description** Le système **doit** évaluer un trade après clôture complète et rapprochement. Il **doit** calculer r = PnL réalisé net du trade / R_monétaire initial figé strictement positif. Il ne **doit** pas compter les ventes partielles comme des trades distincts ni inclure apports retraits dividendes ou change de trésorerie dans une série. La dette de pertes **doit** devenir max(0, dette précédente − r). Le cumul de récupération DD **doit** additionner les r depuis l’entrée du niveau. À START, un r positif **doit** incrémenter la série gagnante et son cumul ; un r nul ou négatif **doit** les remettre à zéro. Un résultat positif ou nul **doit** remettre les pertes consécutives à zéro.

**Paramètres variables** result_basis : trade entièrement clos ; result_net : commissions et coûts réalisés inclus ; R_basis : MM-006 et TG-001 ; loss_debt_floor : 0 ; flat_result_breaks_wins : vrai ; late_fee_policy : rejeu état futur sans effacer décisions passées.

**Timeframe et évaluation** À chaque clôture et correction comptable rapprochée ; événements d’un même lot ordonnés par trade_id stable.

**Source et statut** ARCH MOM US 001 chapitres 10 et 11 ; définition retenue v1.0. \| V

**Vérification** +3R puis +2R puis −0,2R donnent cumul gagnant zéro et dette de pertes 0,2R ; une vente partielle positive seule ne crée aucune victoire.

## MM-009 Permission exceptionnelle

**Hiérarchie** Money Management \> Progressive exposure \> Permission exceptionnelle

**Description** Le système **doit** créer une seule permission à START après au moins sept trades gagnants nets consécutifs, cumulant au moins 19,8 R et provenant d’au moins cinq séances d’entrée distinctes. Il **doit** autoriser son usage seulement avec SA = 1,5, drawdown du portefeuille corrigé des flux ≤ 2 %, aucun autre trade Risky, aucun autre ordre d’entrée et données cohérentes. Il **doit** réserver la permission atomiquement et la consommer au premier fill, puis remettre la série à zéro. Une perte ou un résultat nul **doit** annuler la permission non consommée. Elle **doit** expirer à la clôture de la deuxième séance suivant l’acquisition et remettre alors la série à zéro. Après perte du trade exceptionnel, le niveau **doit** devenir au minimum DD1. Un lot de clôtures contenant r ≤ 0 ne **doit** créer aucune permission.

**Paramètres variables** exceptional_enabled : vrai en recherche de référence, faux au pilote réel ; min_wins : 7 ; min_cumulative_R : 19,8 ; min_entry_sessions : 5 ; required_SA : 1,5 ; max_drawdown_pct : 2 ; rate_pct : 2 avant SA ; cap_pct : 3 après SA ; expiry_sessions : 2.

**Timeframe et évaluation** À clôture pour acquisition ; avant réservation puis envoi pour usage ; à chaque fill ou évolution des conditions pour consommation et annulation du solde.

**Source et statut** Demande de récurrence utilisateur ; décision PE-02 ARCH MOM US 001 chapitre 11 retenue en v1.0. \| V

**Vérification** Six gains et 22R ne suffisent pas ; sept gains totalisant 21R sur cinq séances peuvent créer une permission ; un fill partiel la consomme une seule fois ; après perte exceptionnelle : DD1 au minimum.

# 7 Exigences relatives aux expositions

## EXP-001 Risky trades

**Hiérarchie** Règle d’exposition \> Portefeuille \> Risky trades

**Description** Le système **doit** limiter à deux les trades risqués simultanés, ordres d’entrée réservés inclus. Il **doit** considérer le trade comme risqué tant qu’une tranche détenue a un stop sous son entrée ou aucune protection confirmée. Le trade exceptionnel MM-009 **doit** être le seul trade Risky et ne **doit** être réservé en présence d’aucun autre ordre d’entrée.

**Paramètres variables** max_risky_trades : 2 ; max_risky_exceptional : 1 ; free_definition : tous les stops confirmés au moins à l’entrée ; free_gap_risk : toujours présent.

**Timeframe et évaluation** Avant ordre et après chaque événement de position ou de stop.

**Source et statut** S1 Hard rule 1 ; S2 p 3 ; définition multi-tranches formalisée en v1.0. \| P

**Vérification** Deux stops à BE et un stop sous E occupent encore un slot risqué.

## EXP-002 Nouvelles positions

**Hiérarchie** Règle d’exposition \> Portefeuille \> Nouvelles positions

**Description** Le système **doit** limiter à trois les nouvelles positions ouvertes par séance. Il **doit** compter un trade dès sa première exécution ; les exécutions partielles ne comptent qu’une fois. Une réentrée après clôture **doit** compter comme un nouveau trade.

**Paramètres variables** max_new_positions_day : entier = 3 ; pyramiding : bool = faux ; one_trade_per_symbol : bool = vrai.

**Timeframe et évaluation** Séance New York ; compteur remis à zéro au début de séance.

**Source et statut** S1 Hard rule 2 ; S2 p 3 ; modalités formalisées en v1.0. \| P

**Vérification** Une réentrée après deux autres ouvertures atteint le plafond de trois.

## EXP-003 Macroéconomie

**Hiérarchie** Règle d’exposition \> Événements \> Macroéconomie

**Description** Le système **doit** interdire toute nouvelle entrée pendant la séance précédant un événement macro majeur connu. Il **doit** rechercher FOMC FED, CPI, PCE et Jackson Hole dans un calendrier horodaté. Il **doit** bloquer les nouvelles entrées si ce calendrier est indisponible.

**Paramètres variables** macro_events : FOMC FED, CPI, PCE, Jackson Hole ; macro_blackout : séance précédente ; block_event_day : faux dans la référence v1.0 ; calendrier disponible et historisé obligatoire.

**Timeframe et évaluation** Préentrée ; séance précédente au sens calendrier de marché.

**Source et statut** S1 Hard rule 3 ; S2 p 3. \| P

**Vérification** Un événement lundi bloque la séance du vendredi précédent.

# 7 Exigences relatives aux expositions

## EXP-004 Earnings avant entrée

**Hiérarchie** Règle d’exposition \> Événements \> Earnings avant entrée

**Description** Le système **doit** interdire une nouvelle entrée si une annonce de résultats est prévue dans l’horizon d’exclusion, jour courant inclus. Il **doit** utiliser uniquement la date connue à cet instant et bloquer l’entrée si l’échéance est inconnue pour une action.

**Paramètres variables** earnings_blackout : jours calendaires = 3 ; boundary : intervalle fermé \[maintenant, maintenant + 3 jours\] ; ETFs : non applicable.

**Timeframe et évaluation** Préentrée ; heure d’annonce si disponible.

**Source et statut** S1 Hard rule 4 ; S2 p 4 ; unité jours formalisée en v1.0. \| P

**Vérification** Une annonce dans 48 heures bloque l’entrée ; une révision future reste inconnue.

## EXP-005 Earnings en portefeuille

**Hiérarchie** Règle d’exposition \> Événements \> Earnings en portefeuille

**Description** Le système **doit** clôturer la position avant l’annonce si le gain latent en pourcentage est inférieur à 3 × ADR_pct. Il **doit** conserver l’éligibilité au maintien à l’égalité. Il **doit** programmer la vérification avant la dernière fenêtre de cotation précédant l’annonce.

**Paramètres variables** earnings_cushion_adr : ratio = 3 ; review_before_close : minutes = 15 ; adr_reference : ADR de D−1 ; heure inconnue : traiter comme avant ouverture.

**Timeframe et évaluation** Intraday avant annonce ; avant clôture D−1 pour annonce avant ouverture D.

**Source et statut** S1 Hard rule 5 ; S2 p 4. \| P

**Vérification** ADR = 4 % et gain = 11 % imposent la sortie ; gain = 12 % permet le maintien.

## EXP-006 Exposition nominale

**Hiérarchie** Règle d’exposition \> Portefeuille \> Exposition nominale

**Description** Le système **doit** plafonner l’exposition totale et par titre, y compris les Free trades, ainsi que le risque au stop agrégé. Il **doit** réserver les espèces mobilisables et les ressources des ordres en attente. Il ne **doit** pas confondre risque au stop, montant investi et risque de gap. Une hausse de budget, même exceptionnelle, ne **doit** pas relever ces plafonds ni autoriser le levier.

**Paramètres variables** gross_exposure_max : 100 % equity ; symbol_exposure_max : 20 % equity ; aggregate_stop_risk_max : 3 % equity ; sector_cap_enabled : faux ; cash_basis : disponible selon compte ; réservations incluses.

**Timeframe et évaluation** Avant ordre ; mark-to-market à chaque événement disponible.

**Source et statut** S1 Free trades ; plafonds retenus ARCH MOM US 001 chapitre 12. \| V

**Vérification** Equity 10 000, E 50, D 2,40 et Q 40 donnent tranches 13 13 14 et risque brut 64,80 USD ; un budget exceptionnel de 300 USD ne permet pas de dépasser 20 % du capital par titre.

# 8 Exigences Critères techniques

## TEC-001 HH et HL

**Hiérarchie** Critère Technique \> Tendance Haussière \> Structure de prix \> HH et HL

**Description** L’action **peut** recevoir un bonus si les deux derniers sommets pivots confirmés et les deux derniers creux pivots confirmés sont croissants. L’absence de cette structure ne **doit** pas rejeter le titre. Un pivot ne **doit** devenir utilisable qu’après clôture de ses bougies de confirmation à droite.

**Paramètres variables** pivot_left : bougies = 2 ; pivot_right : bougies = 2 ; structure_window : séances = 60 ; égalité : non croissante ; plateau : non pivot.

**Timeframe et évaluation** 1D clos à D−1 ; pivots hauts sur High et bas sur Low.

**Source et statut** S1 Tendance haussière ; quantification formalisée en v1.0. \| P

**Vérification** Un titre sans structure confirmée reste éligible sans bonus ; un pivot non confirmé demeure indisponible au moteur.

## TEC-002 Prix

**Hiérarchie** Critère Technique \> Tendance Haussière \> Moyennes Mobiles \> Prix

**Description** L’action **doit** avoir sa clôture au-dessus de chacune des MM20, MM50 et MM200. Elle **peut** recevoir un bonus si elle clôture également au-dessus de la MM10. Une moyenne indisponible ne **doit** pas être remplacée par zéro.

**Paramètres variables** ma_type : enum = SMA ; ma_periods : séances = \[20,50,200\] ; optional_ma : séances = 10 ; price_comparison : strictement supérieur.

**Timeframe et évaluation** 1D ; dernière séance close.

**Source et statut** S1 Moyennes mobiles ; SMA formalisée en v1.0. \| P

**Vérification** Prix égal à MM50 rejette le titre ; prix sous MM10 seul ne le rejette pas.

## TEC-003 Alignement

**Hiérarchie** Critère Technique \> Tendance Haussière \> Moyennes Mobiles \> Alignement

**Description** L’action **doit** présenter MM20 \> MM50 \> MM200. Elle **peut** recevoir un bonus si chacune de ces moyennes est orientée à la hausse sur la fenêtre de pente. Une pente négative ne **doit** pas invalider l’alignement obligatoire. Les comparaisons **doivent** utiliser la même clôture.

**Paramètres variables** slope_window : séances = 5 ; slope_min : % = 0 ; slope_formula : MM(t) / MM(t−5) − 1.

**Timeframe et évaluation** 1D ; D−1 et cinq séances antérieures.

**Source et statut** S1 Alignement et orientation ; fenêtre formalisée en v1.0. \| P

**Vérification** Alignement valide et MM200 en baisse : titre admissible, sans bonus de pente.

# 8 Exigences Critères techniques

## TEC-004 Niveau

**Hiérarchie** Critère Technique \> Tendance Haussière \> RSI \> Niveau

**Description** L’action **doit** présenter un RSI supérieur ou égal au seuil configuré. Le système **doit** utiliser le RSI de Wilder, initialisé sur la période spécifiée ; en l’absence de pertes et de gains, il **doit** attribuer la valeur neutre 50.

**Paramètres variables** rsi_period : séances = 14 ; rsi_min : points = 50 ; gains sans pertes : RSI = 100 ; pertes sans gains : RSI = 0.

**Timeframe et évaluation** 1D clos à D−1.

**Source et statut** S1 RSI ; définition Wilder formalisée en v1.0 ; E2. \| P

**Vérification** RSI = 50 satisfait le critère ; RSI = 49,9 échoue.

## TEC-005 Divergence

**Hiérarchie** Critère Technique \> Tendance Haussière \> RSI \> Divergence

**Description** L’action ne **doit** pas présenter de divergence baissière active si le filtre est activé. Le système **doit** détecter un prix High plus haut et un RSI plus bas entre deux sommets prix confirmés ; il **doit** expirer la divergence après le délai configuré.

**Paramètres variables** divergence_enabled : bool = vrai ; price_delta_min : % = 0 ; rsi_delta_min : points = 3 ; divergence_age_max : séances = 10 ; pivots : TEC-001.

**Timeframe et évaluation** 1D ; RSI échantillonné aux dates des pivots confirmés.

**Source et statut** S1 Absence de divergence ; détection formalisée en v1.0. \| P

**Vérification** Une divergence non confirmée à droite ne bloque pas rétroactivement l’entrée.

## TEC-006 Configurations haussières

**Hiérarchie** Critère Technique \> Tendance Haussière \> Bougies \> Configurations haussières

**Description** L’action **peut** recevoir un bonus si une bougie haussière récente est un marubozu, un avalement ou une impulsion. Le système **doit** les définir par leurs corps et mèches ; il ne **doit** pas rendre ce bonus obligatoire dans le profil initial.

**Paramètres variables** lookback : séances = 5 ; marubozu_body_range_min : ratio = 0,8 ; impulse_body_atr_min : ratio = 1 ; engulfing : corps courant couvre le corps baissier précédent.

**Timeframe et évaluation** 1D ; bougies closes uniquement ; High = Low exclu.

**Source et statut** S1 Bougies haussières ; statut bonus formalisé en v1.0. \| P

**Vérification** L’absence de marubozu n’invalide pas un setup satisfaisant les filtres obligatoires.

# 8 Exigences Critères techniques

## TEC-007 Participation

**Hiérarchie** Critère Technique \> Tendance Haussière \> Volume \> Participation

**Description** L’action **doit** présenter une participation supérieure pendant la progression avant consolidation : le volume moyen des séances haussières **doit** excéder celui des séances baissières sur la fenêtre d’impulsion. Le système **doit** déclarer le critère inconnu si un groupe est vide.

**Paramètres variables** impulse_window : séances = 20 avant la consolidation ; up_definition : Close \> Open ; down_definition : Close \< Open ; up_down_volume_min : ratio = 1,2.

**Timeframe et évaluation** 1D ; fenêtre antérieure à la base, distincte de celle-ci.

**Source et statut** S1 Volume en phases haussières ; métrique formalisée en v1.0. \| P

**Vérification** Volume haussier moyen 1,3 M et baissier 1 M satisfont le seuil configuré.

## CON-001 Base

**Hiérarchie** Critère Technique \> Consolidation \> Structure de prix \> Base

**Description** L’action **doit** présenter une base quotidienne à amplitude limitée après une impulsion. Le système **doit** rechercher les fenêtres de longueur autorisée terminant à D−1 ; il **doit** retenir la plus longue fenêtre admissible et figer ses bornes pour la séance suivante.

**Paramètres variables** base_lengths : séances = 5 à 20 ; base_range_max : % = 15 ; impulse_return_min : % = 15 sur 20 séances précédentes ; amplitude : 100 × (max High / min Low − 1).

**Timeframe et évaluation** 1D ; borne haute = max High de la base ; borne basse = min Low.

**Source et statut** S1 Consolidation ; définition formalisée en v1.0. \| P

**Vérification** Une base construite avec le High du jour d’entrée constitue une fuite de données.

## CON-002 Contraction

**Hiérarchie** Critère Technique \> Consolidation \> Volatilité et corps \> Contraction

**Description** L’action **peut** recevoir un bonus si les moyennes d’amplitude High−Low et de corps abs(Close−Open) des cinq dernières séances sont chacune au plus égales à 0,75 fois leurs moyennes des vingt séances précédentes. L’absence de contraction ne **doit** pas rejeter le titre.

**Paramètres variables** contraction_recent : séances = 5 ; contraction_ref : séances = 20 ; range_ratio_max : ratio = 0,75 ; body_ratio_max : ratio = 0,75 ; corps : abs(Close − Open).

**Timeframe et évaluation** 1D clos à D−1 ; référence non chevauchante ; dénominateur nul = inconnu.

**Source et statut** S1 Contraction prix volatilité ; ratios formalisés en v1.0. \| P

**Vérification** Contraction d’amplitude seule : titre admissible, sans bonus complet de contraction.

# 8 Exigences Critères techniques

## CON-003 Assèchement

**Hiérarchie** Critère Technique \> Consolidation \> Volume \> Assèchement

**Description** L’action **peut** recevoir un bonus si le volume moyen des cinq dernières séances de base est au plus égal à 0,70 fois celui des vingt séances précédentes. Le système **doit** calculer ce ratio sans en faire un filtre éliminatoire.

**Paramètres variables** volume_recent : séances = 5 ; volume_ref : séances = 20 ; volume_contraction_max : ratio = 0,70.

**Timeframe et évaluation** 1D ; données closes ; aucune normalisation par le volume futur.

**Source et statut** S1 Baisse des volumes ; seuil formalisé en v1.0. \| P

**Vérification** Ratio 0,70 : bonus ; ratio 0,71 : titre admissible sans ce bonus.

## CON-004 États

**Hiérarchie** Critère Technique \> Sélection \> Watchlists \> États

**Description** Le système **doit** classer chaque titre en REJETÉ, INTERMÉDIAIRE, ACTIONNABLE ou DÉTENU. Il **doit** exiger tous les filtres structurels obligatoires pour ACTIONNABLE ; les critères intraday **doivent** rester à vérifier à l’entrée. Il **doit** conserver les motifs de chaque transition.

**Paramètres variables** refresh_daily : bool = vrai ; expiry : séance suivante pour la validation technique ; tags : EP Catalyst, scan source, secteur.

**Timeframe et évaluation** Après clôture puis contrôle de fraîcheur avant chaque entrée.

**Source et statut** S1 Organisation et review des WL ; automatisation formalisée en v1.0. \| P

**Vérification** Un candidat ACTIONNABLE sans RVOL suffisant ne produit pas d’achat.

## BON-001 Support et résistance

**Hiérarchie** Critère Technique \> Bonus \> Support et résistance

**Description** L’action **peut** recevoir un bonus si elle franchit une résistance majeure et une pénalité si une résistance confirmée est proche au-dessus de l’entrée. Le système **doit** construire ces niveaux à partir de pivots confirmés ; le bonus ne **doit** pas contourner un filtre obligatoire.

**Paramètres variables** resistance_lookback : séances = 126 ; cluster_tolerance : ATR = 0,5 ; resistance_min_touches : entier = 2 ; clearance_min : R_prix = 2.

**Timeframe et évaluation** 1D pour les niveaux ; comparaison au prix d’entrée.

**Source et statut** S1 Bonus support résistance ; définition formalisée en v1.0. \| P

**Vérification** Une résistance future non encore confirmée n’est pas utilisée.

# 8 Exigences Critères techniques

## BON-002 Chiffres ronds et moyennes

**Hiérarchie** Critère Technique \> Bonus \> Chiffres ronds et moyennes

**Description** L’action **peut** recevoir un bonus pour une cassure de chiffre rond ou des rebonds répétés sur MM20 MM50. Le système **doit** utiliser une grille de pas par zone de prix et compter uniquement les rebonds confirmés, sans interprétation visuelle.

**Paramètres variables** round_grid : USD = 5 si prix \< 100, 10 sinon ; proximity : ATR = 0,25 ; bounce_touches_min : entier = 2 ; bounce_confirm : clôture suivante au-dessus de la MM.

**Timeframe et évaluation** 1D ; historique clos de 63 séances.

**Source et statut** S1 Bonus chiffres ronds rebonds ; définitions formalisées en v1.0. \| P

**Vérification** Un simple contact sans confirmation suivante n’est pas un rebond confirmé.

## BON-003 Trendline et instabilité

**Hiérarchie** Critère Technique \> Bonus \> Trendline et instabilité

**Description** L’action **peut** recevoir une pénalité de fragilité sur cassure d’une trendline reliant les deux derniers creux confirmés, ou d’instabilité si les grandes mèches sont trop fréquentes. Le système **doit** conserver les valeurs brutes et limiter ce module au classement initial.

**Paramètres variables** choppy_window : séances = 84 ; wick_range_min : ratio = 0,60 ; choppy_frequency_min : ratio = 0,50 ; trendline_break : clôture sous ligne ; enabled : bool = vrai.

**Timeframe et évaluation** 1D clos à D−1 ; range nul exclu du ratio.

**Source et statut** S1 Bonus trendline action choppy ; métriques formalisées en v1.0. \| P

**Vérification** Le module ne transforme pas une action techniquement invalide en action achetable.

## ENT-001 Définition

**Hiérarchie** Critère Technique \> Timing \> RVOL \> Définition

**Description** Le système **doit** calculer RVOL_jour comme le volume cumulé de séance disponible divisé par le volume journalier moyen des séances antérieures. Il ne **doit** pas remplacer ce ratio par un RVOL normalisé à la même heure en conservant les mêmes seuils.

**Paramètres variables** rvol_average_period : séances = 20 ; include_premarket_volume : bool = faux ; seuils exprimés en ratio, 20 % = 0,20.

**Timeframe et évaluation** Intraday ; volume 1 minute clos ou transactions déjà reçues.

**Source et statut** S2 p 9 ; période et périmètre formalisés en v1.0. \| P

**Vérification** 200 000 titres cumulés pour une moyenne de 1 M donnent RVOL_jour = 20 %.

# 8 Exigences Critères techniques

## ENT-002 Seuils

**Hiérarchie** Critère Technique \> Timing \> RVOL \> Seuils

**Description** L’action **doit** présenter RVOL_jour \> 0,20 avant dix minutes, \> 0,40 de dix à moins de trente minutes et \> 0,60 ensuite, uniquement si sa capitalisation connue est inférieure à 10 milliards USD. À 10 milliards ou plus, ce filtre ne **doit** pas s’appliquer.

**Paramètres variables** rvol_cap_limit : USD = 10 Md ; rvol_time_edges : minutes = \[10,30\] ; rvol_thresholds : ratios = \[0,20 ; 0,40 ; 0,60\] ; capitalisation absente : filtre appliqué.

**Timeframe et évaluation** Préentrée ; temps depuis ouverture, frontière exacte 10 et 30 minutes.

**Source et statut** S1 Timing ; S2 p 9 ; frontières formalisées en v1.0. \| S

**Vérification** À dix minutes et pour 5 Md USD, 40 % échoue au signe strict \>.

## ENT-003 Distance à ATR

**Hiérarchie** Critère Technique \> Timing \> Potentiel \> Distance à ATR

**Description** L’action **doit** présenter un ratio (entrée estimée − stop_final) / ATR_D−1 inférieur ou égal à 0,60. Le système **doit** rejeter toute distance nulle ou négative. La décision utilisateur tranche l’écart entre le Word source et le PDF sans réécrire rétroactivement ces sources.

**Paramètres variables** distance_atr_max : 0,60 ; atr_period : séances = 14 ; atr_smoothing : Wilder ; operator : \<= ; règle confirmée.

**Timeframe et évaluation** Préentrée ; ATR quotidien clos, stop et prix disponibles au même instant.

**Source et statut** Décision utilisateur en v0.2 ; S2 p 10. S1 original indiquait \> 60 % et reste une source historique divergente. \| V

**Vérification** Distance 0,60 ATR passe ; distance 0,61 ATR échoue.

## ENT-004 VWAP

**Hiérarchie** Critère Technique \> Timing \> VWAP

**Description** L’action **doit** présenter un prix strictement supérieur au VWAP de séance au moment du signal. Le système **doit** calculer le VWAP uniquement avec les transactions ou bougies disponibles et déclarer toute approximation utilisée.

**Paramètres variables** vwap_required : vrai ; vwap_bar_proxy : (High + Low + Close) / 3 pondéré par volume ; session_reset : ouverture normale ; volume nul : inconnu.

**Timeframe et évaluation** 5 min pour contrôle ; calcul causal sur transactions ou 1 min.

**Source et statut** Décision utilisateur v0.2, registre A02 : activé par défaut ; S2 p 11. \| V

**Vérification** Avec filtre activé, prix égal au VWAP ne permet pas l’entrée.

# 8 Exigences Critères techniques

## ENT-005 Avec gap

**Hiérarchie** Critère Technique \> Entrée \> Opening range \> Avec gap

**Description** Le système **doit** attendre la clôture de la première bougie de cinq minutes avant d’armer le scénario opening range avec gap. Il **doit** déclencher l’entrée au franchissement du High de cette bougie augmenté du tampon, au-dessus du pivot quotidien de base et sous réserve des autres contrôles.

**Paramètres variables** gap_min : % = 0 ; gap_operator : \> ; entry_buffer : ticks = 1 ; gap_reference : ouverture / clôture précédente − 1 ; first_bar : cinq minutes depuis ouverture.

**Timeframe et évaluation** 5 min pour le niveau ; 1 min ou transactions pour le franchissement.

**Source et statut** S1 Entrées ; S2 p 8 ; tampon formalisé en v1.0. \| P

**Vérification** Le High final de 09 h 30 à 09 h 35 ne déclenche jamais un ordre à 09 h 32.

## ENT-006 Sans gap

**Hiérarchie** Critère Technique \> Entrée \> Opening range \> Sans gap

**Description** Le système **doit** traiter une cassure apparue pendant les cinq premières minutes sans gap comme un scénario d’opening range, avec entrée au plus tôt après clôture de cette première bougie et au-dessus du pivot quotidien. Il ne **doit** pas utiliser rétroactivement son High définitif pendant sa formation.

**Paramètres variables** no_gap : ouverture \<= clôture précédente ; negative_gap_allowed : bool = faux ; entry_buffer : ticks = 1 ; negative_gap_allowed activé : module séparé.

**Timeframe et évaluation** 5 min ; déclenchement causal après 09 h 35.

**Source et statut** Décision utilisateur v0.2 : OR après cinq minutes ; stop LOD selon ENT-008 ; S2 p 8 pour la règle d’entrée. \| V

**Vérification** Une cassure de base à 09 h 33 ne suffit pas à exécuter le futur High de l’OR.

# 8 Exigences Critères techniques

## ENT-007 Après cinq minutes

**Hiérarchie** Critère Technique \> Entrée \> Consolidation \> Après cinq minutes

**Description** Le système **doit** armer une entrée après les cinq premières minutes au franchissement du pivot quotidien de consolidation figé à D−1. Il **doit** acheter uniquement sur un nouveau franchissement observé et ne pas poursuivre automatiquement un prix déjà au-dessus du niveau lors de l’activation.

**Paramètres variables** pivot : High maximal de CON-001 ; entry_buffer : ticks = 1 ; catch_up_entry : bool = faux ; priority_same_symbol : OR avant base ; une seule entrée.

**Timeframe et évaluation** 5 min pour le setup d’entrée ; 1 min ou transactions pour le franchissement.

**Source et statut** S1 Entrée directe ; S2 p 8 ; arbitrage de pivot formalisé en v1.0. \| P

**Vérification** Un prix déjà au-dessus du pivot au premier contrôle ne crée pas un fill fictif au pivot.

## ENT-008 Référence

**Hiérarchie** Critère Technique \> Entrée \> Stop initial \> Référence

**Description** Le système **doit** figer le stop final au plus bas de séance normale connu au signal, diminué du tampon, dans tous les scénarios d’entrée. Il ne **doit** pas substituer le Low de l’opening range au LOD courant. Après entrée, il ne **doit** jamais abaisser le stop final.

**Paramètres variables** initial_stop_mode : LOD courant pour tous les scénarios ; or_stop_variant : désactivée ; stop_buffer : tick = 1 ; include_premarket_low : faux.

**Timeframe et évaluation** Intraday causal ; stop figé lors de l’entrée, puis uniquement relevé.

**Source et statut** Décision utilisateur v0.2 : LOD partout ; S1. \| V

**Vérification** Un nouveau plus bas formé après le signal ne modifie pas le risque initial à la baisse.

# 9 Exigences Momentum

## MOM-001 Ligne RS

**Hiérarchie** Momentum \> Force Relative \> Ligne RS

**Description** L’action **doit** présenter une ligne RS en progression sur au moins un mois, au-dessus de sa MM50 ascendante. Le système **doit** définir RS comme le rapport de la clôture du titre à celle du benchmark, et ne **doit** pas le confondre avec le RSI.

**Paramètres variables** rs_benchmark : symbole = SPY ; rs_progress_window : séances = 21 ; rs_ma : séances = 50 ; rs_slope_window : séances = 5.

**Timeframe et évaluation** 1D ; séries alignées sur les mêmes séances closes.

**Source et statut** S1 RS ; formule et benchmark formalisés en v1.0. \| P

**Vérification** Une hausse absolue avec baisse du ratio au SPY échoue au critère de progression.

## MOM-002 Rating

**Hiérarchie** Momentum \> Force Relative \> Rating

**Description** L’action **doit** présenter un rating de momentum strictement supérieur à 85 ; elle **peut** recevoir un bonus au-dessus de 90. Le système **doit** utiliser un percentile interne versionné si le rating historique du fournisseur n’est pas disponible, sans le présenter comme identique.

**Paramètres variables** rating_min : points = 85 ; rating_bonus : points = 90 ; momentum_windows : séances = \[21,63,126\] ; score_brut : moyenne simple des trois rendements.

**Timeframe et évaluation** 1D ; univers historique éligible ; actions et ETF classés séparément.

**Source et statut** S1 RS Rating et MOM 1 3 6 ; proxy formalisé en v1.0. \| P

**Vérification** Rating = 85 échoue ; rating = 86 passe ; l’étiquette de fournisseur reste distincte.

## MOM-003 ADR

**Hiérarchie** Momentum \> Volatilité \> ADR

**Description** L’action **doit** présenter un ADR_pct supérieur ou égal à 4 %. Le système **doit** calculer ADR_pct comme la moyenne des amplitudes quotidiennes 100 × (High / Low − 1), sur les séances closes de la période.

**Paramètres variables** adr_period : séances = 20 ; adr_min : % = 4 ; low_zero_policy : invalide ; ETF : même filtre initialement.

**Timeframe et évaluation** 1D clos à D−1 ; aucune amplitude complète du jour courant.

**Source et statut** S1 ADR ; formule et période formalisées en v1.0. \| P

**Vérification** ADR = 4 % passe ; l’amplitude future du jour n’entre pas dans le calcul.

# 9 Exigences Momentum

## MOM-004 Distance à MM50

**Hiérarchie** Momentum \> Extension \> Distance à MM50

**Description** L’action **doit** présenter X50 = (clôture − SMA50) / ATR14 strictement supérieur à 5. Le système **doit** appliquer ce filtre obligatoire sur la dernière séance close. Le seuil reste paramétrable ; un exemple de calcul à 3 ATR ne **doit** pas être interprété comme un seuil de sélection de 3.

**Paramètres variables** x50_filter_enabled : vrai ; x50_operator : \> ; x50_threshold : 5 ; ma_period : 50 ; ma_type : SMA ; atr_period : 14, Wilder.

**Timeframe et évaluation** 1D pour la sélection ; intraday pour les prises de profit TG-005.

**Source et statut** Décision utilisateur v0.2, A07 : formule distance à MM50 / ATR et caractère obligatoire ; seuil source \> 5 conservé. \| V

**Vérification** Prix 110, MM50 100 et ATR 2 donnent X50 = 5, sans satisfaire \> 5.

## MOM-005 Scans de candidats

**Hiérarchie** Momentum \> Détection \> Scans de candidats

**Description** Le système **peut** alimenter les candidats par union de scans momentum, nouveaux plus hauts, catalyseurs et gaps. Il **doit** appliquer ensuite tous les filtres obligatoires ; un résultat de scan ne **doit** jamais constituer seul une autorisation d’achat.

**Paramètres variables** ret_thresholds : % sur \[126,63,21,5\] séances = \[100,70,30,20\] ; scan_logic : OU ; high52_window : séances = 252 ; ema5_distance_max : % = 5, bonus.

**Timeframe et évaluation** 1W au week-end ; 1D après clôture ; prémarket avant ouverture.

**Source et statut** S1 Screeners ; équivalents internes formalisés en v1.0. \| P

**Vérification** Un titre gagnant 100 % sur six mois reste rejeté si son RSI obligatoire échoue.

# 10 Exigences Qualité et Croissance

## FON-001 Disponibilité temporelle

**Hiérarchie** Qualité et Croissance \> Fondamentaux \> Disponibilité temporelle

**Description** Le système **doit** calculer Quality et Growth uniquement à partir de publications accessibles à l’instant de décision. Il **doit** conserver période comptable, date de publication, heure de disponibilité, version et source ; il ne **doit** pas utiliser des chiffres retraités publiés ultérieurement.

**Paramètres variables** max_fundamental_age : jours = 180 pour données intermédiaires, 550 pour annuelles ; publication_time_unknown : prochaine ouverture après la date publiée.

**Timeframe et évaluation** Mise à jour après publication ; dernier instantané connu à l’entrée.

**Source et statut** Demande utilisateur ; exigence de causalité ; E3. \| P

**Vérification** Des résultats publiés après clôture ne modifient pas le classement du matin.

## FON-002 Efficacité

**Hiérarchie** Qualité et Croissance \> Quality \> Operating strength \> Efficacité

**Description** Le système **doit** calculer le pilier Efficacité à partir du ROA, résultat net TTM divisé par la moyenne des actifs à la fin du trimestre courant et du même trimestre un an auparavant. Il **doit** convertir la métrique en percentile sectoriel historique.

**Paramètres variables** quality_efficiency_metric : ROA ; direction : croissante ; peer_min : sociétés = 20 ; actifs moyens strictement positifs.

**Timeframe et évaluation** Fondamentaux trimestriels ; quatre trimestres distincts pour le TTM.

**Source et statut** Demande utilisateur ; formule formalisée en v1.0, non score fournisseur. \| P

**Vérification** Un ROA plus élevé reçoit un percentile supérieur au sein du même groupe.

## FON-003 Rentabilité

**Hiérarchie** Qualité et Croissance \> Quality \> Operating strength \> Rentabilité

**Description** Le système **doit** calculer le pilier Rentabilité comme la moyenne des percentiles de marge opérationnelle et de marge de cash-flow opérationnel. Il **doit** diviser résultat opérationnel TTM et flux opérationnel TTM par le chiffre d’affaires TTM strictement positif.

**Paramètres variables** profitability_weights : ratios = \[0,5 ; 0,5\] ; métriques : EBIT/CA et CFO/CA ; direction : croissante ; couverture du pilier : 100 %.

**Timeframe et évaluation** Fondamentaux trimestriels disponibles ; TTM sans doublons.

**Source et statut** Demande utilisateur ; métriques formalisées en v1.0. \| P

**Vérification** Si CFO manque, le pilier vaut INCONNU et ne vaut pas zéro.

# 10 Exigences Qualité et Croissance

## FON-004 Résilience financière

**Hiérarchie** Qualité et Croissance \> Quality \> Operating strength \> Résilience financière

**Description** Le système **doit** calculer la Résilience comme la moyenne du percentile inverse dette financière brute / actifs et du percentile trésorerie et équivalents / actifs. Il **doit** distinguer dette financière et total des passifs ; les actifs **doivent** être positifs.

**Paramètres variables** resilience_weights : ratios = \[0,5 ; 0,5\] ; dette : court terme + long terme sans double compte ; trésorerie : définition comptable stable.

**Timeframe et évaluation** Dernier bilan publié ; même devise et périmètre.

**Source et statut** Demande utilisateur ; métriques formalisées en v1.0. \| P

**Vérification** Une dette rapportée aux actifs plus faible améliore le sous-score, toutes choses égales.

## FON-005 Agrégation

**Hiérarchie** Qualité et Croissance \> Quality \> Agrégation

**Description** Le système **doit** calculer Quality sur 100 comme la moyenne des trois piliers Efficacité, Rentabilité et Résilience. Il **doit** fournir un score inconnu si un pilier manque. Il **doit** enregistrer la couverture et ne pas présenter ce score interne comme un rating MSCI ou propriétaire.

**Paramètres variables** quality_weights : ratios = \[1/3,1/3,1/3\] ; quality_mode : classement, confirmé ; financials_policy : INCONNU dans le profil initial ; ETF : non applicable.

**Timeframe et évaluation** À chaque nouvelle publication exploitable ; instantané à l’entrée.

**Source et statut** Décision utilisateur U3 ; définition interne formalisée en v1.0 ; E4 contexte uniquement. \| P

**Vérification** Piliers 60, 75 et 90 donnent Quality = 75.

## FON-006 Revenu

**Hiérarchie** Qualité et Croissance \> Growth \> Revenu

**Description** Le système **doit** calculer le CAGR du chiffre d’affaires sur trois ans à partir de quatre exercices annuels disponibles et convertir ce taux en percentile sectoriel. Il **doit** utiliser des exercices comparables et marquer le calcul inconnu si les bornes ne sont pas positives.

**Paramètres variables** growth_years : entier = 3 ; CAGR : racine cubique de CA dernier / CA trois ans avant, moins 1 ; direction : croissante.

**Timeframe et évaluation** Annuel publié ; jamais année fiscale future ou consensus non horodaté.

**Source et statut** Demande utilisateur ; méthode formalisée en v1.0. \| P

**Vérification** CA passant de 100 à 133,1 sur trois ans donne 10 % de CAGR.

# 10 Exigences Qualité et Croissance

## FON-007 Net Profit Growth Consistent

**Hiérarchie** Qualité et Croissance \> Growth \> Net Profit Growth Consistent

**Description** Le système **doit** mesurer la régularité de croissance du résultat net par la part des trois variations annuelles strictement positives, avec bénéfice final de chaque variation positif. Il **doit** convertir cette part en score direct sur 100.

**Paramètres variables** profit_consistency_years : variations = 3 ; profit_consistency_score : 100 × nombre de variations satisfaites / 3 ; données requises : quatre résultats annuels.

**Timeframe et évaluation** Annuel publié ; résultat net attribuable aux actionnaires ordinaires.

**Source et statut** Demande utilisateur ; définition formalisée en v1.0. \| P

**Vérification** Résultats −10, −5, 2, 3 donnent deux périodes satisfaites et un score de 66,67.

## FON-008 EPS et Book Value par action

**Hiérarchie** Qualité et Croissance \> Growth \> EPS et Book Value par action

**Description** Le système **doit** calculer deux composantes de croissance sur trois ans : EPS dilué et valeur comptable par action ordinaire. Il **doit** produire zéro si une borne est nulle ou négative avec un historique complet, et INCONNU si l’historique manque.

**Paramètres variables** growth_years : entier = 3 ; BVPS : capitaux propres ordinaires / actions ordinaires en circulation ; bornes positives : CAGR puis percentile sectoriel ; splits : cohérence causale.

**Timeframe et évaluation** Annuel pour EPS ; bilan annuel pour BVPS.

**Source et statut** Demande utilisateur ; traitement des pertes formalisé en v1.0. \| P

**Vérification** Une jeune IPO sans quatre exercices reçoit INCONNU, pas un CAGR inventé.

## FON-009 Agrégation et classement

**Hiérarchie** Qualité et Croissance \> Growth \> Agrégation et classement

**Description** Le système **doit** calculer Growth comme la moyenne des composantes Revenu, Régularité du bénéfice, EPS et BVPS, ou INCONNU si l’une manque. Il **doit** classer les signaux techniques simultanés par moyenne de Quality et Growth, en substituant 50 à chaque score inconnu uniquement pour le classement et en affichant son indisponibilité.

**Paramètres variables** growth_weights : ratios = \[0,25 ; 0,25 ; 0,25 ; 0,25\] ; qg_weights : ratios = \[0,5 ; 0,5\] ; hard_fundamental_filter : bool = faux, confirmé.

**Timeframe et évaluation** Préentrée ; groupes de signaux simultanés disponibles, sans attendre de signaux futurs.

**Source et statut** Décision utilisateur U3 ; agrégation formalisée en v1.0. \| V

**Vérification** Un mauvais score ne rejette pas un setup valide ; Q inconnu et G = 70 classent à 60.

# 11 Exigences Trade Management

## TG-001 Référentiel du trade

**Hiérarchie** Trade Management \> Commun \> Référentiel du trade

**Description** Le système **doit** figer R_prix = prix moyen exécuté − stop_final_initial et R_monétaire initial égal au risque réel des tranches plus coûts initiaux estimés. J1 **doit** être la séance du premier fill et BE le prix moyen d’entrée brut. Toute vente de 30 % **doit** utiliser la quantité détenue avant son événement. Les ventes de 50 % POSITION gardent leur base initiale. Le résultat r de progressive exposure **doit** utiliser MM-008, sans assimiler 3 R_prix à 3 R_monétaires.

**Paramètres variables** R_price_basis : distance au stop final ; R_monetary_basis : somme réelle des risques plus coûts estimés, figée à la fin des fills d’entrée ; entry_day : J1 ; BE_cost_adjusted : faux.

**Timeframe et évaluation** Au premier fill puis consolidation des fills d’une même intention d’entrée.

**Source et statut** S2 p 1 et 12 ; conventions formalisées en v1.0. \| P

**Vérification** Pour E = 100 et stop_final = 97, 1 R_prix correspond à un prix de 103.

## TG-002 Sécurisation

**Hiérarchie** Trade Management \> Swing \> J1 à J3 \> Sécurisation

**Description** Pendant J1 à J3, le système **doit** remonter à BE les deux stops proches encore actifs à E + 1 R_prix et tous les stops restants à E + 2 R_prix. En mode stop unique, il ne **doit** rien modifier à 1R et **doit** remonter ce stop à BE à 2R. Il ne **doit** jamais abaisser un stop existant.

**Paramètres variables** swing_be_first : R_prix = 1 ; swing_be_all : R_prix = 2 ; first_stops : fractions 1/3 et 2/3 ; threshold_mode : touché intraday.

**Timeframe et évaluation** Intraday J1 à J3 ; ordres confirmés avant libération d’un slot.

**Source et statut** S2 p 1 ; ordre des deux stops précisé. \| S

**Vérification** Après 1R, le stop final restant sous E maintient le statut Risky.

## TG-003 Seuil de trois R

**Hiérarchie** Trade Management \> Swing \> Prise de profit \> Seuil de trois R

**Description** Le système **doit** vendre une seule fois 30 % de la quantité restante au franchissement de E + 3 R_prix. Il **doit** répartir la vente entre les tranches actives selon la méthode du plus grand reste et plafonner la vente à la quantité détenue.

**Paramètres variables** tp_3r : R_prix = 3 ; tp_3r_qty : % restant = 30 ; rounding : inférieur, minimum une action ; once_per_trade : vrai.

**Timeframe et évaluation** Intraday ; objectif unique également actif après J3 si le seuil n’a pas déjà été exécuté.

**Source et statut** S2 p 1 ; précision utilisateur de revue : toutes les ventes de 30 % portent sur le restant. \| V

**Vérification** Si 70 actions restent au seuil de 3R, la vente porte sur 21 actions et laisse 49 actions.

# 11 Exigences Trade Management

## TG-004 Réexamen

**Hiérarchie** Trade Management \> Swing \> J4 \> Réexamen

**Description** Le système **doit** réexaminer le SWING une fois à la fin de la première bougie cinq minutes de J4. Si le gain courant est inférieur à 3 R_prix et aucun stop n’a été exécuté, il **doit** vendre 30 % du restant et relever les stops à BE, sans jamais les abaisser. Si le trade a été partiellement stoppé et reste perdant, il **doit** conserver les stops existants ; s’il est au moins à BE, il **doit** relever les stops restants à BE sans abaissement. Un stop cible au-dessus du prix courant **doit** suivre EXE-001. L’objectif unique de 3R **peut** vendre ensuite 30 % du nouveau restant s’il n’a pas déjà été consommé. À gain ≥ 3 R_prix, aucun réexamen spécifique ne **doit** répéter un objectif exécuté.

**Paramètres variables** j4_review : fin première bougie 5 min ; qty_basis : restant ; partially_stopped_losing : conserver stops ; partially_stopped_nonnegative : relever BE ; stop_never_lower : vrai ; tp_3r_once : vrai.

**Timeframe et évaluation** J4, une fois ; autres sorties de protection restent prioritaires.

**Source et statut** S2 p 1 ; décisions de revue J4 et ARCH MOM US 001 chapitres 3 et 26. A05 fermé. \| V

**Vérification** 100 actions donnent 70 après réexamen puis 49 après objectif 3R ; un stop à 101 n’est jamais redescendu à BE 100 ou au LOD 98.

## TG-005 Extension

**Hiérarchie** Trade Management \> Swing \> J4 et au-delà \> Extension

**Description** Le système **doit** prendre des profits partiels à chaque premier franchissement haussier de X50 = 8, 9, 10 et 11 à partir de J4. Il **doit** vendre 30 % du restant à chaque palier et conserver le reliquat sous stop. Les paliers et leurs consommations **doivent** être persistés ; des paliers disponibles au même instant **doivent** être traités par ordre croissant sur la quantité résiduelle.

**Paramètres variables** extension_levels : ratios = \[8,9,10,11\] ; partial_qty : % restant = 30 ; X50 : prix courant moins SMA50_D−1, divisé par ATR_D−1 ; once_per_level : vrai.

**Timeframe et évaluation** Intraday après début J4 ; plusieurs paliers franchis : ordre croissant.

**Source et statut** S2 p 1 ; précision utilisateur : 30 % du restant à chaque palier, confirmée pour toutes les ventes de 30 %. \| V

**Vérification** Un reliquat de 100 actions devient 70 puis 49 hors arrondi.

## TG-006 Sortie de tendance

**Hiérarchie** Trade Management \> Swing \> Reliquat \> Sortie de tendance

**Description** Le système **doit** conserver un stop sur tout reliquat swing. Dans le profil de référence, il **doit** clôturer le reliquat après une clôture quotidienne sous MM20 et ne **doit** pas ajouter un trailing stop non défini dans les sources sans l’identifier comme une variante.

**Paramètres variables** swing_remainder_exit : enum = clôture sous SMA20 ; execution : prochaine ouverture ; enabled : bool = vrai ; règle source de reliquat : absente.

**Timeframe et évaluation** 1D clos ; ordre au prochain instant de cotation autorisé.

**Source et statut** Règle de reliquat retenue dans la référence v1.0 ; formalisation A05. \| P

**Vérification** Un reliquat ne reste pas sans règle de sortie après le dernier palier.

# 11 Exigences Trade Management

## TG-007 Première réaction naturelle

**Hiérarchie** Trade Management \> Position \> Première réaction naturelle

**Description** Si le profil **peut** produire des POSITION, le système **doit** remonter le stop à BE après confirmation de la première réaction naturelle. Il **doit** attendre un sommet pivot après entrée, un repli d’au moins un ATR puis une clôture au-dessus du High de la séance précédente, sans stop préalable. Le signal ne **doit** devenir utilisable qu’à confirmation.

**Paramètres variables** reaction_pullback_min : ATR = 1 ; reaction_window_max : séances = 20 ; pivots : 2 gauche et 2 droite ; BE_effective : séance suivante.

**Timeframe et évaluation** 1D clos ; stop initial actif jusqu’à confirmation.

**Source et statut** S2 p 2 ; détecteur quantitatif A06 retenu pour les profils POSITION qualifiés. \| P

**Vérification** Un creux reconnu seulement deux séances plus tard ne sécurise pas le trade plus tôt.

## TG-008 Troisième jambe de hausse

**Hiérarchie** Trade Management \> Position \> Troisième jambe de hausse

**Description** Si le profil **peut** produire des POSITION, le système **doit** vendre 50 % de la quantité initiale encore disponible à la confirmation de la troisième jambe de hausse. Une jambe **doit** relier un creux confirmé à un sommet confirmé supérieur au précédent, avec amplitude d’au moins deux ATR. Un même mouvement ne **doit** pas compter plusieurs fois.

**Paramètres variables** leg_min : ATR = 2 ; leg_count_start : date d’entrée ; position_tp_qty : % initial = 50 ; legs_non_overlapping : vrai ; confirmation : pivot droit clos.

**Timeframe et évaluation** 1D ; exécution à la prochaine ouverture après confirmation.

**Source et statut** S2 p 2 ; détecteur quantitatif A06 retenu pour les profils POSITION qualifiés. \| P

**Vérification** Deux mouvements appartenant au même creux et sommet ne comptent pas deux jambes.

# 11 Exigences Trade Management

## TG-009 Sortie finale

**Hiérarchie** Trade Management \> Position \> Sortie finale

**Description** Le système **doit** clôturer toute quantité restante sur cassure confirmée de la trendline ou de MM50, ou sur signal parabolique activé. Il **doit** appliquer la première condition disponible ; une sortie de protection ne **doit** pas attendre la troisième jambe.

**Paramètres variables** trendline : deux derniers creux confirmés après entrée ; break : clôture sous ligne ou SMA50 ; parabolic_enabled : bool = faux ; parabolic_proxy : X50 \>= 10 sur deux clôtures.

**Timeframe et évaluation** 1D clos ; sortie prochaine ouverture ; stop intraday toujours actif.

**Source et statut** S2 p 2 ; définitions et priorité formalisées en v1.0 ; A06. \| P

**Vérification** Cassure MM50 avant toute prise partielle donne une clôture de 100 % du reliquat.

## TG-010 Marché dégradé

**Hiérarchie** Trade Management \> Commun \> Marché dégradé

**Description** Le système **doit** maintenir désactivé le module supplémentaire de gestion défensive des sorties dans le profil v1.0. Il ne **doit** pas inventer de seuil Quality Growth éliminatoire, de délai de sortie accéléré ou de prise de profit anticipée à partir du seul SA. La réduction du budget par SA et la progressive exposure défensive restent actives.

**Paramètres variables** defensive_management_enabled : bool = faux ; variantes à définir : seuil Quality Growth, délai sans progression, prise de profit anticipée.

**Timeframe et évaluation** Avant entrée et à chaque révision de position.

**Source et statut** S2 p 7 ; périmètre retenu v1.0 : adaptation supplémentaire désactivée. \| V

**Vérification** SA défensif réduit le risque mais n’invente pas une sortie anticipée non configurée.

# 12 Exigences Exécution et Backtest

## EXE-001 Protection et idempotence

**Hiérarchie** Exécution et Backtest \> Ordres \> Protection et idempotence

**Description** Le système **doit** identifier chaque intention de façon unique, dédupliquer les fills et protéger les quantités réellement détenues. En état stable, la somme des stops indépendants **doit** égaler le détenu et les ventes simultanément exécutables ne **doivent** pas le dépasser. Il **doit** prouver la protection des fills partiels et la gestion des ventes avec les stops avant activation réelle du profil. À échec de protection, il **doit** annuler le solde et demander la sortie du détenu au prochain prix négociable ; une suspension ou panne ne **doit** pas être présentée comme une garantie de sortie sous cinq secondes. Un stop relevé au-dessus du prix courant **doit** provoquer une sortie au prochain prix disponible.

**Paramètres variables** idempotency_key : stratégie, séance, instrument, signal, action ; protective_order_timeout : 5 s objectif de réaction ; exit_oversell_policy : bloquer et rapprocher ; initial_state : RECONCILIATION ; one_order_writer_per_account : vrai.

**Timeframe et évaluation** Événement d’ordre et d’exécution ; simulation et exécution future.

**Source et statut** Complément automatisation. \| P

**Vérification** Un fill reçu deux fois compte une seule fois ; la vente partielle et un stop concurrents ne **doivent** pas vendre plus que le détenu ; un timeout d’envoi impose rapprochement avant réessai.

## EXE-002 Données de décision

**Hiérarchie** Exécution et Backtest \> Causalité \> Données de décision

**Description** Le système **doit** interdire l’accès aux données dont available_at est postérieur à la décision et conserver event_time, available_at et received_at. Il **doit** utiliser D−1 pour les indicateurs quotidiens d’entrée, uniquement les barres closes ou transactions reçues pour l’intraday et des calendriers tels que connus à la date. Le profil minute **doit** signaler ses approximations de latence et de chemin intrabar.

**Paramètres variables** signal_tf : 5 min ; common_decision_step : 1 min ; research_resolution : OHLC 1 min ; fine_validation_resolution : ≤ 5 s ou transactions ordonnées ; latency_initial : 1 000 ms.

**Timeframe et évaluation** Toute décision ; signal, ordre, exécution et disponibilité séparément horodatés.

**Source et statut** Causalité EXE ; choix de précision ARCH MOM US 001 chapitre 16. \| V

**Vérification** Le LOD final du jour ne **doit** jamais servir de stop initial à 09 h 40.

## EXE-003 Franchissement et priorité

**Hiérarchie** Exécution et Backtest \> Simulation \> Franchissement et priorité

**Description** Après un nouveau franchissement causal, le système **doit** émettre un achat limite négociable dont le prix maximal vaut trigger + min(0,001 × trigger, 0,10 × D), arrondi au tick sans excéder le budget. Il ne **doit** pas poursuivre un prix déjà au-dessus de cette limite et **doit** annuler le solde après cinq secondes. Le simulateur **doit** appliquer la même politique, inclure les non exécutions et traiter les stops gapés au premier prix négociable. Sans ordre intrabar connu, il **doit** retenir le scénario défavorable. Les règles propres au proxy minute et à son approximation d’expiration sont fixées en section 16.

**Paramètres variables** entry_order : LMT après signal ; buy_band : min(10 pb du trigger, 0,10 D) ; unfilled_timeout : 5 s ; protective_sell : STP GTC, séance normale ; ambiguous_bar_policy : défavorable ; intrabar_new_stop : prochain événement disponible.

**Timeframe et évaluation** 1 min OHLC ou transactions ; aucune exécution dans une barre antérieure au signal.

**Source et statut** ARCH MOM US 001 ADR-07 et chapitres 13 et 16 ; remplace le stop marché simulé des versions précédentes. \| V

**Vérification** Trigger 100, D 3 : limite 100,10 avant arrondi ; marché à 100,20 : aucun achat ; stop 97 avec ouverture 94 : fill de base 94 avant coûts.

# 12 Exigences Exécution et Backtest

## EXE-004 Frais et liquidité

**Hiérarchie** Exécution et Backtest \> Simulation \> Frais et liquidité

**Description** Le système **doit** inclure les commissions versionnées du compte IBKR, les frais tiers, le spread et le slippage sans double compte, dans le dimensionnement et les résultats. Il **doit** calculer les coûts selon le nombre réel d’ordres et de sorties du montage. Il **doit** rejeter un plan si les coûts totaux estimés dépassent 20 % de son risque initial planifié et ne **doit** pas augmenter le risque pour contourner ce rejet. Les fills simulés **doivent** respecter la participation au volume, la limite et l’expiration ; aucun solde ne **doit** survivre à son annulation.

**Paramètres variables** fee_schedule : IBKR_US_TIERED_reference_2026_10_22, à vérifier avant mise en service ; premier palier de travail : 0,0035 USD/action, minimum 0,35 USD par ordre, plafond 1 % nominal plus frais tiers ; spread synthétique : 10 pb ; slippage additionnel : 5 pb par côté ; participation_max : 1 % volume barre ; cost_to_risk_max : 0,20.

**Timeframe et évaluation** Chaque fill ; spread réel utilisé s’il existe, synthétique sinon, sans double compte.

**Source et statut** ARCH MOM US 001 chapitres 22 et 23 ; paramètres de travail retenus, sans garantie de tarif futur. \| V

**Vérification** Cinq petits ordres ont une commission de base 1,75 USD avant frais tiers ; pour risque 6,25 USD, cette commission seule vaut 28 % et bloque le plan au seuil de 20 %.

## EXE-005 Concurrence et priorités

**Hiérarchie** Exécution et Backtest \> Portefeuille \> Concurrence et priorités

**Description** Le système **doit** traiter les protections et sorties de sécurité, puis earnings, sortie de tendance, réexamen J4, objectif 3R, extensions croissantes et enfin nouvelles entrées. Chaque vente **doit** utiliser le restant après les événements précédents. Il **doit** classer les signaux disponibles sur le même pas par Quality Growth, puis rating, puis instrument_id stable en ordre croissant. Les réservations de cash risque slot et compteur journalier **doivent** être atomiques.

**Paramètres variables** tie_batch : même pas disponible de décision ; qg_neutral : 50 si inconnu ; tie_final : instrument_id ; pending_entry_reservations : incluses ; no_future_signal_wait : vrai.

**Timeframe et évaluation** Chaque événement ou lot de barres synchronisées ; dépend de FON-009.

**Source et statut** Classement utilisateur et ARCH MOM US 001 chapitres 9 14 et 16. \| V

**Vérification** Deux candidats simultanés ne peuvent pas réserver le même dernier slot.

## EXE-006 Historique représentatif

**Hiérarchie** Exécution et Backtest \> Données \> Historique représentatif

**Description** Le système **doit** reconstruire l’univers à chaque date avec radiations, symboles et secteurs datés et opérations sur titres. Il **doit** séparer séries analytiques cohérentes en splits et prix négociables, ajuster quantités et références aux splits, comptabiliser dividendes et cash de radiation. Il **doit** rapprocher les positions et protections après opération sur titre sans supposer qu’un ordre persistant a été automatiquement conservé.

**Paramètres variables** universe_mode : historique point in time ; adjustment_policy : splits connus à la date ; dividends : cash à la date de paiement ; delisting_missing_price : signalé et scénario de perte documenté.

**Timeframe et évaluation** Historique quotidien et intraday ; événement d’opération sur titre.

**Source et statut** EXE historique et ARCH MOM US 001 chapitre 7. \| V

**Vérification** Un split 2 pour 1 double la quantité et divise les prix de référence par deux.

# 12 Exigences Exécution et Backtest

## EXE-007 Journal des décisions

**Hiérarchie** Exécution et Backtest \> Traçabilité \> Journal des décisions

**Description** Le système **doit** enregistrer pour chaque règle identifiant, résultat VRAI FAUX INCONNU NON_APPLICABLE, valeurs, seuils, données, disponibilité et version. Il **doit** conserver motifs, stops, ordres fills frais, scores, réservations, transitions DD, dette de pertes, série gagnante et permission exceptionnelle. Le manifeste **doit** figer code, données, univers, profil et configuration. Une correction ne **doit** pas effacer une décision déjà émise.

**Paramètres variables** run_id : unique ; strategy_version : 1.0 ; architecture_version : 1.0 ; profile_id ; code_commit ; data_manifest ; universe_hash ; config_hash ; broker_account_mode ; journal_fields : section 13.

**Timeframe et évaluation** Chaque décision et événement ; aucun jugement manuel non tracé.

**Source et statut** S1 Journal Dashboard ; complément automatisation. \| P

**Vérification** Un trade **doit** pouvoir être expliqué sans rouvrir TC2000 ni interpréter un graphique.

## EXE-008 Mesures et comparaison

**Hiérarchie** Exécution et Backtest \> Validation \> Mesures et comparaison

**Description** Le système **doit** produire performances nettes, drawdown corrigé des flux externes, exposition, turnover, payoff, profit factor, taux de réussite, espérance en R_monétaires et comparaison SPY. Il **doit** séparer calibration, validation chronologique et test final, purger les trades chevauchant une frontière de calibration et prévoir l’échauffement hors période de mesure. Il **doit** comparer risque constant, risque défensif et bonus exceptionnel, coûts stressés et variantes des filtres sans optimiser le test final.

**Paramètres variables** split_initial : \[60,20,20\] % chronologiques ; stress_costs : \[1,2,3\] ; variantes : QG VWAP X50, risque constant, DD seuls, DD plus bonus ; outputs : risque autorisé et déployé, coût par trade, couverture, non exécutions et fréquence du bonus.

**Timeframe et évaluation** À la fin de chaque run ; statistiques sur trades et equity quotidienne.

**Source et statut** ARCH MOM US 001 chapitres 16 et 17 ; protocole retenu v1.0. \| V

**Vérification** Une configuration optimisée sur le test final ne **peut** pas être étiquetée hors échantillon.

## EXE-009 Données manquantes

**Hiérarchie** Exécution et Backtest \> Complétude \> Données manquantes

**Description** Le système **doit** bloquer l’entrée si une donnée indispensable manque ou est périmée, et conserver la protection des positions. Un score fondamental inconnu **doit** suivre FON-009. Si la watchlist ACTIONNABLE complète dépasse la capacité de cotation validée, il **doit** interdire les nouvelles entrées ou employer un profil de flux élargi qualifié ; il ne **doit** pas tronquer silencieusement la watchlist pour calculer le SA.

**Paramètres variables** mandatory_unknown_policy : rejet ; optional_unknown_policy : aucun bonus ; fundamental_unknown_rank : 50 ; stale_quote_max : 5 s au contrôle d’envoi ; quote_capacity : mesurée par profil, incluant positions et proxys.

**Timeframe et évaluation** Toute évaluation ; interruption et reprise incluses.

**Source et statut** EXE complétude et ARCH MOM US 001 chapitres 18 et 20. \| V

**Vérification** Un RSI absent rejette ; un score Quality absent ne rejette pas à lui seul.

# 13 Contrats fonctionnels des données

Les données doivent porter leur instant de disponibilité, leur source et leur révision. Un identifiant instrument stable doit relier symboles historiques, émetteur, secteur, place et contrat IBKR. La présence d’une donnée aujourd’hui ne prouve pas sa disponibilité lors d’un backtest passé.

| **Jeu**               | **Champs et contraintes**                                                                                                                                                               |
|-----------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Instrument et univers | instrument_id ; symbole daté ; CIK si applicable ; place devise type ; secteur daté ; biotech IPO ; dates cotation radiation ; conId IBKR et permission réelle.                         |
| Marché                | event_time available_at received_at ; OHLCV daily et minute ; prix bruts et facteurs splits ; spread ; calendrier séances suspensions ; unités en actions et USD.                       |
| Événements            | Earnings ou macro ; date heure fuseau ; première connaissance et révisions ; BMO AMC inconnu ; source et statut de complétude.                                                          |
| Fondamentaux          | Émetteur accession ; concept unité période début fin ; heure publiée et disponible ; version ; trimestriel ou annuel ; mapping sectoriel historique.                                    |
| Portefeuille          | Cash mobilisable equity ; quantités initiales et détenues ; tranches prix moyens stops confirmés ; ordres et réservations ; type R initiaux et événements déjà consommés.               |
| État de risque        | Niveau START DD ; dette de pertes ; pertes consécutives ; cumul récupération et nombre de gains DD ; série gagnante et séances d’entrée ; permission état date expiration plan réservé. |
| Décision et exécution | run_id profil version config_hash code_commit data_manifest universe_hash ; règle résultat valeurs seuils motif ; intention ordre fill commission correction et horodatages.            |

## Normalisation des fondamentaux

Reconstruire le TTM à partir de quatre trimestres disjoints ; dériver Q4 de l’annuel moins neuf mois si nécessaire. Ne pas sommer des valeurs YTD comme des trimestres indépendants. Filtrer les versions par disponibilité et conserver les retraitements sans réécriture du passé. Une transition fiscale ou une unité ambiguë doit être signalée. Les Financials restent non comparables pour Quality initial ; les ETF reçoivent le traitement non applicable défini dans FON-009.

# 14 Algorithme du Situational Awareness

La watchlist est l’ensemble ACTIONNABLE figé avant l’ouverture. Les parts en hausse utilisent le dernier prix reçu strictement supérieur à la clôture précédente. Le Top10 comprend les dix membres au RVOL_jour courant le plus élevé ; avec moins de dix membres, utiliser tous. À égalité, instrument_id départage. Un membre obligatoire non coté ou une watchlist vide rend la note inconnue. Aucun filtrage de commodité ne doit supprimer un membre manquant.

Holdings vaut 1 pour Strong si au moins deux tiers des lignes détenues sont en hausse sur la séance, 0 pour Weak si au plus un tiers, 0,5 pour Mixed sinon. Sans position, utiliser Mixed. Les lignes sont comptées avec le même poids ; le montant investi n’intervient pas dans cette part.

## Construction de la note

Note = composante_gap_SPY + part_WL_up + part_Top10_up + état_Holdings. Le terme B14 est supprimé et u = 0. La composante gap vaut +1 si gap ≥ +0,5 %, −1 si gap ≤ −0,5 %, sinon 0. Les parts WL et Top10 sont des ratios entre zéro et un. Un gap −0,16 % est encodé −0,0016. Le gap est celui de l’ouverture SPY par rapport à la clôture précédente.

| **Condition défavorable** | **Comparaison retenue**                                                             |
|---------------------------|-------------------------------------------------------------------------------------|
| VIX                       | Dernière valeur live reçue strictement \> 20 ; donnée périmée ou absente bloquante. |
| Participation des indices | Moins de deux proxys SPY QQQ IWM ont leur clôture D−1 \> SMA20 D−1.                 |
| Extension SPY             | (Clôture SPY D−1 − SMA50 D−1) / ATR14 D−1 ≥ 5.                                      |
| Note de séance            | Note \< 1,5.                                                                        |

| **Nombre de conditions et cas**                              | **SA** |
|--------------------------------------------------------------|--------|
| Au moins deux conditions défavorables                        | 0,25   |
| Exactement une                                               | 0,5    |
| Aucune ; trois proxys favorables ; extension \< 5 ; note ≥ 3 | 1,5    |
| Aucune ; autres cas                                          | 1      |

La formule est évaluée au pas minute à partir de données disponibles et contrôlée avant envoi. Avant l’ouverture, les champs intraday inconnus ne sont pas inventés : aucune entrée n’est possible avant formation de l’OR. NO_TRADE pour macro calendrier capacité ou autre interdiction prime sur SA ; 0,25 ne signifie jamais zéro risque.

# 15 Progressive exposure et budgets

La référence conserve START et quatre niveaux DD. Elle supprime les paliers DU permanents 2 4 8 % : un résultat positif ne crée pas durablement un taux supérieur au niveau normal. Le taux exceptionnel de 2 % n’existe que pour un plan autorisé par MM-009.

| **Niveau**       | **Taux avant SA** | **Avec SA 0,25** | **Avec SA 1,5** |
|------------------|-------------------|------------------|-----------------|
| START            | 1 %               | 0,25 %           | 1,5 %           |
| DD1              | 0,5 %             | 0,125 %          | 0,75 %          |
| DD2              | 0,25 %            | 0,0625 %         | 0,375 %         |
| DD3              | 0,125 %           | 0,03125 %        | 0,1875 %        |
| DD4              | 0,0625 %          | 0,015625 %       | 0,09375 %       |
| Exception unique | 2 %               | Non autorisée    | 3 % sous MM-009 |

## Mise à jour déterministe après clôture

Pour chaque trade clos, calculer r à partir du PnL net et du risque initial effectivement engagé ; les trades ouverts et leurs gains latents ne comptent pas. Mettre à jour la dette L = max(0, L − r). Une perte augmente le compteur de pertes consécutives ; un résultat positif ou nul le remet à zéro. En DD, ajouter r au cumul net C et incrémenter le nombre de gains si r \> 0. À START, incrémenter la série et son cumul seulement si r \> 0 ; sinon remettre ces compteurs à zéro et annuler la permission disponible.

Descendre d’un niveau si L ≥ 4 ou si deux pertes consécutives sont atteintes. Sinon, en DD, remonter d’un niveau si C ≥ 6 et au moins trois gains ont été clôturés à ce niveau. Une perte exceptionnelle impose au moins DD1. Après changement, remettre à zéro dette pertes consécutives récupération et série exceptionnelle ; ne pas reporter un dépassement. START ne monte pas ; DD4 ne descend pas et réinitialise ses compteurs lorsqu’un nouveau seuil bas est atteint.

Les lots de clôtures simultanées sont ordonnés par trade_id stable. S’ils contiennent r ≤ 0, aucune nouvelle permission exceptionnelle ne peut être créée par les gains du même lot. Les corrections de frais ou de transactions rejouent l’état dérivé ; les décisions déjà émises restent au journal et ne sont pas effacées.

## Risque autorisé et risque déployé

Le budget utilise l’equity courante et le taux applicable avant SA puis plafond. Il reste limité par cash risque agrégé 3 % et exposition 20 % par titre 100 % totale, réservations comprises. Le drawdown utilise une valeur par part N, initialisée à 100 avec n = equity initiale / 100 parts. Un apport ou retrait externe F modifie n de F / N avant flux. Ensuite N = equity / n et drawdown = 1 − N / maximum historique de N. Ces calculs utilisent les mêmes instants de valorisation ; dividendes et PnL ne sont pas des flux externes. Un apport ne doit pas effacer un drawdown.

# 15 1 Permission exceptionnelle et exemples

La permission n’est possible qu’à START après sept gains nets consécutifs, au moins 19,8 R cumulés et cinq séances d’entrée distinctes. Les R de cette condition sont monétaires : le franchissement d’un objectif à 3 R_prix ne garantit pas un résultat de 3 R_monétaires après sorties partielles et frais. Une perte ou un trade net nul rompt la récurrence.

Au moment de réserver puis d’envoyer le plan, SA doit valoir 1,5, le drawdown corrigé des flux doit être ≤ 2 %, aucune autre position Risky ni entrée réservée ne doit exister. La permission est réservée atomiquement. Le premier fill la consomme et remet la série à zéro ; un ordre annulé sans fill libère sa réservation tant qu’elle reste valide. Elle expire à la clôture de la deuxième séance après acquisition ; l’expiration annule la série. Une dégradation avant ou pendant le remplissage annule le solde non exécuté, sans élargir les stops du détenu.

| **Cas**                                    | **État ou résultat attendu**                                                                                         |
|--------------------------------------------|----------------------------------------------------------------------------------------------------------------------|
| Six gains nets et cumul 22 R               | Aucune permission : sept trades requis.                                                                              |
| Sept gains à 3 R sur cinq séances d’entrée | 21 R ; permission possible seulement à START et sous conditions. Les autres limites peuvent encore refuser le trade. |
| +3 R puis +2 R puis −0,2 R                 | Série et cumul gagnants à zéro ; dette de pertes 0,2 R.                                                              |
| Deux pertes ordinaires à START             | DD1 ; taux suivant 0,5 % avant SA ; remise à zéro des compteurs de transition.                                       |
| DD1 puis trois gains totalisant +6 R       | Retour START ; série exceptionnelle repart à zéro ; pas de bonus importé depuis DD.                                  |
| 10 000 USD, START, SA 0,25                 | Budget autorisé 25 USD avant contrôles cash exposition et coûts.                                                     |
| 10 000 USD, exception qualifiée, SA 1,5    | Budget autorisé 300 USD ; plafonds nominaux inchangés ; pas de garantie d’engager ces 300 USD.                       |
| Permission et fill partiel après relance   | Permission consommée une seule fois, sans émission d’un second achat identique.                                      |

Le profil de recherche peut activer ce mécanisme pour mesurer fréquence, coût et contribution. Le profil pilote réel maintient la permission désactivée jusqu’à qualification dédiée. Le taux normal START avec SA 1,5 vaut 1,5 % ; le plafond normal 2,5 % est une borne, pas une cible imposée.

# 16 Séquence de décision et exécution

| **Étape**               | **Comportement et résultat attendu**                                                                                                                     |
|-------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------|
| Préparer                | Données disponibles, calendrier, univers complet, fondamentaux, permissions et positions IBKR rapprochés.                                                |
| Qualifier               | Technique et momentum sur données closes ; bornes de base figées ; ACTIONNABLE complet et instantané versionné.                                          |
| Observer                | Après 09 h 35 : nouveau franchissement OR ou pivot, LOD courant, VWAP et RVOL_jour ; aucun achat rétroactif.                                             |
| Autoriser               | Macro earnings SA slots compteur journalier cash exposition et coûts ; classer seulement les signaux déjà disponibles du même pas.                       |
| Dimensionner            | Type stop final quantité entière tranches frais et budget au prix limite ; réservation atomique de toutes les ressources et de la permission éventuelle. |
| Exécuter                | Intention durable unique, achat limite puis fills, protections et confirmations sur quantité réelle ; délai et annulation du solde.                      |
| Gérer                   | Protection avant earnings puis tendance J4 3R extensions et nouvelles entrées ; quantité résiduelle et objectifs consommés persistés.                    |
| Rapprocher et expliquer | Ordres positions exécutions frais et corrections ; transitions du risque ; journal et métriques reproductibles.                                          |

## États et reprise

Un trade suit CANDIDAT, ARMÉ, ORDRE_EN_ATTENTE, OUVERT_RISKY, OUVERT_FREE puis CLOS. FREE exige la confirmation de tous les stops au moins à l’entrée. Une annulation sans fill peut retourner à CANDIDAT ; une annulation partielle laisse le détenu protégé. Le service démarre en RECONCILIATION et n’autorise aucune entrée tant qu’un ordre indéterminé ou écart de protection n’est pas expliqué. PAUSE_ENTRIES conserve les protections ; une commande de clôture distincte ne doit pas être confondue avec l’annulation des stops.

## Limite de précision du profil minute

Un signal détecté par le High d’une barre minute ne peut être émis avant sa disponibilité. L’expiration cinq secondes ne peut pas être déduite fidèlement du chemin OHLC minute. Le profil minute utilise uniquement un proxy au premier Open suivant compatible avec la limite et le modèle de coûts ; il ne remplit pas par un contact intrabar ultérieur et annule le solde. Ce proxy de latence et d’expiration doit être identifié comme approximation, comparé à des données ≤ 5 secondes ou transactions ordonnées avant toute conclusion sur le réel. Les stops gapés et doubles seuils sont simulés selon EXE-003.

# 17 Vérifications de référence

Ces scénarios sont des critères à implémenter, pas des tests de marché déjà réalisés. La référence v1.0 exige une preuve de conformité avant étude de rentabilité. Les chiffres isolés de dimensionnement excluent explicitement coûts cash et plafonds nominaux lorsque précisé.

| **Cas**              | **Entrées et résultat attendu**                                                                                                                               |
|----------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------|
| V01 OR causal        | High première bougie connu à 09 h 35 : aucun achat antérieur ; attendre un nouveau franchissement après activation. ENT-005 à 007.                            |
| V02 Tranches         | Hors coûts cash plafonds : E = 100 stop 97 budget100 ; Q = 49 = 16 16 17 ; risque99 USD. Q = 2 utilise un stop final unique. MM-006.                          |
| V03 Sécurisation     | E = 100 stop 97 : seuils 103, 106, 109 ; deux stops BE à 103 ne libèrent pas le slot ; tous BE à 106 le libèrent après confirmation. Stop unique : rien à 1R. |
| V04 Barrière ATR     | ATR = 5 ; distance 3 passe à 0,60 ; distance 3,01 échoue. Une distance nulle ou négative est rejetée.                                                         |
| V05 Seuil RVOL       | Capitalisation 5 Md USD à dix minutes : 0,40 échoue au \> strict ; capitalisation 10 Md USD : filtre RVOL non applicable.                                     |
| V06 Earnings         | ADR = 4 % ; gain = 12 % permet le maintien ; gain = 11,99 % impose sortie avant annonce, suivant disponibilité réelle du calendrier.                          |
| V07 Données absentes | Quality inconnu et Growth70 classent à 60 ; RSI inconnu bloque ; score fondamental absent reste explicitement signalé.                                        |
| V08 Publication      | Résultat publié lundi à 16 h 10 : aucune influence lundi matin. Une révision future ne remplace pas la version connue.                                        |
| V09 Gap et ambiguïté | Stop 97 et open 94 : base de fill 94 avant coûts ; stop et TP sans ordre intrabar connu : cas défavorable signalé.                                            |
| V10 Concurrence      | Un slot et deux signaux au même pas : un seul achat après classement et réservation ; égalité finale par instrument_id.                                       |
| V11 Rejeu            | Fill dupliqué : une seule comptabilisation ; ventes cumulées ≤ acheté ; aucun ordre répété après timeout sans rapprochement.                                  |
| V12 Split            | Split 2 pour 1 : quantité ×2, références /2 ; equity inchangée hors mouvement. Relire les protections au courtier avant reprise.                              |

# 17 1 Vérifications des décisions de version 1

| **Cas**                 | **Résultat attendu**                                                                                                                                                 |
|-------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| V13 SA                  | VIX = 19,58 ; deux proxys favorables ; extension = 6,75 ; note = 1,25 : deux défavorables, SA = 0,25. u reste0.                                                      |
| V14 SA unités           | Gap −0,16 % reçu comme−0,0016 ; valeur−0,16 ne doit pas être supposée signifier−0,16 %.                                                                              |
| V15 J4                  | 100 actions : vente de 30 laisse 70 ; vente à 3R de 21 laisse 49 ; un objectif déjà consommé ne se répète pas. Un stop ne descend jamais.                            |
| V16 Séries              | +3 R, +2 R, −0,2 R : série et cumul à 0 ; deux pertes donnent DD1 ; récupération DD1 trois gains +6R redonne START avec compteurs à 0.                               |
| V17 Exception           | Six gains totalisant 22 R insuffisants ; sept gains totalisant 21 R sur cinq séances peuvent armer ; perte ou zéro annule ; premier fill consomme une seule fois.    |
| V18 Risque plafonné     | Equity 10 000 USD, E = 50, D = 2,40, Q = 40 : tranches13 13 14, risque 64,80 USD ; budget 3 % ne permet pas d’augmenter le plafond 20 % par titre.                   |
| V19 Achat limite        | Trigger 100, D = 3 : limite 100,10 ; prix 100,20 : rejet. Un contact OHLC hors fenêtre cinq secondes ne prouve aucun fill.                                           |
| V20 Coûts               | Cinq minima de 0,35 : 1,75 USD ; budget risque 6,25 : commission 28 %, rejet au seuil 20 %, sans hausse du taux.                                                     |
| V21 Protection          | Parent partiellement exécuté, stop rejeté, stop et vente simultanés : détecter tout défaut, annuler le solde, préserver cohérence et demander la sortie négociable.  |
| V22 Capacité et profils | Watchlist complète au-delà des flux validés : NO_TRADE ou profil élargi qualifié ; aucune troncature silencieuse. Pilote réel : bonus exceptionnel et EP désactivés. |

## Comparaisons et critères de réception

Le rejeu d’un même manifeste doit produire les mêmes décisions. L’historique des instruments doit comprendre radiations et changements de symbole ; l’historique des calendriers doit distinguer données telles que connues et approximation. Les variantes sans QG VWAP X50 et sans progressive exposure sont rapportées séparément. La validation économique inclut frais ×1 ×2 ×3, latence et non exécutions. Le paper vérifie principalement les interfaces et états ; il ne constitue pas une preuve de fills réels.

# 18 Profils et mise sous configuration

La version 1.0 est la référence fonctionnelle retenue. Son gel fixe des comportements et paramètres pour construire et tester ; il ne vaut pas validation de rentabilité ni autorisation de déploiement. Chaque profil porte son identifiant et son empreinte. Une variante expérimentale ne doit pas être présentée comme le profil de référence sans la nommer.

| **Profil**              | **Activation et conditions**                                                                                                                                                                                         |
|-------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| RECHERCHE_V1            | Règles de référence ; progressive exposure défensive active ; permission MM-009 active par défaut, avec variante sans bonus pour comparaison ; calcul et exécutions simulés ; aucun accès d’émission au compte réel. |
| PAPER_V1                | Même logique sur données reçues et simulateur IBKR ; profil et précision consignés ; tester les cas rares de fills partiels et reprise. Bonus selon campagne de qualification identifiée.                            |
| PILOTE_REEL_V1          | Règles normales et DD actives ; permission exceptionnelle désactivée ; EP IPO bull traction et adaptation supplémentaire désactivés ; petites quantités et montage d’ordres qualifié.                                |
| REEL_EXCEPTION_QUALIFIE | Activation MM-009 uniquement après comparaison économique et preuve des limites et consommations. Aucun relèvement implicite du plafond nominal ou du levier.                                                        |
| REPLI_STOP_FINAL        | Profil alternatif si montage trois stops non qualifiable ; dimensionnement complet sur stop final, configuration distincte et rebacktest. Il ne prouve pas la réalisation du profil complet.                         |

## Contrôles avant émission réelle

Vérifier compte autorisé, environnement, permissions du contrat, espèces mobilisables, données live et capacité, calendrier, cohérence portefeuille et protections. Démontrer l’idempotence et la gestion des exécutions partielles avant activation du montage. Une perte de session, un écart ou une donnée critique inconnue bloque les nouvelles entrées. Les paramètres de frais et les possibilités du compte doivent être revérifiés lors de la mise en service, sans importer des constantes du Dashboard.

## Paramètres et gestion des changements

Le manifeste doit figer strategy_version 1.0, architecture_version 1.0, profile_id, code_commit, config_hash, data_manifest et universe_hash. Les secrets et numéros de compte ne font pas partie du document de paramètres public. Toute modification d’un filtre, d’une transition, d’un coût ou d’un mode d’exécution produit une configuration versionnée et un nouveau rapport de validation.

# 19 Traçabilité des sources et des décisions

| **Référence**             | **Usage dans la version 1**                                                                                                                                  |
|---------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| S1 Plan de Trading        | Marché, type, tendance, consolidation, momentum, entrées, exposition et routines. Les tâches opérateur sont remplacées par règles mesurables.                |
| S2 Noam Capture Merge     | Gestion SWING POSITION, hard rules, SA, RVOL, potentiel VWAP et trois stops. Les ambiguïtés historiques restent dans cette source.                           |
| S3 Dashboard WSA          | Revue F3 F13 pour SA et niveaux DD ; n’est pas le moteur de calcul de référence. Arrondis de prix, exposition nominale et dates mutables ne sont pas repris. |
| U Versions et annotations | Décisions précédentes puis v0.3 annotée : B14 supprimé, récurrence des gains, vente du restant. La version1 ferme les points contradictoires.                |
| ARCH MOM US 001 v1.0      | Décisions PE-01 PE-02, achat limite, risque agrégé coûts, flux complets, précision du backtest et critères de qualification.                                 |
| E1 et E2                  | Fidelity ATR et RSI : définitions des indicateurs ; aucun seuil de performance déduit.                                                                       |
| E3 et E4                  | SEC EDGAR pour publications et temporalité ; MSCI Quality comme contexte uniquement. Les scores internes ne reproduisent pas un rating propriétaire.         |

## Références publiques conservées

Ces références de définition ont été utilisées dans les versions antérieures et le dossier d’architecture. Les tarifs et droits externes ne sont pas gelés par cette spécification ; les règles courantes du compte restent à vérifier à la mise en service.

https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/atr

https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/RSI

https://www.sec.gov/search-filings/edgar-application-programming-interfaces

https://www.msci.com/indexes/group/quality-indexes

## Historique de la référence

La version 1.0 conserve les identifiants MAR TYP TEC CON BON ENT MOM FON TG EXP et EXE et MM-001 à MM-007 ; elle ajoute MM-008 et MM-009. Elle remplace les taux DU permanents, R_palier de progression, les mentions de gel suspendu, le terme B14 et le stop marché simulé initial. Les équivalents de screener, seuils quantitatifs et options désactivées restent explicitement définis. Les performances et montages IBKR sont à qualifier, sans arbitrage métier résiduel implicite.
