Version 1.1 révision 9 | 15 décembre 2026 | SPEC MOM US 001 | Référence fonctionnelle pour développement et backtest

# Objet du document

Cette spécification définit les comportements retenus pour sélectionner les titres, déclencher les entrées, dimensionner le risque et gérer les positions de la stratégie NOAM. La version 1.1 remplace la version 1.0 du 23 octobre 2026. Elle intègre toutes les décisions du propriétaire prises depuis (DEC 01 à DEC 06 du 26 au 30 octobre, D07 à D37 des 11 et 12 décembre), le catalogue des scans de sélection et la séparation entre **hard rules** du compte et règles de la stratégie.

Le périmètre est une stratégie long momentum sur actions américaines, avec sélection par scans, signaux en cinq minutes, déclenchement intraday causal et conservation possible sur plusieurs jours ou semaines. Le swing utilise trois tranches ou un stop final unique pour une ou deux actions. Toutes les ventes de 30 % utilisent le restant. La progressive exposure réduit le risque après les pertes. Le short, les autres stratégies et l'application elle-même sont hors du périmètre de ce document (voir `ARCHITECTURE.md` et `STRATEGY_TEMPLATE.md`).

Les définitions et paramètres de cette référence permettent des essais reproductibles. Leur mise sous configuration ne démontre ni rentabilité ni robustesse économique.

| **Référentiel** | **Contenu** |
|---|---|
| Sources métier | S1 Plan de Trading ; S2 Noam_Capture_Merge ; S3 Dashboard WSA ; S4 Définition des scans et formules TC2000 ; ARCH MOM US 001 v1.0 ; journal des décisions du 12/12/2026 r2 |
| Structure | 83 exigences : les 76 de la v1.0 (identifiants conservés) et SCN-001 à SCN-007 (scans) ; algorithmes, contrats et vérifications V01 à V34 |
| Statut | Version 1.1 du 12 décembre 2026 ; référence fonctionnelle pour le développement et le backtest |
| Priorité | Journal des décisions > présente SPEC v1.1 > SPEC v1.0 (historique) |

## Lecture recommandée

Lire d'abord la section 0 (ce qui change en v1.1), les conventions et définitions (sections 1 et 2), puis les exigences par thème. La section 4bis décrit les scans. Les sections 13 à 19 donnent les contrats, algorithmes, vérifications et profils. La section 20 liste les points qui restent à confirmer : ils sont tous paramétrés et ont une valeur par défaut explicite, aucun n'est laissé à l'interprétation du développeur.

# 0 Modifications de la version 1.1

| **Réf.** | **Sujet** | **v1.0** | **v1.1** | **Exigences touchées** |
|---|---|---|---|---|
| DEC 01 | Formule d'extension | X50 = (C − SMA50) / ATR14 | EXT50 = ((C − SMA50)/SMA50 × 100) / ((ATR14/C) × 100) | MOM-004, TG-005, TG-009 |
| DEC 05 | Seuil d'extension à l'achat | X50 > 5 obligatoire | **EXT50 < 5** obligatoire (« on achète avant la surextension ») | MOM-004 |
| DEC 02, DEC 03 | Power Consolidation | — | NR7 strict ; volume de la séance > 90 000 | SCN-004 |
| D37 (DEC 04) | RVOL | Moyenne sur 20 séances | **RVOL = 100 × V / AVGV50** en % | ENT-001, ENT-002 |
| D26 | ATR14 | Wilder | **Moyenne simple (SMA) du True Range sur 14 séances** (TC2000) | Section 2, ENT-003, MOM-004, SA |
| D27, D34 | Force relative | Ligne RS > MM50 ascendante | **RS25 > 0** obligatoire ; RSL > MM50 ascendante **optionnelle** (désactivée) | MOM-001 |
| D13 | Instruments | Actions + ETF autorisés | Actions ordinaires et ADR **NYSE et Nasdaq** ; aucun ETF négocié | MAR-001 |
| D25 | Hard rules | Exigences d'exposition | EXP-001 à EXP-005 deviennent les **hard rules HR-01 à HR-05**, globales et indépendantes des stratégies ; EXP-006 devient un paramètre de la stratégie | EXP-001 à EXP-006 |
| D25 | Free trade | Stops « au moins à l'entrée » | Confirmé : tous les stops **≥** entrée (break-even inclus) | EXP-001 |
| D29, D30, D35, D36 | Scans | Rendements absolus [100, 70, 30, 20] % | Catalogue Noam : socle, 6 scans Weekly, Gap ≥ 2 %, Power ; validité 5 séances ; EP et Live désactivés | MOM-005, SCN-001 à SCN-007 |
| D28 | Prises de profit d'extension | X50 = 8, 9, 10, 11 | EXT50 (DEC 01) = 8, 9, 10, 11 ; 30 % du restant à chaque palier | TG-005 |
| D21, D24 | Coûts | IBKR Tiered, spread 10 pb + slippage 5 pb | **1,5 USD par ordre exécuté** ; slippage par palier de liquidité | EXE-004 |
| D23, D62 | Découpage des périodes | 60 / 20 / 20 % | Échauffement 252 séances ; entraînement 2018–2022 ; test 2023–2024 ; validation verrouillée 2025–2026 ; paramétrable | EXE-008 |
| D12 | Permission exceptionnelle | Active en recherche | **Codée, désactivée par défaut** dans tous les profils | MM-009, section 18 |
| D31 | Événements | Sources à qualifier | Earnings : dates réelles EDGAR 8-K item 2.02 ; macro : calendrier officiel 2016–2026 | EXP-003 à EXP-005 |
| D19 | Devise | USD | USD ; conversion affichée avec un taux saisi | MM-001 |
| — | Fondamentaux | Classement Quality Growth | Calculés en phase P2 ; en V1, Quality et Growth valent INCONNU (50 au classement) | FON-001 à FON-009 |
| D41 | Harmonisation | ADR ≥ 4 | ADR20 > 4 (strict, comme les scans et la formation) | MOM-003 |
| D39 (r2) | Rétention des candidats | — | **Hystérésis** : entrée par un scan Weekly (≥ 90), maintien à percentile(MOM) ≥ 80 avec le socle, vérifié en fin de semaine ; 20 séances max sans redétection | SCN-006 |

# 1 Conventions et template des exigences

Chaque exigence suit le même schéma. DOIT et NE DOIT PAS expriment une obligation du profil actif. PEUT exprime une option ou un bonus ; une option activée possède elle aussi une règle déterministe.

| **Champ** | **Règle de rédaction** |
|---|---|
| Identifiant et objet | Identifiant unique stable, préfixé par thème. Une modification de seuil conserve l'identifiant et change la version. |
| Thème et hiérarchie | Thème > sous-thème > sous-sous-thème. Les niveaux inutilisés sont omis. |
| Description | Sujet explicite + doit, ne doit pas ou peut + comportement mesurable + condition éventuelle. |
| Paramètres | Nom stable, unité ou type, valeur par défaut et traitement des bornes. |
| Timeframe et évaluation | Unité de calcul et instant auquel le résultat devient disponible. |
| Source et statut | S = origine formation ; V = décision du propriétaire ; P = formalisation quantitative. « v1.1 » signale une modification de cette version. |
| Vérification | Exemple d'acceptation ou de rejet pour les tests du moteur. |

## Logique de décision

Les filtres obligatoires activés sont combinés par ET. Les scans sont réunis par OU (section 4bis). Les branches d'entrée sont combinées par OU ; une seule entrée est autorisée par symbole à la fois. Un score ou bonus ne compense jamais un filtre obligatoire échoué. Chaque évaluation retourne VRAI, FAUX, INCONNU ou NON_APPLICABLE. INCONNU sur un filtre obligatoire bloque l'entrée ; un score fondamental inconnu suit FON-009.

Tous les paramètres sont variables, typés et versionnés. Dans l'application, ils sont portés par le fichier de stratégie (`strategies/noam_breakout_long/strategy.yaml`) ou, pour les hard rules, par `config/hard_rules.yaml`. Toute modification d'un seuil ou d'une politique change la version de configuration.

## Hard rules et règles de stratégie

Les **hard rules** (HR-01 à HR-05, section 7) sont des règles du compte. Elles s'appliquent à toutes les stratégies, en backtest comme en live, et sont modifiables uniquement dans la configuration du compte. Une stratégie peut les durcir, jamais les assouplir. Toutes les autres exigences de ce document sont des règles de la stratégie NOAM.

## Périmètre fonctionnel et architecture

Interactive Brokers est le courtier retenu ; Python calcule et automatise ; l'interface est une application Flutter. Ce document impose les comportements ; `ARCHITECTURE.md` décrit les composants. TC2000, TradingView, les captures d'écran et les échanges avec des assistants ne sont pas des dépendances du moteur.

# 2 Définitions communes et profil initial

| **Terme** | **Définition normative** |
|---|---|
| 1D et 1W | Séance quotidienne et semaine de marché closes. Les calculs d'entrée quotidiens utilisent D−1. Une fenêtre de n séances ignore les jours sans cotation. |
| Notation TC2000 | C, O, H, L, V : clôture, ouverture, plus haut, plus bas, volume de la séance. Cn : valeur n séances avant (C21 = clôture 21 séances avant). AVGCn, AVGVn : moyenne simple sur n séances de C ou V. |
| Prix et volume (r4, D44, D45) | OHLC de séance normale (09 h 30 – 16 h 00 New York) avec la **clôture officielle** (enchère de clôture), mêmes ajustements de splits au même instant. Source : day_aggs Massive jusqu'au 2026-12-04 (OHLC vérifiés conformes à la séance normale) ; reconstruction depuis la minute à partir du 2026-12-07. Deux volumes daily, en actions (décimaux possibles) : **V** = volume consolidé de toute la journée (day_aggs, comme TC2000), utilisé pour les scans, AVGVn et le volume en dollars ; **V_RTH** = somme des barres minute de 09 h 30 à 16 h 00, utilisé pour le RVOL. Prix négociables distincts des séries analytiques. |
| ATR14 (v1.1, D26) | True Range = max(H − L, abs(H − C1), abs(L − C1)). **ATR14 = moyenne simple des 14 derniers True Range** (défaut TC2000). Remplace le lissage de Wilder de la v1.0 dans toutes les exigences. |
| MM et EMA | MM = SMA des clôtures sauf mention explicite. EMA : coefficient 2 / (n+1), initialisée par SMA sur n clôtures. |
| ADR20 | Moyenne sur 20 séances closes de 100 × (H / L − 1), en %. L ≤ 0 : invalide. |
| EXT50 (v1.1, DEC 01) | EXT50 = ((C − AVGC50) / AVGC50 × 100) / ((ATR14 / C) × 100). En séance, C est remplacé par le dernier prix et AVGC50, ATR14 sont ceux de D−1. |
| RSL et RS25 (v1.1, D27) | RSL = C / C_SPY (ligne de force relative, SPY comme proxy du S&P 500). RS25 = ((RSL / RSL25) − 1) × 100 : surperformance du titre sur 25 séances, en %. |
| PERFn et MOM | PERFn = 100 × (C − Cn) / Cn. MOM = (C − C21)/C21 + (C − C63)/C63 + (C − C126)/C126. 1M = 21, 3M = 63, 6M = 126 séances (D29). |
| RVOL (v1.1, D37 ; r4, D45) | RVOL = 100 × V / AVGV50, en %. En séance, numérateur = volume cumulé depuis 09 h 30, prémarket exclu ; dénominateur = moyenne de **V_RTH** sur les 50 séances closes précédentes, pour comparer des volumes de même périmètre. |
| NR7 (DEC 02) | (H−L < H1−L1) ET (H−L < H2−L2) ET … ET (H−L < H6−L6). Toute égalité échoue. |
| Gap (D30) | gap_pct = 100 × (O / C1 − 1), avec O = ouverture officielle de la séance normale. |
| R_prix et R_monétaire | R_prix = entrée moins stop final ; R_monétaire = risque initial réel des tranches et coûts estimés, figé. Résultat r = PnL net du trade / R_monétaire. Les seuils 1R 2R 3R utilisent R_prix ; la progressive exposure utilise r. |
| J1 à J4 | J1 est la séance de première exécution. J4 est la quatrième séance de détention, indépendamment des week-ends. |
| LOD | Plus bas de séance normale observé jusqu'au signal ; jamais le plus bas de la séance entière calculé a posteriori. |
| Percentile | Pour N valeurs valides, percentile = 100 × (rang moyen croissant − 1) / (N − 1). N < 2 : inconnu. Population : univers du jour défini par MAR-001 (D29). |
| Pairs fondamentaux | Même secteur et même date d'information, dans l'univers historique d'actions. Au moins 20 observations par métrique ; sinon score inconnu. Financials exclus et marqués non comparables. |

Pour RSI14, les gains et pertes sont calculés sur les variations de clôture et lissés selon Wilder (inchangé). Une période initiale de 252 séances est nécessaire aux filtres longs (MM200, plus haut 52 semaines, PERF126) ; aucun signal n'est éligible avant disponibilité de toutes les métriques requises.

## Profil de référence

Le profil de référence active : la sélection par scans (section 4bis) avec rétention par hystérésis (SCN-006), la progressive exposure défensive, le SA sans terme B14, EXT50 < 5, RS25 > 0 et Prix > VWAP. HH HL, pente des moyennes, contraction des amplitudes, corps et volumes restent des bonus non éliminatoires de poids nul initial. Prix au-dessus de MM20 MM50 MM200, alignement, RSI, rating de momentum, ADR et présence de base sont obligatoires. Les branches IPO, nouveau bull market et EP restent désactivées ; toutes les entrées sont traitées en SWING. La permission exceptionnelle MM-009 est codée et désactivée (D12). Les signaux simultanés sont classés par Quality Growth (inconnu en V1, donc 50), puis rating de momentum, puis instrument_id.

# 3 Décisions intégrées

## 3.1 Décisions de la version 1.0 (rappel)

| **Réf** | **Décision** |
|---|---|
| A01 | Potentiel : distance entrée–stop ≤ 60 % de l'ATR. ENT-003. |
| A02 | Filtre Prix > VWAP activé. ENT-004. |
| A03 | u = 0 ; formule SA et métriques en section 14. |
| A04 | START, DD1 à DD4 ; baisse après deux pertes ou dette 4R ; retour +6R et trois gains ; permission exceptionnelle unique MM-009. |
| A05 | Ventes de 30 % du restant ; 100 → 70 → 49 ; stops jamais abaissés ; reliquat sous stop et sortie MM20. |
| A06 | Détecteurs POSITION TG-007 à TG-009 définis ; POSITION inactif tant qu'aucune branche n'est activée. |
| A07 | **Remplacée en v1.1** par DEC 01 et DEC 05 (EXT50 < 5). |
| A08 | EP, IPO, bull désactivés ; traction faux. |
| A09 | Entrée OR au plus tôt après cinq minutes. |
| A10 | Stop au LOD courant dans tous les scénarios. |
| A11 | Seuils quantitatifs retenus ; efficacité à évaluer au backtest. |

## 3.2 Décisions de la version 1.1

| **Réf** | **Décision** |
|---|---|
| DEC 01 | Formule d'extension de la formation conservée exactement (EXT50). |
| DEC 02, DEC 03 | Power Consolidation : NR7 strict, volume de la séance > 90 000 titres. |
| DEC 04, D37 | RVOL = 100 × V / AVGV50, en pourcentage, sur données journalières. |
| DEC 05 | Achat seulement si EXT50 < 5. |
| DEC 06 | Coûts fixes lourds acceptés sur 10 kUSD ; portefeuilles plus gros visés à terme. |
| D12 | MM-009 codée, désactivée par défaut. |
| D13 | Actions ordinaires et ADR, NYSE et Nasdaq ; ni ETF, ni warrants, ni SPAC. |
| D15 | Santé du marché = SA de la section 14. |
| D19, D21 | Compte en USD ; commission 1,5 USD par ordre exécuté. |
| D23 | Périodes : échauffement 252 séances, exploration 2018–2024, verrouillée 2025–2026, modifiables. Remplacée par D62. |
| D62 | Trois périodes : échauffement 252 séances, entraînement 2018–2022, test 2023–2024 (runs comptés comme essais), validation 2025–2026 verrouillée ; modifiables, sans chevauchement. |
| D24 | Slippage par palier de liquidité. |
| D25 | Hard rules HR-01 à HR-05 ; free trade = tous les stops ≥ entrée. |
| D26 | ATR14 en moyenne simple. |
| D27, D34 | RS25 > 0 obligatoire ; RSL > MM50 optionnelle. |
| D28 | 30 % du restant à chaque palier EXT50 = 8, 9, 10, 11. |
| D29 | 1M/3M/6M = 21/63/126 séances ; top 10 % = percentile ≥ 90 sur l'univers ; plus haut 52 semaines sur 252 séances, High, égalité incluse ; découverte > 1 USD ; achat > 5 USD et 20 M$/jour. |
| D30, D36 | Gap à l'ouverture officielle ; scan Gap ≥ 2 %, paramétrable ; EP et scans en séance hors V1. |
| D31 | Earnings EDGAR 8-K 2.02, heure inconnue = avant ouverture ; calendrier macro officiel. |
| D35 | Un titre retenu par un scan reste candidat une semaine (5 séances). |
| D39 | Rétention avec hystérésis dans le profil de référence (SCN-006). |
| D40 | SC-W05 RS New High : nouveau plus haut de la ligne RSL sur 21 séances, égalité incluse. |
| D41 | ADR20 > 4 strict dans les scans et les filtres d'achat. |
| D42 | Deux formules d'extension conservées, chacune là où Noam l'utilise : formule du Dashboard pour le SPY (SA), DEC 01 pour les actions. |
| D43 | Validité des scans quotidiens : Gap = la séance du gap uniquement ; Power Consolidation = 5 séances. |
| D44 | Source du daily : OHLC de day_aggs jusqu'au 2026-12-04 (conformes à la séance normale et à la clôture officielle, vérifié sur 2018-01 et 2026-11) ; reconstruction depuis la minute à partir du 2026-12-07. |
| D45 | Deux volumes : V consolidé (day_aggs) pour les scans, AVGVn et le volume en dollars ; V_RTH (minute) pour le RVOL. La barre minute de 16:00 n'est pas utilisée pour les signaux ni les déclenchements de stop intraday. |
| D52 | Titre sans date d'earnings connue : entrée non bloquée (marquée earnings_unknown) ; variante bloquante pour comparaison. |
| D53 | Annonce horodatée pendant la séance : traitée comme avant l'ouverture pour HR-05. |

# 4 Exigences Marché

## MAR-001 Instruments

**Hiérarchie** Marché > Univers > Instruments

**Description** Le système **doit** sélectionner uniquement des actions ordinaires et des ADR cotés au NYSE ou au Nasdaq, en USD. Il **doit** exclure les ETF, ETN, warrants, droits, SPAC, actions de préférence, OTC, ainsi que les ventes à découvert et options. Les séries SPY, QQQ, IWM et VIX sont utilisées comme données de marché uniquement, jamais négociées par cette stratégie.

**Paramètres variables** exchanges : liste = [NYSE, NASDAQ] ; security_types : [common, adr] ; include_etf : faux ; universe_mode : point-in-time, radiés inclus jusqu'à leur radiation.

**Timeframe et évaluation** 1D ; constitution de l'univers avant chaque séance.

**Source et statut** S1 Marché ; v1.1 : D13. | V

**Vérification** Une action Nasdaq est admissible ; un ETF, un titre OTC ou un warrant est rejeté ; un titre radié en 2019 fait partie de l'univers de 2018.

## MAR-002 Négociabilité

**Hiérarchie** Marché > Univers > Négociabilité

**Description** Le système **doit** exiger, pour un achat, un prix ≥ 5 USD et un volume en dollars moyen ≥ 20 M USD par jour. Il **doit** vérifier en live les permissions effectives du compte IBKR, la négociabilité du contrat et le spread ; il **doit** bloquer une entrée pendant une suspension ou si le titre n'est pas achetable par ce compte, en conservant la protection des positions existantes. En backtest, le contrôle de spread est remplacé par le modèle de slippage d'EXE-004.

**Paramètres variables** price_min : USD = 5 ; dollar_volume_min : USD/j = 20 M ; liquidity_window : séances = 20 ; dollar_volume : moyenne de C × V ; spread_max : points de base = 30 (live) ; contract_permission_required : vrai (live).

**Timeframe et évaluation** 1D pour la liquidité ; cotations courantes pour le spread en live.

**Source et statut** Complément automatisation ; v1.1 : D29. | V

**Vérification** Un volume en dollars moyen de 19 M est rejeté ; un prix de 4,99 USD est rejeté ; en live, un spread de 35 pb bloque l'entrée.

## MAR-003 Séance

**Hiérarchie** Marché > Calendrier > Séance

**Description** Le système **doit** utiliser le calendrier NYSE et le fuseau America/New_York. Il **doit** rechercher les entrées après formation de l'opening range et avant l'heure limite. Il **doit** autoriser la conservation overnight des positions.

**Paramètres variables** opening_range : minutes = 5 ; last_entry_before_close : minutes = 30 ; overnight : vrai.

**Timeframe et évaluation** Intraday ; heures normales, séances écourtées incluses.

**Source et statut** S1 Entrées ; S2 p 8 ; décision U1. | V

**Vérification** Aucune entrée à 09 h 34 ; une entrée à 09 h 35 **peut** être examinée ; un jour de séance écourtée (clôture 13 h 00), aucune entrée après 12 h 30.

# 4bis Exigences Scans de sélection (nouvelles en v1.1)

Les scans détectent des candidats. Un scan ne vaut jamais autorisation d'achat : tous les filtres obligatoires des sections 8 et 9 s'appliquent ensuite. Dans un scan, les conditions sont reliées par ET ; les scans sont réunis par OU, dédupliqués par instrument_id, en conservant tous les identifiants de scans satisfaits.

## SCN-001 Socle des scans Weekly

**Hiérarchie** Scans > Weekly > Socle

**Description** Les scans Weekly SCN-002 **doivent** partager le socle suivant, évalué sur les données daily closes de la dernière séance de la semaine : C > 1 USD ; ADR20 > 4 ; C > AVGC20 > AVGC50 > AVGC200 ; AVGV90 > 500 000.

**Paramètres variables** price_min_discovery : USD = 1 ; adr_min : % = 4 (strict) ; ma_periods : [20, 50, 200] SMA ; avg_volume_window : 90 ; avg_volume_min : 500 000 actions.

**Timeframe et évaluation** 1W : après la clôture de la dernière séance de la semaine, sur données daily.

**Source et statut** S4 captures TC2000 ; note d'impact ; v1.1 : D29. | S

**Vérification** C = 0,95 USD échoue ; ADR20 = 4,00 échoue (strict) ; AVGC20 = AVGC50 échoue.

## SCN-002 Scans Weekly

**Hiérarchie** Scans > Weekly > Catalogue

**Description** Le système **doit** calculer chaque semaine les six scans suivants, chacun = socle SCN-001 ET sa condition propre. Les rangs sont des percentiles calculés sur tout l'univers MAR-001 du jour, jamais sur les seuls titres déjà filtrés.

| **ID** | **Scan** | **Condition propre** |
|---|---|---|
| SC-W01 | 1M top 10 % | percentile(PERF21) ≥ 90 ET percentile(MOM) ≥ 90 |
| SC-W02 | 3M top 10 % | percentile(PERF63) ≥ 90 ET percentile(MOM) ≥ 90 |
| SC-W03 | 6M top 10 % | percentile(PERF126) ≥ 90 ET percentile(MOM) ≥ 90 |
| SC-W04 | MOM 1-3-6 top 10 % | percentile(MOM) ≥ 90 |
| SC-W05 | RS New High | percentile(MOM) ≥ 90 ET RSL ≥ max(RSL sur les 21 dernières séances, séance courante incluse) |
| SC-W06 | New 52 week high | H ≥ max(H sur les 252 dernières séances, séance courante incluse) |

**Paramètres variables** rank_threshold : percentile = 90 (≥) ; rank_population : univers MAR-001 du jour ; perf_windows : [21, 63, 126] ; rs_new_high_window : 21 ; high52_window : 252 ; high_field : High ; equality : incluse.

**Timeframe et évaluation** 1W ; après la clôture de la dernière séance de la semaine.

**Source et statut** S4 ; v1.1 : D29 ; SC-W05 harmonisé avec D27 (ligne RSL). | V

**Vérification** Avec le même socle, SC-W01 à SC-W03 et SC-W05 sont inclus dans SC-W04 : l'union ne change pas, mais les étiquettes de scan sont conservées. Un titre dont le High égale son plus haut sur 252 séances satisfait SC-W06.

## SCN-003 Scan Gap Up

**Hiérarchie** Scans > Séance > Gap Up

**Description** Le système **doit** détecter à l'ouverture officielle les titres satisfaisant : C1 > 1 USD ; ADR20 > 2,5 ; C1 > AVGC50 > AVGC200 ; AVGC20 > AVGC50 > AVGC200 ; AVGV90 > 500 000 ; gap_pct ≥ 2. Les moyennes et l'ADR sont ceux de D−1. Le titre devient candidat de la séance dès 09 h 30 ; aucune entrée avant 09 h 35. Les candidats Gap ne sont pas ajoutés à la watchlist figée du SA (section 14).

**Paramètres variables** gap_min_pct : 2 (≥, modifiable dans la stratégie) ; gap_reference : ouverture officielle ; adr_min : 2,5 (strict) ; premarket_variant : désactivée (P3, nécessite un flux prémarket horodaté) ; valid_sessions : 1 (séance du gap, D43).

**Timeframe et évaluation** À 09 h 30 New York, sur l'ouverture officielle de la séance.

**Source et statut** S4 (intention O ≥ C1 × 1,05) ; v1.1 : D30, D36 (seuil abaissé à 2 %). | V

**Vérification** C1 = 50,00 et O = 51,00 : gap = 2,00 %, détecté. O = 50,99 : gap = 1,98 %, non détecté.

## SCN-004 Scan Power Consolidation

**Hiérarchie** Scans > Après clôture > Power Consolidation

**Description** Le système **doit** détecter chaque soir les titres satisfaisant : C > 1 USD ; ADR20 > 4 ; C > AVGC20 > AVGC50 > AVGC200 ; percentile(MOM) ≥ 90 ; V > 90 000 (volume de la séance) ; NR7 strict.

**Paramètres variables** price_min_discovery : 1 ; adr_min : 4 (strict) ; volume_min_session : 90 000 ; nr_window : 7 ; equality : échoue.

**Timeframe et évaluation** 1D ; après chaque clôture.

**Source et statut** S4 ; DEC 02, DEC 03. | V

**Vérification** Une amplitude du jour égale à celle de l'une des six séances précédentes échoue ; AVGV90 n'intervient pas dans ce scan.

## SCN-005 Scan EP Catalyst

**Hiérarchie** Scans > Après clôture > EP Catalyst

**Description** Le scan EP Catalyst **doit** rester désactivé en V1. Sa définition est conservée pour une activation future : C > 1 ; ADR20 > 4 ; V > 2 × AVGV20 ; hausse de clôture > 2 × ADR20 ; C × AVGV20 > 1 M USD ; C > AVGC200 ; COUNTTRUE(C < AVGC20, 40) > 0 ; C > O ou C > (H + L) / 2. Un résultat de ce scan ne prouve pas un catalyseur (TYP-002).

**Paramètres variables** enabled : faux.

**Timeframe et évaluation** 1D ; après clôture.

**Source et statut** S4 ; note d'impact ; v1.1 : D30 (hors V1, gardé en mémoire). | V

**Vérification** Avec enabled = faux, aucun candidat ne porte l'étiquette SC-E02.

## SCN-006 Validité et rétention des candidats

**Hiérarchie** Scans > Registre des candidats > Validité

**Description** Le registre des candidats **doit** appliquer une **rétention avec hystérésis** : le seuil pour entrer est plus exigeant que le seuil pour rester, afin de garder les leaders qui consolident sans faire entrer et sortir un titre pour une différence insignifiante.

1. **Entrée** : un titre entre dans la cohorte Weekly lorsqu'il est détecté par un scan SCN-002 (percentile ≥ 90 selon le scan, ou nouveau plus haut 52 semaines). Il devient candidat pour les 5 séances de la semaine suivante.
2. **Maintien, vérifié à chaque recalcul Weekly** (après la dernière séance de la semaine) : un membre non redétecté reste dans la cohorte une semaine de plus si le socle SCN-001 est toujours vrai **et** percentile(MOM) ≥ 80. Sinon, il sort à cette fin de semaine.
3. **Âge maximum** : un titre maintenu uniquement par l'hystérésis sort après 20 séances sans nouvelle détection par un scan. Toute nouvelle détection remet ce compteur à zéro ; un leader redétecté chaque semaine reste donc candidat.
4. **En semaine** : l'appartenance à la cohorte ne change pas, mais la validation technique (filtres obligatoires des sections 8 et 9) **doit** être recalculée chaque soir et n'est valable que pour la séance suivante (CON-004). Un titre qui casse sa MM50 un mercredi n'est plus ACTIONNABLE le jeudi ; il reste dans la cohorte jusqu'à la vérification de fin de semaine.

Les candidats des scans quotidiens ont une validité fixe (D43) : un titre détecté par SCN-003 Gap n'est candidat que pour la séance du gap ; un titre détecté par SCN-004 Power Consolidation reste candidat pendant les 5 séances qui suivent sa détection, ce qui fait la jonction avec le recalcul Weekly suivant où l'hystérésis prend le relais. Il sort ensuite s'il n'est pas redétecté ou entré dans la cohorte Weekly.

La variante sans hystérésis (sortie systématique après 5 séances sans redétection) reste disponible pour comparaison.

**Paramètres variables** retention_mode : hysteresis (défaut) | fixed ; weekly_valid_sessions : 5 ; hysteresis_keep_rank_min : percentile(MOM) ≥ 80 ; hysteresis_keep_requires_base : socle SCN-001 ; hysteresis_check : fin de semaine ; hysteresis_max_sessions_without_detection : 20 ; gap_valid_sessions : 1 (séance du gap) ; power_valid_sessions : 5 ; technical_revalidation : chaque soir.

**Timeframe et évaluation** Après chaque clôture pour la validation technique ; après la dernière séance de la semaine pour l'entrée, le maintien et la sortie de la cohorte.

**Source et statut** Complément scans v0.2 ; D35 ; question du propriétaire et proposition de Claude du 12/12 ; v1.1 r2 : D39 (hystérésis intégrée au profil de référence). | V

**Vérification** Voir V33 et V34.

## SCN-007 Scans en séance (Live Market Scan)

**Hiérarchie** Scans > Séance > Live

**Description** Le Live Market Scan **doit** rester désactivé en V1. Il est décrit pour une activation future : recherche en séance, hors watchlist, de titres réunissant tendance haussière puissante, prix au-dessus des MM, momentum, RS en hausse, ADR > 4 %, extension faible et breakout d'une consolidation avec baisse des volumes et contraction de la volatilité, puis critères de timing RVOL et potentiel ATR. Un titre ne **doit** jamais devenir achetable sur son seul volume.

**Paramètres variables** enabled : faux.

**Timeframe et évaluation** Intraday (futur).

**Source et statut** S4 ; v1.1 : D30 et mémo du 12/12. | V

**Vérification** Avec enabled = faux, aucun candidat n'est ajouté en séance hors SCN-003.

# 5 Exigences Type de Trade

## TYP-001 Priorité

**Hiérarchie** Type de Trade > Classification > Priorité

**Description** Le système **doit** figer le type avant l'entrée. Il **doit** choisir SWING si le titre est une biotech ou si le mode traction est actif ; sinon POSITION si au moins un signal activé et valide de type EP majeur, sortie de base IPO ou nouveau bull market existe ; sinon SWING. Une branche désactivée ne **doit** pas influencer le type. Dans le profil de référence v1.1, toutes ces branches sont désactivées : tous les trades sont SWING.

**Paramètres variables** traction_mode : faux ; biotech_codes : liste sectorielle versionnée ; ep_branch_enabled : faux ; ipo_branch : faux ; bull_branch : faux.

**Timeframe et évaluation** Préentrée.

**Source et statut** S1 Type de trade ; S2 p 13. | S

**Vérification** EP désactivé ne donne pas POSITION ; en V1 tous les trades sont SWING.

## TYP-002 Episodic Pivot

**Hiérarchie** Type de Trade > Classification > Episodic Pivot

**Description** Si la branche EP est activée dans un profil qualifié, le système **doit** marquer EP majeur uniquement si un catalyseur public horodaté est associé à un gap et une participation suffisants. Sans donnée de catalyseur, il **doit** produire INCONNU. La branche **doit** rester désactivée en V1.

**Paramètres variables** ep_branch_enabled : faux ; ep_gap_min : % = 8 ; ep_rvol_day_min : ratio = 2 ; ep_age_max : séances = 3 ; catalyst_required : vrai.

**Timeframe et évaluation** Gap à l'ouverture ; RVOL courant.

**Source et statut** S1 EP Catalyst. | P

**Vérification** Un gap de 9 % sans catalyseur connu ne suffit pas.

## TYP-003 IPO et marché haussier

**Hiérarchie** Type de Trade > Classification > IPO et marché haussier

**Description** Le système **peut** activer les branches IPO et nouveau bull market lorsque leurs détecteurs sont configurés. Il **doit** les maintenir désactivées en V1.

**Paramètres variables** ipo_branch : faux ; bull_branch : faux ; ipo_age_max : séances = 252 ; base_min : séances = 10.

**Timeframe et évaluation** 1D.

**Source et statut** S1 Type de trade ; A08. | P

**Vérification** Une IPO sans MM200 ne reçoit pas une exemption implicite.

# 6 Exigences Money Management

## MM-001 Risque de base

**Hiérarchie** Money Management > Budget > Risque de base

**Description** Le système **doit** calculer le budget autorisé à partir de l'equity courante avant ordre et du taux du niveau défensif START ou DD. Il **doit** appliquer SA puis le plafond de MM-005. Il **doit** distinguer ce budget, le risque monétaire effectivement engagé, R_prix pour la gestion et le résultat normalisé r de MM-008. Tous les montants sont en USD ; l'interface **peut** afficher une conversion avec un taux saisi.

**Paramètres variables** initial_capital : USD = 28 000 (profil de référence ≈ 25 000 €, r9, D76 ; 10 000 et 50 000 en information) ; start_risk_pct : % = 1 ; equity_basis : equity courante valide ; levier = 1 ; display_fx_rate : saisi, affichage seulement.

**Timeframe et évaluation** Avant chaque ordre.

**Source et statut** Décisions utilisateur ; ARCH chapitres 10 à 12 ; v1.1 : D19. | V

**Vérification** Avec 10 000 USD et 1 %, le budget de base vaut 100 USD.

## MM-002 Indicateurs

**Hiérarchie** Money Management > Situational Awareness > Indicateurs

**Description** Le système **doit** calculer VIX, position des proxys SPY QQQ IWM par rapport à SMA20, extension SPY à SMA50, gap SPY, part de watchlist en hausse, part de Top10 en hausse et état Holdings, selon la section 14. Le Top10 **doit** provenir de la watchlist ACTIONNABLE complète figée avant l'ouverture.

**Paramètres variables** market_proxies : [SPY, QQQ, IWM] ; vol_leaders_n : 10 ; top10_scope : ACTIONNABLE figé avant ouverture ; market_extension_proxy : SPY ; gap_proxy : SPY ; atr : ATR14 en SMA (D26).

**Timeframe et évaluation** 1D clos D−1 pour MM20, MM50 et ATR ; VIX courant ; données de séance pour les parts en hausse et le RVOL ; évaluation au pas d'une minute.

**Source et statut** S1 routine SA ; S3 Dashboard F3 F13 ; D01 ; v1.1 : D15, D26. | V

**Vérification** L'instantané de 09 h 45 ne contient aucune valeur de clôture du jour.

## MM-003 Décision du risque

**Hiérarchie** Money Management > Situational Awareness > Décision du risque

**Description** Le système **doit** calculer la note et le nombre de conditions défavorables selon la section 14. Il **doit** appliquer SA = 0,25 avec au moins deux conditions défavorables, 0,5 avec une, 1,5 si aucune n'est présente et que les trois proxys sont favorables avec extension SPY < 5 et note ≥ 3, sinon 1. Une donnée obligatoire inconnue ou périmée **doit** bloquer l'entrée. NO_TRADE **doit** rester une interdiction indépendante.

**Paramètres variables** sa_enabled : vrai ; VIX défavorable : > 20 ; proxys favorables : au moins 2 sur 3 ; extension SPY défavorable : ≥ 5 ; note défavorable : < 1,5 ; note agressive : ≥ 3 ; u : 0.

**Timeframe et évaluation** Avant ouverture et avant nouvelle entrée.

**Source et statut** S3 Dashboard F3 F13 ; v1.1 : D15. | V

**Vérification** VIX 19,58 ; deux proxys favorables ; extension 6,75 ; note 1,25 : deux conditions défavorables donnent SA = 0,25.

## MM-004 États

**Hiérarchie** Money Management > Progressive exposure > États défensifs

**Description** Le système **doit** démarrer à START et utiliser les niveaux START, DD1, DD2, DD3, DD4. Après clôture d'un trade, il **doit** descendre d'un niveau si la dette de pertes atteint 4 R ou après deux trades perdants consécutifs. Dans un niveau DD, il **doit** remonter d'un seul niveau après un cumul net de récupération ≥ 6 R et au moins trois trades gagnants clôturés à ce niveau. La baisse **doit** primer sur la remontée. Au changement ou sur nouveau seuil bas en DD4, il **doit** remettre les compteurs à zéro sans reporter le dépassement. Les taux DU1 DU2 DU3 ne **doivent** pas être utilisés. **Trades à blanc (r9, D76)** : quand un signal qui a passé toutes les hard rules et tous les filtres de la stratégie est refusé uniquement parce que le budget du niveau courant est insuffisant ou que le contrôle des coûts échoue, il est suivi à blanc (chemin à trois stops, aucun capital engagé, marqué `shadow`) ; son r compte pour les compteurs de MM-004 et MM-008. Les signaux refusés pour une autre raison (hard rule, place, exposition) ne comptent pas.

**Paramètres variables** enabled : vrai (D12) ; rates_pct : START=1 ; DD1=0,5 ; DD2=0,25 ; DD3=0,125 ; DD4=0,0625 ; loss_debt_threshold_R : 4 ; consecutive_losses : 2 ; recovery_R : 6 ; recovery_wins : 3 ; shadow_trades_for_counters : vrai (D76).

**Timeframe et évaluation** Après clôture complète ; nouveau niveau applicable à la prochaine entrée.

**Source et statut** PE-01 ARCH chapitre 10 ; v1.1 : D12. | V

**Vérification** Deux pertes à START donnent DD1 ; trois gains totalisant +6 R à DD1 donnent START.

## MM-005 Combinaison et plafond

**Hiérarchie** Money Management > Budget > Combinaison et plafond

**Description** Le système **doit** calculer risque_effectif_pct = min(taux_du_niveau × SA, 2,5 %), puis budget = equity courante × risque_effectif_pct. Si et seulement si MM-009 est activée et autorise un trade exceptionnel, il **doit** employer le taux exceptionnel 2 % avant SA et le plafond 3 % après SA. Les plafonds de cash, de risque agrégé et d'exposition nominale (EXP-006) restent applicables. SA nul ou equity invalide **doit** interdire l'entrée.

**Paramètres variables** normal_cap_pct : 2,5 ; exceptional_rate_pct : 2 ; exceptional_cap_pct : 3 ; order : taux puis SA puis plafond.

**Timeframe et évaluation** Préentrée ; réservation atomique du budget.

**Source et statut** PE-02 ARCH chapitres 11 et 12. | V

**Vérification** START 1 % × SA 0,25 donne 0,25 % ; DD1 0,5 % × SA 1,5 donne 0,75 %.

## MM-006 Trois stops swing

**Hiérarchie** Money Management > Dimensionnement > Trois stops swing

**Description** Le système **doit** tester les quantités entières admissibles. Pour Q ≥ 3, il **doit** affecter q = partie entière de Q/3 à chacun des stops E − D/3 et E − 2D/3, et Q − 2q au stop final E − D, avec D = E − stop_final. Pour Q = 1 ou 2, il **doit** protéger toute la position au stop final. Le dimensionnement **doit** utiliser la somme réelle des risques et des coûts.

**Paramètres variables** quantity_step : 1 ; stop_fractions : [1/3, 2/3, 1] ; allocation : [floor(Q/3), floor(Q/3), Q − 2 floor(Q/3)] ; fallback_if_Q_lt_3 : stop final unique.

**Timeframe et évaluation** Préentrée au prix limite maximal ; contrôle aux prix exécutés.

**Source et statut** Répartition utilisateur ; ARCH chapitre 12. | V

**Vérification** Hors coûts et plafonds : E = 100, stop final = 97, budget = 100 ; Q = 49 se répartit [16, 16, 17] et risque 99 USD.

## MM-007 Quantités et coûts

**Hiérarchie** Money Management > Dimensionnement > Quantités et coûts

**Description** Le système **doit** retenir la plus grande quantité entière satisfaisant risque, coûts, cash mobilisable et exposition, selon MM-006. Un repli technique du SWING vers un stop final unique **doit** être dimensionné sur la distance complète et constituer un profil distinct rebacktesté. Si une seule action excède le budget, aucune entrée n'est créée.

**Paramètres variables** fractional_shares : faux ; leverage : 1 ; min_qty : 1 ; swing_three_stops_min_qty : 3 ; cost_gate : EXE-004.

**Timeframe et évaluation** Préordre puis à chaque exécution partielle.

**Source et statut** S2 p 2 ; complément automatisation. | P

**Vérification** Deux actions autorisées sont protégées par un stop final unique.

## MM-008 Résultats et compteurs

**Hiérarchie** Money Management > Progressive exposure > Résultats et compteurs

**Description** Le système **doit** évaluer un trade après clôture complète. Il **doit** calculer r = PnL réalisé net / R_monétaire initial figé strictement positif. Il ne **doit** pas compter les ventes partielles comme des trades distincts ni inclure apports, retraits ou dividendes dans une série. La dette de pertes **doit** devenir max(0, dette précédente − r). Le cumul de récupération DD **doit** additionner les r depuis l'entrée du niveau. À START, un r positif **doit** incrémenter la série gagnante et son cumul ; un r nul ou négatif **doit** les remettre à zéro. Un résultat positif ou nul **doit** remettre les pertes consécutives à zéro.

**Paramètres variables** result_basis : trade entièrement clos ; result_net : commissions et coûts inclus ; flat_result_breaks_wins : vrai ; neutral_band_R : 0,1 (r9, D76 : un résultat r compris entre −0,1 et +0,1 est « nul », par exemple une sortie au BE ; la dette de pertes utilise r tel quel).

**Timeframe et évaluation** À chaque clôture ; lots ordonnés par trade_id stable.

**Source et statut** ARCH chapitres 10 et 11. | V

**Vérification** +3R puis +2R puis −0,2R donnent cumul gagnant zéro et dette de pertes 0,2R.

## MM-009 Permission exceptionnelle

**Hiérarchie** Money Management > Progressive exposure > Permission exceptionnelle

**Description** Le mécanisme **doit** être codé et **doit** rester désactivé par défaut dans tous les profils (D12) ; il ne s'active que par une configuration identifiée, pour comparaison. Activé, il crée une seule permission à START après au moins sept trades gagnants nets consécutifs, cumulant au moins 19,8 R et provenant d'au moins cinq séances d'entrée distinctes ; il n'autorise son usage qu'avec SA = 1,5, drawdown corrigé des flux ≤ 2 %, aucun autre trade Risky ni ordre d'entrée ; la permission est réservée atomiquement, consommée au premier fill, annulée par une perte ou un résultat nul, et expire à la clôture de la deuxième séance suivant l'acquisition. Après perte du trade exceptionnel, le niveau devient au minimum DD1.

**Paramètres variables** exceptional_enabled : faux (défaut) ; min_wins : 7 ; min_cumulative_R : 19,8 ; min_entry_sessions : 5 ; required_SA : 1,5 ; max_drawdown_pct : 2 ; rate_pct : 2 ; cap_pct : 3 ; expiry_sessions : 2.

**Timeframe et évaluation** À clôture pour acquisition ; avant réservation et envoi pour usage.

**Source et statut** PE-02 ARCH chapitre 11 ; v1.1 : D12. | V

**Vérification** Avec enabled = faux, aucune permission n'est créée. Activé : six gains et 22R ne suffisent pas ; sept gains totalisant 21R sur cinq séances peuvent créer une permission.

# 7 Hard rules du compte (exigences d'exposition)

Les exigences EXP-001 à EXP-005 sont les **hard rules HR-01 à HR-05** (D25). Elles sont globales au compte, indépendantes de la stratégie, configurées dans `config/hard_rules.yaml`, et une stratégie ne peut que les durcir. EXP-006 est un paramètre de la stratégie (section risque).

## EXP-001 Risky trades (HR-01)

**Hiérarchie** Hard rules > Portefeuille > Risky trades

**Description** Le système **doit** limiter à deux les trades risqués simultanés, ordres d'entrée réservés inclus. Un trade est risqué tant qu'au moins une tranche détenue a un stop strictement sous son prix d'entrée ou aucune protection confirmée. Un trade est **free** lorsque tous ses stops confirmés sont ≥ entrée (break-even inclus) ; le nombre de free trades n'est pas limité. Sans slot libre, aucune nouvelle position n'est prise. Le statut **doit** être recalculé à chaque remontée de stop confirmée.

**Paramètres variables** max_risky_trades : 2 ; free_definition : tous les stops confirmés ≥ entrée ; free_gap_risk : toujours présent.

**Timeframe et évaluation** Avant ordre et après chaque événement de position ou de stop.

**Source et statut** S1 Hard rule 1 ; v1.1 : D25. | V

**Vérification** Deux stops à BE et un stop sous E occupent encore un slot risqué ; trois stops à BE libèrent le slot.

## EXP-002 Nouvelles positions (HR-02)

**Hiérarchie** Hard rules > Portefeuille > Nouvelles positions

**Description** Le système **doit** limiter à trois les nouvelles positions ouvertes par séance. Il **doit** compter un trade dès sa première exécution ; les exécutions partielles ne comptent qu'une fois. Une réentrée après clôture **doit** compter comme un nouveau trade.

**Paramètres variables** max_new_positions_day : 3 ; pyramiding : faux ; one_trade_per_symbol : vrai.

**Timeframe et évaluation** Séance New York ; compteur remis à zéro au début de séance.

**Source et statut** S1 Hard rule 2 ; v1.1 : D25. | V

**Vérification** Une réentrée après deux autres ouvertures atteint le plafond de trois.

## EXP-003 Macroéconomie (HR-03)

**Hiérarchie** Hard rules > Événements > Macroéconomie

**Description** Le système **doit** interdire toute nouvelle entrée pendant la séance précédant un événement macro majeur. Il **doit** utiliser un calendrier historisé des annonces FOMC (Fed), CPI (BLS), PCE (BEA) et Jackson Hole, construit à partir des sources officielles pour 2016–2026 puis mis à jour. Il **doit** bloquer les nouvelles entrées si ce calendrier est indisponible.

**Paramètres variables** macro_events : [FOMC, CPI, PCE, JACKSON_HOLE] ; macro_blackout : séance précédente ; block_event_day : faux ; calendar_source : officielle, source de chaque ligne conservée.

**Timeframe et évaluation** Préentrée ; séance précédente au sens du calendrier de marché.

**Source et statut** S1 Hard rule 3 ; v1.1 : D25, D31. | V

**Vérification** Un événement lundi bloque la séance du vendredi précédent ; le jour même de l'événement, les entrées sont autorisées.

## EXP-004 Earnings avant entrée (HR-04)

**Hiérarchie** Hard rules > Événements > Earnings avant entrée

**Description** Le système **doit** interdire une nouvelle entrée si une annonce de résultats est prévue dans les 3 jours calendaires, jour courant inclus. En backtest, il **doit** utiliser les dates réelles d'annonce issues d'EDGAR (8-K item 2.02). Pour un titre sans aucune date d'annonce connue (cas fréquent des ADR, dont les émetteurs déposent des 6-K non classés), l'entrée **n'est pas bloquée** dans le profil de référence (D52) : le trade est marqué `earnings_unknown` dans le journal et ses résultats sont rapportés séparément. La variante « date inconnue → entrée bloquée » reste disponible pour comparaison.

**Paramètres variables** earnings_blackout : jours calendaires = 3 ; boundary : intervalle fermé [maintenant, maintenant + 3 jours] ; source_backtest : EDGAR 8-K 2.02 (6-K des émetteurs étrangers : heuristique à l'étude, inactive) ; unknown_date_blocks : faux (D52 ; variante vrai) ; unknown_flag : earnings_unknown.

**Timeframe et évaluation** Préentrée.

**Source et statut** S1 Hard rule 4 ; v1.1 : D25, D31 ; r5 : D52. | V

**Vérification** Une annonce dans 48 heures bloque l'entrée. Limite connue : la date réelle peut différer de celle annoncée à l'époque (CR-06), approximation acceptée.

## EXP-005 Earnings en portefeuille (HR-05)

**Hiérarchie** Hard rules > Événements > Earnings en portefeuille

**Description** Le système **doit** conserver une position au-delà d'une annonce de résultats si et seulement si son gain latent depuis l'entrée, en pourcentage, est ≥ 3 × ADR20 de D−1. Sinon, il **doit** la clôturer avant l'annonce, à la dernière fenêtre de cotation qui la précède. Une heure d'annonce inconnue, ou un dépôt horodaté pendant la séance, **doit** être traité comme une annonce avant l'ouverture : sortie à la clôture de la veille (D53). Un titre sans date d'annonce connue ne peut pas déclencher cette règle ; c'est la contrepartie de D52, mesurée dans les résultats.

**Paramètres variables** earnings_cushion_adr : 3 ; review_before_close : minutes = 15 ; adr_reference : ADR20 de D−1 ; unknown_time : avant ouverture ; intraday_filing : avant ouverture (D53).

**Timeframe et évaluation** Avant clôture de D−1 pour une annonce avant ouverture de D ; avant clôture de D pour une annonce après clôture de D.

**Source et statut** S1 Hard rule 5 ; v1.1 : D25, D31 ; r5 : D53. | V

**Vérification** ADR = 4 % et gain = 11 % imposent la sortie ; gain = 12 % permet le maintien.

## EXP-006 Exposition nominale (paramètre de stratégie)

**Hiérarchie** Stratégie > Risque > Exposition nominale

**Description** La stratégie **doit** plafonner l'exposition totale et par titre, y compris les free trades, ainsi que le risque au stop agrégé. Elle **doit** réserver les espèces mobilisables et les ressources des ordres en attente. Une hausse de budget ne **doit** pas relever ces plafonds ni autoriser le levier. Ces plafonds ne sont pas des hard rules (D25) : ils figurent dans la section risque de la stratégie.

**Paramètres variables** gross_exposure_max : 100 % equity ; symbol_exposure_max : 20 % equity ; aggregate_stop_risk_max : 3 % equity ; sector_cap_enabled : faux.

**Timeframe et évaluation** Avant ordre ; mark-to-market à chaque événement.

**Source et statut** S1 Free trades ; ARCH chapitre 12 ; v1.1 : D25. | V

**Vérification** Equity 10 000, E 50, D 2,40 et Q 40 donnent tranches 13 13 14 et risque brut 64,80 USD ; 20 % du capital par titre plafonne la position à 2 000 USD, soit exactement 40 actions à 50 USD.

# 8 Exigences Critères techniques

## TEC-001 HH et HL

**Hiérarchie** Critère Technique > Tendance Haussière > Structure de prix > HH et HL

**Description** L'action **peut** recevoir un bonus si les deux derniers sommets pivots confirmés et les deux derniers creux pivots confirmés sont croissants. L'absence de cette structure ne **doit** pas rejeter le titre. Un pivot ne **doit** devenir utilisable qu'après clôture de ses bougies de confirmation à droite.

**Paramètres variables** pivot_left : 2 ; pivot_right : 2 ; structure_window : 60 ; égalité : non croissante.

**Timeframe et évaluation** 1D clos à D−1.

**Source et statut** S1 Tendance haussière. | P

**Vérification** Un pivot non confirmé reste indisponible au moteur.

## TEC-002 Prix

**Hiérarchie** Critère Technique > Tendance Haussière > Moyennes Mobiles > Prix

**Description** L'action **doit** avoir sa clôture strictement au-dessus de chacune des MM20, MM50 et MM200. Elle **peut** recevoir un bonus si elle clôture aussi au-dessus de la MM10. Une moyenne indisponible ne **doit** pas être remplacée par zéro.

**Paramètres variables** ma_type : SMA ; ma_periods : [20, 50, 200] ; optional_ma : 10 ; comparaison : strictement supérieur.

**Timeframe et évaluation** 1D ; dernière séance close.

**Source et statut** S1 Moyennes mobiles. | P

**Vérification** Prix égal à MM50 rejette le titre.

## TEC-003 Alignement

**Hiérarchie** Critère Technique > Tendance Haussière > Moyennes Mobiles > Alignement

**Description** L'action **doit** présenter MM20 > MM50 > MM200. Elle **peut** recevoir un bonus si chacune est orientée à la hausse sur la fenêtre de pente.

**Paramètres variables** slope_window : 5 ; slope_min : % = 0 ; slope_formula : MM(t) / MM(t−5) − 1.

**Timeframe et évaluation** 1D.

**Source et statut** S1 Alignement. | P

**Vérification** Alignement valide et MM200 en baisse : titre admissible, sans bonus de pente.

## TEC-004 Niveau RSI

**Hiérarchie** Critère Technique > Tendance Haussière > RSI > Niveau

**Description** L'action **doit** présenter un RSI14 de Wilder ≥ 50. Sans gains ni pertes, le RSI vaut 50.

**Paramètres variables** rsi_period : 14 ; rsi_min : 50 ; smoothing : Wilder.

**Timeframe et évaluation** 1D clos à D−1.

**Source et statut** S1 RSI. | P

**Vérification** RSI = 50 satisfait le critère ; RSI = 49,9 échoue.

## TEC-005 Divergence

**Hiérarchie** Critère Technique > Tendance Haussière > RSI > Divergence

**Description** L'action ne **doit** pas présenter de divergence baissière active : High plus haut et RSI plus bas d'au moins 3 points entre deux sommets prix confirmés, depuis moins de 10 séances.

**Paramètres variables** divergence_enabled : vrai ; price_delta_min : % = 0 ; rsi_delta_min : 3 ; divergence_age_max : 10 ; pivots : TEC-001.

**Timeframe et évaluation** 1D.

**Source et statut** S1 Absence de divergence. | P

**Vérification** Une divergence non confirmée à droite ne bloque pas rétroactivement l'entrée.

## TEC-006 Configurations haussières

**Hiérarchie** Critère Technique > Tendance Haussière > Bougies

**Description** L'action **peut** recevoir un bonus si une bougie haussière récente est un marubozu, un avalement ou une impulsion. Ce bonus n'est pas obligatoire.

**Paramètres variables** lookback : 5 ; marubozu_body_range_min : 0,8 ; impulse_body_atr_min : 1.

**Timeframe et évaluation** 1D ; bougies closes.

**Source et statut** S1 Bougies haussières. | P

**Vérification** L'absence de marubozu n'invalide pas un setup valide.

## TEC-007 Participation

**Hiérarchie** Critère Technique > Tendance Haussière > Volume > Participation

**Description** L'action **doit** présenter, sur les 20 séances précédant la base, un volume moyen des séances haussières (C > O) au moins 1,2 fois celui des séances baissières (C < O). Un groupe vide rend le critère INCONNU.

**Paramètres variables** impulse_window : 20 ; up_down_volume_min : 1,2.

**Timeframe et évaluation** 1D ; fenêtre antérieure à la base.

**Source et statut** S1 Volume en phases haussières. | P

**Vérification** Volume haussier moyen 1,3 M et baissier 1 M satisfont le seuil.

## CON-001 Base

**Hiérarchie** Critère Technique > Consolidation > Base

**Description** L'action **doit** présenter une base quotidienne d'amplitude limitée après une impulsion. Le système **doit** rechercher les fenêtres de 5 à 20 séances terminant à D−1, retenir la plus longue fenêtre admissible et figer ses bornes pour la séance suivante. Le pivot d'entrée est la borne haute.

**Paramètres variables** base_lengths : 5 à 20 ; base_range_max : % = 15 ; impulse_return_min : % = 15 sur les 20 séances précédant la base ; amplitude : 100 × (max High / min Low − 1).

**Timeframe et évaluation** 1D ; borne haute = max High de la base ; borne basse = min Low.

**Source et statut** S1 Consolidation. | P

**Vérification** Une base construite avec le High du jour d'entrée constitue une fuite de données.

## CON-002 Contraction

**Hiérarchie** Critère Technique > Consolidation > Contraction

**Description** L'action **peut** recevoir un bonus si les moyennes d'amplitude et de corps des cinq dernières séances sont chacune ≤ 0,75 fois leurs moyennes des vingt séances précédentes.

**Paramètres variables** recent : 5 ; ref : 20 ; range_ratio_max : 0,75 ; body_ratio_max : 0,75.

**Timeframe et évaluation** 1D clos à D−1.

**Source et statut** S1 Contraction. | P

**Vérification** Contraction d'amplitude seule : titre admissible, sans bonus complet.

## CON-003 Assèchement

**Hiérarchie** Critère Technique > Consolidation > Volume

**Description** L'action **peut** recevoir un bonus si le volume moyen des cinq dernières séances de base est ≤ 0,70 fois celui des vingt séances précédentes.

**Paramètres variables** recent : 5 ; ref : 20 ; volume_contraction_max : 0,70.

**Timeframe et évaluation** 1D.

**Source et statut** S1 Baisse des volumes. | P

**Vérification** Ratio 0,70 : bonus ; 0,71 : admissible sans bonus.

## CON-004 États

**Hiérarchie** Critère Technique > Sélection > Watchlists > États

**Description** Le système **doit** classer chaque titre en REJETÉ, CANDIDAT (registre des scans, SCN-006), ACTIONNABLE ou DÉTENU. ACTIONNABLE exige d'être CANDIDAT et de satisfaire tous les filtres obligatoires du soir ; cette validation expire à la séance suivante. Les critères intraday restent à vérifier à l'entrée. Les motifs de chaque transition sont conservés.

**Paramètres variables** refresh_daily : vrai ; expiry : séance suivante ; tags : scans sources, secteur.

**Timeframe et évaluation** Après clôture, puis contrôle de fraîcheur avant chaque entrée.

**Source et statut** S1 Organisation des WL ; v1.1 : SCN-006. | P

**Vérification** Un candidat ACTIONNABLE sans RVOL suffisant ne produit pas d'achat.

## BON-001 Support et résistance

**Hiérarchie** Critère Technique > Bonus > Support et résistance

**Description** L'action **peut** recevoir un bonus si elle franchit une résistance majeure et une pénalité si une résistance confirmée est proche au-dessus de l'entrée. Ces niveaux viennent de pivots confirmés.

**Paramètres variables** resistance_lookback : 126 ; cluster_tolerance : ATR = 0,5 ; resistance_min_touches : 2 ; clearance_min : R_prix = 2.

**Timeframe et évaluation** 1D.

**Source et statut** S1 Bonus. | P

**Vérification** Une résistance non encore confirmée n'est pas utilisée.

## BON-002 Chiffres ronds et moyennes

**Hiérarchie** Critère Technique > Bonus > Chiffres ronds et moyennes

**Description** L'action **peut** recevoir un bonus pour une cassure de chiffre rond ou des rebonds confirmés répétés sur MM20 MM50.

**Paramètres variables** round_grid : USD = 5 si prix < 100, 10 sinon ; proximity : ATR = 0,25 ; bounce_touches_min : 2.

**Timeframe et évaluation** 1D ; 63 séances closes.

**Source et statut** S1 Bonus. | P

**Vérification** Un simple contact sans confirmation n'est pas un rebond.

## BON-003 Trendline et instabilité

**Hiérarchie** Critère Technique > Bonus > Trendline et instabilité

**Description** L'action **peut** recevoir une pénalité de fragilité (cassure de trendline des deux derniers creux, ou mèches fréquentes). Ce module ne sert qu'au classement.

**Paramètres variables** choppy_window : 84 ; wick_range_min : 0,60 ; choppy_frequency_min : 0,50 ; enabled : vrai.

**Timeframe et évaluation** 1D clos à D−1.

**Source et statut** S1 Bonus. | P

**Vérification** Le module ne rend jamais achetable une action techniquement invalide.

## ENT-001 RVOL : définition

**Hiérarchie** Critère Technique > Timing > RVOL > Définition

**Description** Le système **doit** calculer RVOL = 100 × V / AVGV50, en %, avec V le volume cumulé de la séance normale depuis 09 h 30 et AVGV50 la moyenne des volumes **de séance normale (V_RTH)** des 50 séances closes précédentes. Numérateur et dénominateur portent ainsi sur le même périmètre ; le volume consolidé de toute la journée, environ 10 à 20 % plus élevé, n'est pas utilisé ici. Il ne **doit** pas remplacer ce ratio par un volume normalisé à la même heure (Vol Buzz).

**Paramètres variables** rvol_average_period : 50 ; rvol_denominator : V_RTH (défaut) | V consolidé (variante) ; include_premarket_volume : faux ; unité : %.

**Timeframe et évaluation** Intraday ; volume 1 minute clos.

**Source et statut** S2 p 9 ; note d'impact (convention B01 : moyenne des volumes RTH) ; v1.1 : DEC 04, D37 ; r4 : D45. | V

**Vérification** 200 000 titres cumulés pour AVGV50 = 1 000 000 donnent RVOL = 20 %.

## ENT-002 RVOL : seuils

**Hiérarchie** Critère Technique > Timing > RVOL > Seuils

**Description** L'action **doit** présenter RVOL > 20 % avant dix minutes de séance, > 40 % de dix à moins de trente minutes, et > 60 % ensuite, si sa capitalisation connue est inférieure à 10 milliards USD. À 10 milliards ou plus, ce filtre ne s'applique pas. Une capitalisation inconnue (cas de la V1 tant que les fondamentaux ne sont pas chargés) applique le filtre.

**Paramètres variables** rvol_cap_limit : USD = 10 Md ; rvol_time_edges : minutes = [10, 30] ; rvol_thresholds : % = [20, 40, 60] ; comparaison stricte ; capitalisation absente : filtre appliqué.

**Timeframe et évaluation** Préentrée.

**Source et statut** S1 Timing ; S2 p 9 ; v1.1 : D37. | S

**Vérification** À 09 h 40 (dix minutes), pour 5 Md USD, RVOL = 40 % échoue au signe strict.

## ENT-003 Distance à l'ATR

**Hiérarchie** Critère Technique > Timing > Potentiel

**Description** L'action **doit** présenter (entrée estimée − stop_final) / ATR14_D−1 ≤ 0,60. Toute distance nulle ou négative est rejetée.

**Paramètres variables** distance_atr_max : 0,60 ; atr : ATR14 SMA (D26) ; operator : ≤.

**Timeframe et évaluation** Préentrée.

**Source et statut** Décision A01 ; S2 p 10 ; v1.1 : D26. | V

**Vérification** ATR = 5 : distance 3,00 passe ; 3,01 échoue.

## ENT-004 VWAP

**Hiérarchie** Critère Technique > Timing > VWAP

**Description** L'action **doit** présenter un prix strictement supérieur au VWAP de séance au moment du signal, calculé sur les barres 1 minute disponibles avec le prix typique (H + L + C) / 3 pondéré par le volume. Cette approximation est déclarée dans le journal.

**Paramètres variables** vwap_required : vrai ; session_reset : 09 h 30 ; volume nul : inconnu.

**Timeframe et évaluation** Calcul causal sur barres 1 min.

**Source et statut** Décision A02 ; S2 p 11. | V

**Vérification** Un prix égal au VWAP ne permet pas l'entrée.

## ENT-005 Opening range avec gap

**Hiérarchie** Critère Technique > Entrée > Opening range > Avec gap

**Description** Si l'ouverture est au-dessus de la clôture précédente (gap_pct > 0), le système **doit** attendre la clôture de la première bougie de cinq minutes, puis déclencher au franchissement du High de cette bougie augmenté d'un tick, au-dessus du pivot de base, sous réserve des autres contrôles. Ce scénario d'entrée est distinct du scan Gap (SCN-003, seuil 2 %).

**Paramètres variables** gap_min : % = 0 (strict) ; entry_buffer : 1 tick ; first_bar : 5 minutes.

**Timeframe et évaluation** 5 min pour le niveau ; 1 min pour le franchissement.

**Source et statut** S1 Entrées ; S2 p 8 ; v1.1 : D36 (distinction avec le scan). | P

**Vérification** Le High final de 09 h 30–09 h 35 ne déclenche jamais un ordre à 09 h 32.

## ENT-006 Opening range sans gap

**Hiérarchie** Critère Technique > Entrée > Opening range > Sans gap

**Description** Sans gap (ouverture ≤ clôture précédente), une cassure pendant les cinq premières minutes **doit** être traitée comme un scénario d'opening range, avec entrée au plus tôt après clôture de la première bougie et au-dessus du pivot, sans utiliser rétroactivement son High définitif.

**Paramètres variables** negative_gap_allowed : faux ; entry_buffer : 1 tick.

**Timeframe et évaluation** 5 min ; déclenchement après 09 h 35.

**Source et statut** Décision v0.2 ; S2 p 8. | V

**Vérification** Une cassure à 09 h 33 ne suffit pas à exécuter le futur High de l'OR.

## ENT-007 Cassure du pivot après cinq minutes

**Hiérarchie** Critère Technique > Entrée > Consolidation

**Description** Le système **doit** armer une entrée après les cinq premières minutes au franchissement du pivot de base figé à D−1, uniquement sur un nouveau franchissement observé ; il ne poursuit pas un prix déjà au-dessus lors de l'activation.

**Paramètres variables** pivot : borne haute CON-001 ; entry_buffer : 1 tick ; catch_up_entry : faux ; priority_same_symbol : OR avant base.

**Timeframe et évaluation** 1 min pour le franchissement.

**Source et statut** S1 Entrée directe ; S2 p 8. | P

**Vérification** Un prix déjà au-dessus du pivot au premier contrôle ne crée pas de fill fictif.

## ENT-008 Stop initial

**Hiérarchie** Critère Technique > Entrée > Stop initial

**Description** Le système **doit** figer le stop final au LOD connu au signal, moins un tick, dans tous les scénarios. Après entrée, il ne **doit** jamais l'abaisser.

**Paramètres variables** initial_stop_mode : LOD courant ; stop_buffer : 1 tick ; include_premarket_low : faux.

**Timeframe et évaluation** Intraday causal.

**Source et statut** Décision v0.2 : LOD partout. | V

**Vérification** Un nouveau plus bas formé après le signal ne modifie pas le risque initial.

# 9 Exigences Momentum

## MOM-001 Force relative

**Hiérarchie** Momentum > Force Relative

**Description** L'action **doit** présenter RS25 > 0 : la ligne RSL = C / C_SPY a progressé sur les 25 dernières séances. La condition complémentaire « RSL au-dessus de sa MM50 ascendante » **peut** être activée ; elle est désactivée dans le profil de référence, pour mesurer son effet sur la sélection. RS ne **doit** pas être confondu avec le RSI.

**Paramètres variables** rs_benchmark : SPY ; rs_window : 25 ; rs_min : % = 0 (strict) ; rs_ma_filter_enabled : faux ; rs_ma : 50 ; rs_slope_window : 5.

**Timeframe et évaluation** 1D ; séries alignées sur les mêmes séances closes.

**Source et statut** S1 RS ; v1.1 : D27, D34. | V

**Vérification** Titre 100 → 120 et SPY 500 → 550 sur 25 séances : RSL passe de 0,2000 à 0,2182, RS25 = +9,1 %, admis. Hausse absolue avec baisse du ratio au SPY : rejet.

## MOM-002 Rating de momentum

**Hiérarchie** Momentum > Force Relative > Rating

**Description** L'action **doit** présenter un rating de momentum strictement supérieur à 85 ; elle **peut** recevoir un bonus au-dessus de 90. Le rating est le percentile interne de MOM sur l'univers MAR-001 du jour (actions seulement), présenté comme tel et non comme un rating de fournisseur.

**Paramètres variables** rating_min : 85 ; rating_bonus : 90 ; rating_metric : percentile(MOM).

**Timeframe et évaluation** 1D.

**Source et statut** S1 RS Rating ; v1.1 : D13, D29. | P

**Vérification** Rating = 85 échoue ; 86 passe.

## MOM-003 ADR

**Hiérarchie** Momentum > Volatilité > ADR

**Description** L'action **doit** présenter ADR20 > 4 %, sur les séances closes, sans l'amplitude du jour courant.

**Paramètres variables** adr_period : 20 ; adr_min : % = 4 (strict).

**Timeframe et évaluation** 1D clos à D−1.

**Source et statut** S1 ADR ; v1.1 : harmonisé avec les scans et la formation (« ADR > 4 % »). | V

**Vérification** ADR = 4,00 % échoue ; 4,01 % passe.

## MOM-004 Extension

**Hiérarchie** Momentum > Extension

**Description** L'action **doit** présenter EXT50 < 5 sur la dernière séance close : on achète avant la surextension. Le seuil reste paramétrable.

**Paramètres variables** ext_filter_enabled : vrai ; ext_formula : DEC 01 ; ext_operator : < ; ext_threshold : 5 ; ma : AVGC50 ; atr : ATR14 SMA.

**Timeframe et évaluation** 1D pour la sélection ; intraday pour TG-005.

**Source et statut** v1.1 : DEC 01, DEC 05 (remplacent A07 et X50 > 5). | V

**Vérification** C = 110, AVGC50 = 100, ATR14 = 2,2 : EXT50 = 10 / 2 = 5,0, rejeté ; ATR14 = 2,3 : EXT50 = 4,78, admis.

## MOM-005 Alimentation des candidats

**Hiérarchie** Momentum > Détection

**Description** Le système **doit** alimenter les candidats par l'union des scans actifs SCN-002 (Weekly), SCN-003 (Gap) et SCN-004 (Power), avec la validité de SCN-006. Il **doit** appliquer ensuite tous les filtres obligatoires ; un résultat de scan ne **doit** jamais constituer seul une autorisation d'achat. Les seuils de rendements absolus de la v1.0 ([100, 70, 30, 20] %) sont supprimés.

**Paramètres variables** scan_logic : OU ; scans_enabled : [SC-W01 à SC-W06, SC-P01, SC-E01] ; scans_disabled : [SC-E02, Live].

**Timeframe et évaluation** 1W au week-end ; 1D après clôture ; à l'ouverture pour le Gap.

**Source et statut** S1 Screeners ; v1.1 : section 4bis. | V

**Vérification** Un titre top 10 % sur six mois reste rejeté si son RSI échoue.

# 10 Exigences Qualité et Croissance

En V1, les fondamentaux ne sont pas chargés : Quality et Growth valent INCONNU et le classement utilise 50 (FON-009). Les exigences ci-dessous sont implémentées en phase P2, en même temps que le tableau fondamental (PE TTM, chiffre d'affaires et croissance, résultat net, marges, croissance du BPA, dette sur capitaux propres, capitalisation, secteur SIC ; D14).

## FON-001 Disponibilité temporelle

**Description** Le système **doit** calculer Quality et Growth uniquement à partir de publications accessibles à l'instant de décision (date de dépôt EDGAR), sans chiffres retraités publiés ultérieurement.

**Paramètres variables** max_fundamental_age : 180 j (intermédiaire), 550 j (annuel) ; publication_time_unknown : prochaine ouverture après la date de dépôt.

**Source et statut** Exigence de causalité ; E3. | P

**Vérification** Des résultats publiés après clôture ne modifient pas le classement du matin.

## FON-002 Efficacité

**Description** Pilier Efficacité = percentile sectoriel du ROA (résultat net TTM / actifs moyens sur un an).

**Paramètres variables** peer_min : 20 ; actifs moyens > 0. | P

**Vérification** Un ROA plus élevé reçoit un percentile supérieur dans le même secteur.

## FON-003 Rentabilité

**Description** Pilier Rentabilité = moyenne des percentiles de marge opérationnelle TTM et de marge de cash-flow opérationnel TTM, sur chiffre d'affaires TTM > 0.

**Paramètres variables** weights : [0,5 ; 0,5]. | P

**Vérification** Si CFO manque, le pilier vaut INCONNU.

## FON-004 Résilience financière

**Description** Pilier Résilience = moyenne du percentile inverse de dette financière brute / actifs et du percentile trésorerie / actifs.

**Paramètres variables** weights : [0,5 ; 0,5]. | P

**Vérification** Une dette rapportée aux actifs plus faible améliore le sous-score.

## FON-005 Agrégation Quality

**Description** Quality = moyenne des trois piliers ; INCONNU si un pilier manque ; Financials : INCONNU.

**Paramètres variables** weights : [1/3, 1/3, 1/3]. | P

**Vérification** Piliers 60, 75 et 90 donnent Quality = 75.

## FON-006 Croissance du chiffre d'affaires

**Description** CAGR du chiffre d'affaires sur trois ans (quatre exercices), converti en percentile sectoriel ; bornes non positives : INCONNU.

**Paramètres variables** growth_years : 3. | P

**Vérification** 100 → 133,1 sur trois ans donne 10 % de CAGR.

## FON-007 Régularité du bénéfice

**Description** Score = 100 × (nombre de variations annuelles strictement positives avec bénéfice final positif) / 3.

**Paramètres variables** variations : 3. | P

**Vérification** Résultats −10, −5, 2, 3 : score 66,67.

## FON-008 EPS et valeur comptable par action

**Description** CAGR sur trois ans de l'EPS dilué et de la valeur comptable par action ; zéro si une borne est ≤ 0 avec historique complet ; INCONNU si l'historique manque.

**Paramètres variables** growth_years : 3. | P

**Vérification** Une IPO sans quatre exercices reçoit INCONNU.

## FON-009 Agrégation et classement

**Description** Growth = moyenne des composantes FON-006 à FON-008 (EPS et BVPS comptant chacun pour une composante) ; INCONNU si l'une manque. Les signaux simultanés sont classés par moyenne de Quality et Growth, en remplaçant un score inconnu par 50 pour le classement seulement et en affichant son indisponibilité. Aucun filtre fondamental éliminatoire.

**Paramètres variables** growth_weights : [0,25 × 4] ; qg_weights : [0,5 ; 0,5] ; hard_fundamental_filter : faux.

**Source et statut** Décision U3. | V

**Vérification** Q inconnu et G = 70 classent à 60 ; en V1 (Q et G inconnus), tous les signaux sont à 50 et départagés par le rating puis instrument_id.

# 11 Exigences Trade Management

## TG-001 Référentiel du trade

**Description** Le système **doit** figer R_prix = prix moyen exécuté − stop_final_initial et R_monétaire = risque réel des tranches + coûts initiaux estimés. J1 est la séance du premier fill ; BE est le prix moyen d'entrée brut. Toute vente de 30 % utilise la quantité détenue avant son événement.

**Paramètres variables** BE_cost_adjusted : faux.

**Source et statut** S2 p 1 et 12. | P

**Vérification** E = 100 et stop final = 97 : 1 R_prix correspond à 103.

## TG-002 Sécurisation J1 à J3

**Description** Pendant J1 à J3, le système **doit** remonter à BE les deux stops proches encore actifs à E + 1 R_prix, et tous les stops restants à E + 2 R_prix. En stop unique : rien à 1R, BE à 2R. Il ne **doit** jamais abaisser un stop.

**Paramètres variables** swing_be_first : 1 R ; swing_be_all : 2 R ; threshold_mode : touché intraday.

**Source et statut** S2 p 1. | S

**Vérification** Après 1R, le stop final sous E maintient le statut Risky (HR-01).

## TG-003 Seuil de trois R

**Description** Le système **doit** vendre une seule fois 30 % de la quantité restante au franchissement de E + 3 R_prix, réparti entre tranches par la méthode du plus grand reste, plafonné à la quantité détenue.

**Paramètres variables** tp_3r : 3 R ; qty : 30 % du restant ; rounding : inférieur, minimum 1 action ; once : vrai.

**Source et statut** S2 p 1 ; décision « ventes du restant ». | V

**Vérification** 70 actions au seuil de 3R : vente de 21, reste 49.

## TG-004 Réexamen J4

**Description** Le système **doit** réexaminer le SWING une fois à la fin de la première bougie 5 minutes de J4. Si le gain courant est < 3 R_prix et aucun stop n'a été exécuté, il **doit** vendre 30 % du restant et relever les stops à BE. Si le trade a été partiellement stoppé et reste perdant, il conserve les stops ; s'il est au moins à BE, il relève les stops restants à BE. Un stop cible au-dessus du prix courant suit EXE-001. Jamais d'abaissement.

**Source et statut** S2 p 1 ; A05. | V

**Vérification** 100 actions → 70 après réexamen → 49 après l'objectif 3R.

## TG-005 Prises de profit d'extension

**Description** À partir de J4, le système **doit** vendre 30 % du restant à chaque premier franchissement haussier des paliers EXT50 = 8, 9, 10 et 11, avec EXT50 calculé en séance par la formule DEC 01 sur le dernier prix, AVGC50 et ATR14 de D−1. Les paliers consommés sont persistés ; plusieurs paliers franchis au même instant sont traités par ordre croissant.

**Paramètres variables** extension_levels : [8, 9, 10, 11] ; partial_qty : 30 % du restant ; formula : DEC 01 intraday ; once_per_level : vrai.

**Source et statut** S2 p 1 ; v1.1 : D28. | V

**Vérification** AVGC50 = 100 et ATR14 = 2 : EXT50(P) = (P − 100) × P / 200 ; le palier 8 est atteint pour P ≥ 114,0313, soit un niveau de 114,04 au cent supérieur (à 114,03, EXT50 = 7,999) ; 100 actions restantes deviennent 70.

## TG-006 Sortie de tendance du reliquat

**Description** Le système **doit** conserver un stop sur tout reliquat et le clôturer après une clôture quotidienne sous MM20, à l'ouverture suivante.

**Paramètres variables** swing_remainder_exit : clôture < SMA20 ; execution : prochaine ouverture.

**Source et statut** A05. | P

**Vérification** Un reliquat ne reste jamais sans règle de sortie.

## TG-007 à TG-009 Gestion POSITION

**Description** Les détecteurs POSITION (première réaction naturelle, troisième jambe de hausse, sortie finale sur trendline, MM50 ou signal parabolique) restent définis comme en v1.0 et inactifs en V1, puisque aucun trade n'est classé POSITION. Le signal parabolique utilise EXT50 ≥ 10 sur deux clôtures (DEC 01).

**Paramètres variables** reaction_pullback_min : 1 ATR ; leg_min : 2 ATR ; position_tp_qty : 50 % initial ; parabolic_enabled : faux.

**Source et statut** S2 p 2 ; A06. | P

**Vérification** En V1, aucun de ces détecteurs ne déclenche d'action.

## TG-010 Marché dégradé

**Description** Le module supplémentaire de gestion défensive des sorties reste désactivé. Le SA réduit le budget mais n'invente pas de sortie anticipée.

**Paramètres variables** defensive_management_enabled : faux.

**Source et statut** S2 p 7. | V

**Vérification** SA défensif réduit le risque sans sortie non configurée.

# 12 Exigences Exécution et Backtest

## EXE-001 Protection et idempotence

**Description** Le système **doit** identifier chaque intention de façon unique, dédupliquer les fills et protéger les quantités réellement détenues. La somme des stops égale le détenu ; les ventes simultanées ne le dépassent pas. À échec de protection, il annule le solde et sort au prochain prix négociable. Un stop relevé au-dessus du prix courant provoque une sortie au prochain prix disponible.

**Paramètres variables** idempotency_key : stratégie, séance, instrument, signal, action ; initial_state : RECONCILIATION (live).

**Source et statut** Complément automatisation. | P

**Vérification** Un fill reçu deux fois compte une fois.

## EXE-002 Données de décision

**Description** Le système **doit** interdire l'accès aux données dont available_at est postérieur à la décision. Indicateurs quotidiens d'entrée sur D−1 ; intraday sur barres closes ; calendriers tels que connus à la date.

**Paramètres variables** signal_tf : 5 min ; decision_step : 1 min ; research_resolution : OHLC 1 min.

**Source et statut** ARCH chapitre 16. | V

**Vérification** Le LOD final du jour ne sert jamais de stop initial à 09 h 40.

## EXE-003 Franchissement et ordre d'entrée

**Description** Après un nouveau franchissement, le système **doit** émettre un achat limite de prix maximal trigger + min(0,001 × trigger, 0,10 × D). En backtest minute, le fill est simulé à l'Open de la minute suivante s'il est ≤ limite (plus le slippage), sinon aucun achat. Les stops gapés s'exécutent à l'ouverture ; sans ordre intrabar connu, le scénario défavorable est retenu.

**Paramètres variables** buy_band : min(10 pb, 0,10 D) ; unfilled_timeout : 5 s (live) ; ambiguous_bar_policy : défavorable.

**Source et statut** ARCH ADR-07. | V

**Vérification** Trigger 100, D 3 : limite 100,10 ; Open suivant 100,20 : aucun achat ; stop 97 et ouverture 94 : fill 94 avant coûts.

## EXE-004 Frais et liquidité

**Description** Le système **doit** inclure dans le dimensionnement et les résultats une commission de 1,5 USD par ordre exécuté (chaque sortie partielle et chaque stop exécuté est un ordre ; un ordre annulé sans exécution ne coûte rien) et un slippage par palier de liquidité, sans double compte (le slippage inclut le demi-spread). Il **doit** rejeter un plan si les commissions prévues (entrée + un ordre par stop) dépassent 20 % de son risque initial planifié Σ q × (prix limite − stop), le slippage estimé restant compté dans le budget et dans R_monétaire mais pas dans ce ratio (r8, D75), sans augmenter le risque pour contourner ce rejet. Les fills simulés respectent 1 % du volume de la barre.

**Paramètres variables** commission (r9, D76, IBKR Fixed) : max(1,00 USD ; 0,005 USD × actions), plafonnée à 1 % de la valeur de l'ordre, plus, sur les ventes, frais SEC (0,0000206 × valeur) et FINRA TAF (0,000195 × actions) ; le contrôle des 20 % utilise la commission prévue de chaque ordre ; slippage_tiers : DVOL20 > 100 M$ → 5 pb ; 20–100 M$ → 10 pb ; < 20 M$ → 20 pb ; slippage_min : 0,01 USD ; cost_to_risk_max : 0,20 ; participation_max : 1 % ; stress : ×1, ×2, ×3. Repli si le calcul par palier est trop coûteux : valeur fixe majorante de 10 pb.

**Source et statut** ARCH chapitres 22 et 23 ; v1.1 : D21, D24. | V

**Vérification** Montage à trois stops : coûts prévus = 4 ordres × 1,5 = 6 USD ; le risque planifié doit être ≥ 30 USD. Avec 10 000 USD, START et SA 0,25 (budget 25 USD), le plan à trois stops est rejeté. Seule une quantité de 1 ou 2 actions à stop unique (MM-006 : 2 ordres, 3 USD de coûts) reste admissible si son risque atteint 15 USD.

## EXE-005 Concurrence et priorités

**Description** Le système **doit** traiter dans l'ordre : protections, earnings (HR-05), sortie de tendance, réexamen J4, objectif 3R, extensions croissantes, puis nouvelles entrées. Les signaux d'un même pas sont classés par Quality Growth (50 en V1), puis rating de momentum, puis instrument_id. Les réservations de cash, de slot risky et du compteur journalier sont atomiques.

**Source et statut** ARCH chapitres 9, 14 et 16. | V

**Vérification** Deux candidats simultanés ne réservent pas le même dernier slot.

## EXE-006 Historique représentatif

**Description** Le système **doit** reconstruire l'univers à chaque date avec radiations, symboles datés et splits. Les indicateurs utilisent les séries ajustées des splits ; l'exécution utilise les prix bruts et ajuste les positions détenues aux splits. Les dividendes sont comptés en cash à leur date de paiement s'ils sont disponibles, sinon leur absence est signalée.

**Paramètres variables** universe_mode : point-in-time ; adjustment_policy : splits connus à la date.

**Source et statut** ARCH chapitre 7. | V

**Vérification** Un split 2 pour 1 double la quantité et divise les références par deux.

## EXE-007 Journal des décisions

**Description** Le système **doit** enregistrer pour chaque règle son identifiant, son résultat, ses valeurs, seuils et sources, ainsi que les stops, ordres, fills, frais, transitions DD et permissions. Le manifeste fige code, données, univers, stratégie et configuration.

**Paramètres variables** run_id ; strategy_version ; code_commit ; data_manifest ; config_hash.

**Source et statut** Complément automatisation. | P

**Vérification** Un trade s'explique sans rouvrir TC2000.

## EXE-008 Mesures et comparaison

**Description** Le système **doit** produire performances nettes, drawdown corrigé des flux, exposition, profit factor, taux de réussite, espérance en R_monétaires, nombre de trades et comparaison SPY, découpés par année et par régime. Il **doit** respecter le découpage des périodes : échauffement hors mesure ; entraînement, où le calibrage est libre ; test, où chaque run incrémente le compteur d'essais de la famille de stratégie ; validation verrouillée, utilisée une seule fois par configuration retenue. Il **doit** comparer risque constant, risque défensif, coûts stressés et variantes sans optimiser ni le test ni la validation.

**Paramètres variables** warmup_sessions : 252 ; train : 2018-01-01 → 2022-12-31 ; test : 2023-01-01 → 2024-12-31 ; validation : 2025-01-01 → 2026-12-31 (verrouillée) ; tous modifiables dans la stratégie et l'interface ; stress_costs : [1, 2, 3].

**Source et statut** ARCH chapitres 16 et 17 ; v1.1 : D23, r6 : D62. | V

**Vérification** Un run sur la validation sans déverrouillage explicite est refusé ; des périodes qui se chevauchent sont refusées ; un run sur le test augmente de 1 le compteur d'essais affiché.

## EXE-009 Données manquantes

**Description** Le système **doit** bloquer l'entrée si une donnée indispensable manque ou est périmée, en conservant la protection des positions. Un score fondamental inconnu suit FON-009. La watchlist ne **doit** jamais être tronquée silencieusement.

**Source et statut** ARCH chapitres 18 et 20. | V

**Vérification** Un RSI absent rejette ; un score Quality absent ne rejette pas.

# 13 Contrats fonctionnels des données

| **Jeu** | **Champs et contraintes** |
|---|---|
| Instrument et univers | instrument_id ; symboles datés ; CIK ; place, devise, type ; secteur daté ; dates de cotation et de radiation ; conId IBKR (live). |
| Marché | OHLCV daily et minute (Massive flat files), prix bruts et facteurs de splits ; VIX (CBOE) ; SPY, QQQ, IWM ; calendrier NYSE. |
| Événements | Earnings : date, heure si connue, BMO/AMC/inconnu, source EDGAR 8-K 2.02. Macro : date, heure ET, type, source officielle. |
| Fondamentaux (P2) | Émetteur, accession, concept, unité, période, date de dépôt, version. |
| Portefeuille | Cash, equity ; quantités ; tranches, prix moyens, stops confirmés ; ordres et réservations ; R initiaux et événements consommés. |
| État de risque | Niveau START/DD ; dette de pertes ; pertes consécutives ; récupération ; série gagnante ; permission (si activée). |
| Décision et exécution | run_id, stratégie, version, config_hash, code_commit, data_manifest ; règle, résultat, valeurs, seuils, motif ; intention, ordre, fill, commission. |

# 14 Algorithme du Situational Awareness

La watchlist est l'ensemble ACTIONNABLE figé avant l'ouverture ; les candidats Gap ajoutés à 09 h 30 n'en font pas partie. Les parts en hausse utilisent le dernier prix reçu strictement supérieur à la clôture précédente. Le Top10 comprend les dix membres au RVOL courant le plus élevé (tous s'il y en a moins de dix), départagés par instrument_id. Un membre sans aucune transaction depuis l'ouverture (pas encore coté, ou suspendu) compte comme « pas en hausse » (r8, D75). La note est inconnue seulement si la watchlist est vide ou si aucun de ses membres n'a de prix (panne de données).

Holdings vaut 1 (Strong) si au moins deux tiers des lignes détenues sont en hausse sur la séance, 0 (Weak) si au plus un tiers, 0,5 (Mixed) sinon ou sans position.

Note = composante_gap_SPY + part_WL_up + part_Top10_up + état_Holdings (u = 0). La composante gap vaut +1 si le gap SPY ≥ +0,5 %, −1 s'il est ≤ −0,5 %, sinon 0.

| **Condition défavorable** | **Comparaison retenue** |
|---|---|
| VIX | Dernière valeur disponible strictement > 20 ; absente ou périmée : bloquant. |
| Participation des indices | Moins de deux proxys SPY, QQQ, IWM avec clôture D−1 > SMA20 D−1. |
| Extension SPY | (Clôture SPY D−1 − SMA50 D−1) / ATR14 D−1 ≥ 5, avec ATR14 en SMA (D26). Formule du Dashboard F3, conservée volontairement (D42) ; distincte de EXT50 (DEC 01) utilisée pour les actions, qui vaut cette formule × C / SMA50. |
| Note de séance | Note < 1,5. |

| **Nombre de conditions et cas** | **SA** |
|---|---|
| Au moins deux conditions défavorables | 0,25 |
| Exactement une | 0,5 |
| Aucune ; trois proxys favorables ; extension < 5 ; note ≥ 3 | 1,5 |
| Aucune ; autres cas | 1 |

La formule est évaluée au pas minute et contrôlée avant envoi. Aucune entrée n'est possible avant formation de l'OR. NO_TRADE (macro, calendrier, capacité) prime sur SA ; 0,25 ne signifie jamais zéro risque.

# 15 Progressive exposure et budgets

| **Niveau** | **Taux avant SA** | **Avec SA 0,25** | **Avec SA 1,5** |
|---|---|---|---|
| START | 1 % | 0,25 % | 1,5 % |
| DD1 | 0,5 % | 0,125 % | 0,75 % |
| DD2 | 0,25 % | 0,0625 % | 0,375 % |
| DD3 | 0,125 % | 0,03125 % | 0,1875 % |
| DD4 | 0,0625 % | 0,015625 % | 0,09375 % |
| Exception (désactivée par défaut) | 2 % | Non autorisée | 3 % sous MM-009 |

Après chaque trade clos : L = max(0, L − r) ; une perte incrémente les pertes consécutives, un résultat ≥ 0 les remet à zéro ; en DD, C += r et le nombre de gains augmente si r > 0 ; à START, la série gagnante et son cumul progressent si r > 0, sinon reviennent à zéro. Descendre d'un niveau si L ≥ 4 ou deux pertes consécutives ; sinon, en DD, remonter si C ≥ 6 et au moins trois gains à ce niveau. Après changement, remettre les compteurs à zéro. START ne monte pas ; DD4 ne descend pas.

Le budget reste limité par le cash, le risque agrégé 3 %, l'exposition 20 % par titre et 100 % au total (EXP-006). Le drawdown utilise une valeur par part N (initialisée à 100) corrigée des apports et retraits.

Conséquence chiffrée à connaître : avec 10 000 USD, tout budget inférieur à 30 USD (par exemple START avec SA 0,25, DD1 avec SA ≤ 0,5, DD2 avec SA ≤ 1) ne permet pas le montage à trois stops sous la règle de coût d'EXE-004. Seule une position de 1 ou 2 actions à stop unique avec au moins 15 USD de risque reste possible ; sinon l'entrée est refusée. Ces refus sont journalisés et comptés dans les résultats. Ils disparaissent avec un capital plus élevé (DEC 06).

# 16 Séquence de décision et exécution

| **Étape** | **Comportement attendu** |
|---|---|
| Préparer (soir) | Données D−1 disponibles et validées ; univers ; scans du soir (et Weekly en fin de semaine) ; registre des candidats (SCN-006). |
| Qualifier (soir) | Filtres obligatoires ; bornes de base figées ; liste ACTIONNABLE versionnée ; classement. |
| Ouvrir (09 h 30) | Scan Gap ; SA initial ; aucune entrée. |
| Observer (dès 09 h 35) | Nouveau franchissement OR ou pivot ; LOD, VWAP, RVOL ; aucun achat rétroactif. |
| Autoriser | Hard rules HR-01 à HR-05 ; SA ; cash, exposition, coûts ; classement des signaux du même pas. |
| Dimensionner | Stop final, quantité entière, tranches, frais ; réservation atomique. |
| Exécuter | Achat limite ; protections sur quantité réelle. |
| Gérer | Earnings, tendance, J4, 3R, extensions ; quantités résiduelles et objectifs consommés persistés. |
| Expliquer | Journal, métriques, rejeu identique. |

Un trade suit CANDIDAT, ARMÉ, ORDRE_EN_ATTENTE, OUVERT_RISKY, OUVERT_FREE puis CLOS. FREE exige tous les stops confirmés ≥ entrée. En live, le service démarre en RECONCILIATION ; PAUSE_ENTRIES conserve les protections ; FLATTEN clôture.

Limite du profil minute : l'expiration de cinq secondes ne se déduit pas d'une barre minute ; le backtest utilise le proxy de l'Open suivant, identifié comme approximation.

# 17 Vérifications de référence

| **Cas** | **Entrées et résultat attendu** |
|---|---|
| V01 OR causal | High de la première bougie connu à 09 h 35 : aucun achat antérieur. ENT-005 à 007. |
| V02 Tranches | Hors coûts : E = 100, stop 97, budget 100 : Q = 49 = 16, 16, 17 ; risque 99 USD. Q = 2 : stop unique. |
| V03 Sécurisation | E = 100, stop 97 : seuils 103, 106, 109 ; deux stops BE à 103 ne libèrent pas le slot ; tous BE à 106 le libèrent. |
| V04 Barrière ATR | ATR14 = 5 : distance 3 passe ; 3,01 échoue. |
| V05 Seuil RVOL | Capitalisation 5 Md à dix minutes : RVOL 40 % échoue ; capitalisation 10 Md : filtre non applicable ; capitalisation inconnue : filtre appliqué. |
| V06 Earnings | ADR = 4 % ; gain 12 % : maintien ; 11,99 % : sortie avant annonce. |
| V07 Données absentes | Quality inconnu et Growth 70 : classement 60 ; RSI inconnu bloque. |
| V08 Publication | Résultat déposé lundi 16 h 10 : aucune influence lundi matin. |
| V09 Gap et ambiguïté | Stop 97, ouverture 94 : fill 94 avant coûts ; stop et objectif dans la même barre : scénario défavorable. |
| V10 Concurrence | Un slot et deux signaux au même pas : un seul achat après classement. |
| V11 Rejeu | Fill dupliqué compté une fois ; ventes cumulées ≤ achat. |
| V12 Split | Split 2 pour 1 : quantité × 2, références / 2. |
| V13 SA | VIX 19,58 ; deux proxys favorables ; extension SPY 6,75 ; note 1,25 : SA = 0,25. |
| V14 SA unités | Gap −0,16 % encodé −0,0016. |
| V15 J4 | 100 actions → 70 → 49 ; objectif consommé non répété ; stop jamais abaissé. |
| V16 Séries | +3R, +2R, −0,2R : série à 0, dette 0,2R ; deux pertes : DD1 ; DD1 puis trois gains +6R : START. |
| V17 Exception | Désactivée : aucune permission. Activée : six gains 22R insuffisants ; sept gains 21R sur cinq séances suffisent. |
| V18 Risque plafonné | Equity 10 000, E = 50, D = 2,40, Q = 40 : 13, 13, 14 ; risque 64,80 USD. |
| V19 Achat limite | Trigger 100, D = 3 : limite 100,10 ; Open suivant 100,20 : pas d'achat. |
| V20 Coûts (v1.1) | Trois stops : 6 USD de coûts prévus ; risque 25 USD : rejet (24 %) ; risque 30 USD : accepté (20 %). |
| V21 Protection | Stop rejeté après fill partiel : solde annulé, sortie demandée. |
| V22 Profils | Exception et EP désactivés dans tous les profils par défaut. |
| V23 ATR SMA (v1.1) | True Range des 14 dernières séances : treize à 1 puis 15 → ATR14 = 2,0. Séance suivante avec TR = 1 : ATR14 = (12 × 1 + 15 + 1) / 14 = 2,0 (le lissage de Wilder donnerait 1,93, à ne pas utiliser). |
| V24 Extension (v1.1) | C = 110, AVGC50 = 100, ATR14 = 2,2 : EXT50 = 5,0 → rejet (< 5 strict) ; ATR14 = 2,3 → 4,78 → admis. |
| V25 RS25 (v1.1) | Titre 100 → 120, SPY 500 → 550 : RS25 = +9,1 % → admis ; titre 100 → 105, SPY 500 → 550 : RS25 = −4,5 % → rejet. |
| V26 NR7 (v1.1) | Amplitudes D−6 à D : 3, 4, 3,5, 2,8, 3,1, 2,9, 2,8 : égalité avec D−3 → NR7 échoue. |
| V27 Gap (v1.1) | C1 = 50 ; O = 51 → gap 2,00 % : SCN-003 ; O = 50,99 → 1,98 % : non. |
| V28 RVOL (v1.1) | AVGV50 = 1 M ; volume cumulé 300 000 à 09 h 40 → RVOL 30 % ≤ 40 % : rejet ; 450 000 → 45 % : admis. |
| V29 Validité (v1.1 r3) | Power détecté lundi soir : candidat du mardi au lundi suivant ; non redétecté ni entré dans la cohorte Weekly : sorti le mardi suivant. Gap détecté mardi à 09 h 30 : candidat ce mardi seulement ; mercredi, il n'est plus candidat sauf s'il appartient à la cohorte Weekly ou à un autre scan. |
| V30 Rang (v1.1) | Percentile(MOM) = 89,9 : SC-W04 non satisfait ; 90,0 : satisfait. |
| V31 Hard rule free (v1.1) | Trois stops à exactement E : trade free, slot libéré. |
| V32 Commission (v1.1) | Entrée, vente 30 % à 3R, trois stops exécutés : 5 ordres → 7,50 USD ; un stop annulé sans exécution : 0 USD. |
| V33 Hystérésis (v1.1 r2) | Semaine 1 : percentile(MOM) 92, détecté par SC-W04 → candidat semaine 2. Fin de semaine 2 : percentile 85, socle vrai → maintenu en semaine 3. Fin de semaine 3 : percentile 78 → sort. Variante fixed : il serait sorti dès la fin de la semaine 2. |
| V34 Âge maximum (v1.1 r2) | Détecté une seule fois, puis maintenu à des percentiles entre 80 et 89 : sort après 20 séances sans détection. S'il repasse à 91 la troisième semaine, il est redétecté et son compteur repart à zéro. Un membre de la cohorte qui casse sa MM50 un mercredi n'est pas ACTIONNABLE jeudi et vendredi, mais reste dans la cohorte jusqu'au recalcul de fin de semaine. |

Le rejeu d'un même manifeste produit les mêmes décisions. Les variantes (sans VWAP, sans EXT50, sans progressive exposure, RSL > MM50, rétention avec hystérésis) sont rapportées séparément.

# 18 Profils

| **Profil** | **Activation** |
|---|---|
| RECHERCHE_V1 | Règles de référence v1.1 ; rétention avec hystérésis (variante fixed pour comparaison) ; progressive exposure active ; MM-009 désactivée (variante activable pour comparaison) ; exécutions simulées. |
| PAPER_V1 | Même logique sur données reçues et compte paper IBKR. |
| PILOTE_REEL_V1 | Règles normales et DD actives ; MM-009, EP, IPO, bull, traction désactivés ; petites quantités. |
| REPLI_STOP_FINAL | Profil alternatif à stop unique, dimensionné sur la distance complète et rebacktesté. |

Avant toute émission réelle : compte, permissions, cash, données live, calendrier, protections vérifiés. Les secrets et numéros de compte ne figurent dans aucun document de paramètres.

# 19 Traçabilité

| **Référence** | **Usage** |
|---|---|
| S1 Plan de Trading | Marché, type, tendance, consolidation, momentum, entrées, exposition. |
| S2 Noam Capture Merge | Gestion SWING et POSITION, hard rules, SA, RVOL, VWAP, trois stops. |
| S3 Dashboard WSA | SA (F3, F13) et niveaux DD. |
| S4 Définition des scans et formules TC2000 | Scans Weekly, Gap, Power, EP, Live ; formules EXT50, NR7, RVOL. |
| Journal des décisions | DEC 01 à DEC 06, D07 à D37. |
| ARCH MOM US 001 v1.0 | Décisions PE-01, PE-02, achat limite, risque agrégé, précision du backtest. |

# 20 Points restant à confirmer

Aucun. Tous les points ouverts de la v1.1 sont fermés :

| **Révision** | **Points fermés** |
|---|---|
| r2 | Hystérésis intégrée au profil de référence (D39) ; définition de SC-W05 (D40) ; ADR strict > 4 (D41). |
| r3 | Deux formules d'extension conservées (D42) ; validité Gap = 1 séance, Power = 5 séances (D43). |
| r4 | Source du daily (D44) ; volume consolidé pour les scans et volume de séance pour le RVOL (D45). |
| r5 | Earnings inconnus non bloquants (D52) ; annonces pendant la séance traitées comme avant l'ouverture (D53). |
| r6 | Trois périodes : entraînement, test (runs comptés comme essais), validation verrouillée (D62, remplace D23). |
| r7 | Exemple de TG-005 corrigé : niveau du palier 8 = 114,04 au cent supérieur (calcul exact 114,0313). |
| r8 | Membre de watchlist sans transaction = pas en hausse (section 14) ; contrôle des 20 % d'EXE-004 sur les commissions seules (D75). |
| r9 | Commissions IBKR Fixed (remplace 1,5 USD par ordre) ; capital de référence 28 000 USD ; trades à blanc pour sortir des paliers profonds ; résultat nul entre −0,1 R et +0,1 R (D76). |

Toute nouvelle question de règle passe par le journal des décisions, puis par une nouvelle révision de ce document.
