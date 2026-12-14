# NOAM — Contexte et journal des décisions

Point d'entrée du projet. À lire en premier à chaque session. Mis à jour le 13 décembre 2026 (r21).

## 1. Le projet

Automatiser en Python avec Interactive Brokers une stratégie long momentum sur actions US (NYSE et NASDAQ) issue d'une formation de trading (Plan de Trading, captures Noam, Dashboard WSA, scans TC2000).

- Sélection en daily après la clôture : scans puis filtres de tendance, momentum et base.
- Entrée intraday dès 9h35 New York : cassure de l'opening range de 5 minutes ou du pivot de base, avec VWAP, RVOL, stop au LOD et distance au plus 0,60 ATR.
- Gestion SWING sur 3 tranches de stops, ou POSITION, avec conservation sur plusieurs jours ou semaines.
- Risque : 1 % de l'equity × SA, plafonné à 2,5 %. Paliers défensifs DD1 à DD4. Permission exceptionnelle unique (MM-009), désactivée par défaut.

### Objectif précisé par le propriétaire (30/10/2026)

1. **D'abord backtester** : breakout, entrée intraday précise en 5 min, 3 stops, prises de profit partielles selon R.
2. **Ensuite automatiser** les trades.
3. Sélection par les scans Noam (meilleurs performeurs 3M/6M, règles sur les moyennes mobiles), **300 tickers au maximum**, puis attente du breakout en 5 min.
4. Maintenir un coût de données compatible avec la rentabilité.

### Évolution du 11/12/2026 : une application complète

Application web + mobile (Flutter) avec backend Python, codée avec Claude Code. Elle sert à tester des stratégies apportées (pas à chercher les paramètres parfaits) sur environ 10 ans, avec une architecture en entonnoir multi-tickers, des stratégies au format template unique et indépendantes du moteur, puis un passage du backtest au trading automatique IBKR (paper d'abord). La stratégie de Noam est la première implémentée, en respectant au maximum toutes ses règles.

## 2. Références en vigueur (ordre de priorité)

| Rang | Document | Version | Emplacement projet |
|---|---|---|---|
| 0 | **Ce journal des décisions** (prime sur la SPEC en cas d'écart) | 14/12/2026 r21 | `claude/NOAM_Contexte_et_decisions.md` |
| 1 | **Spécification fonctionnelle v1.1** : 83 exigences (dont scans SCN-001 à SCN-007), cas V01 à V32 ; intègre DEC 01–06, D07–D37 et D62 (périodes) | v1.1 r6 du 13/12/2026 | `claude/Specification_Trading_Automatise_v1_1.md` |
| 2 | Dossier d'architecture IBKR | v1.0 du 22/10/2026 | `Dossier_Architecture_Trading_Automatise_IBKR_v1_0.docx` |
| 2bis | Kit Claude Code : CLAUDE.md, ARCHITECTURE, STRATEGY_TEMPLATE, BACKLOG_P1, NOAM_RULES (correspondance SPEC → YAML) | v0.2 du 12/12/2026 | `claude/app/` |
| 3 | Dossier de réalisation (backlog ChatGPT) | v1.0 du 23/10/2026 | `claude/Dossier_Realisation_Backlog_v1_0.md` |
| 3bis | Feuille de route données et backtest (sprints S1 à S7) | r1 du 05/12/2026 | `claude/NOAM_Feuille_de_route_donnees_backtest.md` |
| — | Spécification v1.0 (historique, remplacée par la v1.1) | v1.0 du 23/10/2026 | `claude/Specification_Trading_Automatise_v1_0.md` |
| — | Compléments scans SPEC, ARCH et REAL + note d'impact (historique, intégrés à la v1.1) | v0.2 du 26/10, v0.1 du 25/10 | `Complement_*_v0_2.docx`, `Note_Impact_*` |
| — | Spécification v0.3 (historique) | v0.3 | `Specification_Trading_Automatise_v0_3.docx` |
| — | Définition des scans (squelette, titres seuls) | — | `Définition des scans.docx` |

## 3. Décisions validées par le propriétaire

| Date | ID | Décision |
|---|---|---|
| 22/10 | D01 | Le terme B14 du SA est supprimé (u = 0). |
| 23/10 | D02 | Progressive exposure défensive : START et DD1 à DD4, baisse après 2 pertes ou une dette de 4R, retour après +6R et 3 gains. Permission exceptionnelle après 7 gains, 19,8R et 5 séances (MM-009). |
| 23/10 | A05 | Après un arrêt partiel en J4, les stops sont conservés ou relevés, jamais abaissés. Toutes les ventes de 30 % portent sur le restant. |
| 26/10 | DEC 01 | Formule d'extension TC2000 : ((C − SMA50)/SMA50 × 100) / ((ATR14/C) × 100). |
| 26/10 | DEC 02 | Power Consolidation = NR7 strict ; toute égalité échoue. |
| 26/10 | DEC 03 | Power Consolidation : volume de la séance > 90 000 titres (et non AVGV90 > 500 000). |
| 26/10 | DEC 04 | Le RVOL TC2000 est journalier : 100 × V / AVGV50 en pourcentage. |
| 30/10 | DEC 05 | « On achète avant la surextension » : filtre d'extension < 5 (formule DEC 01). Remplace MOM-004 (X50 > 5). |
| 30/10 | DEC 06 | Coûts : les coûts fixes lourds sur 10 kUSD sont acceptés ; la stratégie vise à terme des portefeuilles plus gros. |
| 11/12 | D07 | Application web + mobile en **Flutter**, backend **Python**, développement avec Claude Code. L'interface Streamlit prévue au S6 est abandonnée. |
| 11/12 | D08 | Déploiement **incrémental** : P1 = backtest seul, en local, sur les données du disque externe (DATA_ROOT = N:\Epsilon_Trading\NOAM_DATA, disque dur USB WD Elements 500 Go). Puis un **VPS uniquement pour le trading auto des stratégies validées**. |
| 11/12 | D09 | Mobile : suivi des positions et alertes, kill switch, consultation des résultats et des listes. Pas d'édition ni de lancement de backtest sur mobile. |
| 11/12 | D10 | **Hard rules** (voir D25 pour la liste définitive) : règles de compte indépendantes des stratégies, paramétrables, appelées « hard rules ». |
| 11/12 | D11 | Les règles de Noam sont consolidées dans la SPEC (v1.1, voir D38), relue en détail par le propriétaire. Le format de stratégie est indépendant du moteur, idéalement exportable. |
| 11/12 | D12 | Paliers DD1 à DD4 actifs dans NOAM v1 ; permission exceptionnelle MM-009 codée mais désactivée par défaut. |
| 11/12 | D13 | Univers : NYSE et Nasdaq, actions ordinaires et ADR ; sans ETF, warrants ni SPAC. |
| 11/12 | D14 | Tableau fondamental (EDGAR, point-in-time, phase P2) : PE TTM, CA et croissance, résultat net, marges brute/opérationnelle/nette, croissance du BPA, dette/capitaux propres, capitalisation, secteur (SIC). |
| 11/12 | D15 | Santé du marché pour NOAM = le **SA de la SPEC** (VIX > 20, SPY/QQQ/IWM vs SMA20, extension SPY vs SMA50, note de séance). Macro FRED = option future. |
| 11/12 | D16 | Stratégies en **YAML déclaratif** + briques Python. Multi-stratégies prévu dans l'architecture ; une seule stratégie active en V1. |
| 11/12 | D17 | Short : seulement le **support technique** dans le moteur et le format. |
| 11/12 | D18 | Mono-ticker : prévu dans le format, sans cas d'usage immédiat. |
| 11/12 | D19 | Compte en **USD** ; conversion affichable avec un taux saisi. |
| 11/12 | D20 | Périodes **paramétrables**. Premier objectif : savoir si la stratégie de Noam est rentable. |
| 11/12 | D21 | Coûts fixes sur tout le backtest : **commission 1,5 USD par ordre** ; slippage fixe proposé par Claude. Monte Carlo en P2. |
| 11/12 | D22 | Environnement : **Windows**, Git installé, Flutter à installer ; scripts du kit S1 intégrés dans `backend/`. |
| 12/12 | D23 | *(Remplacée par D62.)* **Périodes par défaut** (modifiables dans l'interface et dans le YAML) : échauffement 252 séances ; exploration 2018–2024 ; période verrouillée 2025–2026 ; walk-forward seulement si réglage de paramètres. |
| 12/12 | D24 | **Slippage** par palier de liquidité (dollar-volume 20 j) : > 100 M$ 5 pb, 20–100 M$ 10 pb, < 20 M$ 20 pb, minimum 1 cent ; gap = ouverture ; même barre stop + objectif = scénario défavorable. Si trop coûteux en calcul, valeur fixe majorante. |
| 12/12 | D25 | **Hard rules définitives** : (1) au plus **2 risky trades** (une tranche a un stop sous le point d'entrée) ; free trades illimités (tous les stops **≥** entrée, BE inclus) ; sans slot libre, pas de position ; statut mis à jour à chaque remontée de stop. (2) Au plus **3 nouvelles positions par séance**. (3) Aucune ouverture **la veille d'un événement macro majeur**. (4) Aucun achat si **earnings dans les 3 jours**. (5) Earnings en portefeuille : **conserver si et seulement si gain depuis l'entrée ≥ 3 ADR** (en %) ; sinon clôture avant l'annonce. Les plafonds d'exposition EXP-006 ne sont **pas** des hard rules : ils relèvent de la section risque de la stratégie. |
| 12/12 | D26 | **ATR14 = moyenne simple (SMA) du True Range sur 14 séances** (défaut TC2000). Remplace le Wilder de la SPEC partout. |
| 12/12 | D27 | **RS** = ((RSL / RSL25) − 1) × 100, avec RSL = clôture du titre / clôture du SPY (proxy du S&P) : surperformance sur 25 séances. |
| 12/12 | D28 | **Prises de profit d'extension** : 30 % du restant à chaque palier 8, 9, 10, 11 de l'extension DEC 01. |
| 12/12 | D29 | Scans : 6M = 126 séances (3M = 63, 1M = 21) ; Top 10 % = percentile ≥ 90 sur l'univers du jour ; plus haut 52 semaines = 252 séances sur le High, égalité incluse ; prix minimum découverte > 1 USD, achat > 5 USD et 20 M$/jour (MAR-002). |
| 12/12 | D30 | Gap : mesuré à l'ouverture officielle (Open / Close D−1 − 1). EP Catalyst hors V1 (gardé en mémoire). Scans intraday hors V1. |
| 12/12 | D31 | Earnings historiques : dates réelles EDGAR (8-K item 2.02) ; heure inconnue = avant l'ouverture. Calendrier macro 2016–2026 (FOMC, CPI, PCE, Jackson Hole) construit par Claude à partir des sources officielles. |
| 12/12 | D32 | Short QQQ : fiche rédigée (brouillon), **non chargée** dans l'application ; servira à valider le support du short plus tard. |
| 12/12 | D33 | Dépôt GitHub **public** dans un premier temps, privé ensuite. Aucun secret, identifiant de compte ni donnée de marché dans le dépôt. |
| 12/12 | D34 | **RS en hausse** = RS25 > 0. La condition « ligne RS au-dessus de sa MM50 » (MOM-001) devient **optionnelle** (paramètre activable, désactivé par défaut), pour mesurer son effet sur la sélection. |
| 12/12 | D35 | **Durée de surveillance** : les scans de Noam sont weekly ; un titre retenu reste surveillé **une semaine** (5 séances). |
| 12/12 | D36 | **Seuil du scan Gap** : **2 %** à l'ouverture officielle, modifiable dans le template de stratégie. Le scénario d'entrée « OR avec gap » garde la règle SPEC (tout gap positif). |
| 12/12 | D37 | **RVOL = 100 × V / AVGV50** (en %). En séance, V = volume cumulé depuis 9 h 30, hors prémarket ; seuils ENT-002 inchangés (20 / 40 / 60 %). Remplace la moyenne sur 20 séances d'ENT-001. |
| 12/12 | D38 | **SPEC v1.1** rédigée à la demande du propriétaire : elle intègre toutes les décisions ci-dessus et le catalogue des scans (SCN-001 à SCN-007), et remplace la v1.0. `NOAM_RULES.md` du kit devient une table de correspondance SPEC → sections du YAML. |
| 12/12 | D39 | **Rétention avec hystérésis dans le profil de référence** (SPEC SCN-006) : entrée dans la cohorte Weekly par un scan (≥ 90) ; maintien une semaine de plus si socle SCN-001 vrai et percentile(MOM) ≥ 80, vérifié en fin de semaine ; sortie après 20 séances sans nouvelle détection ; validation technique quotidienne inchangée. Variante fixed (5 séances) gardée pour comparaison. |
| 12/12 | D40 | SC-W05 RS New High = nouveau plus haut de la ligne RSL sur 21 séances, égalité incluse. |
| 12/12 | D41 | ADR20 > 4 strict dans les scans et les filtres d'achat. |
| 12/12 | D42 | **Deux formules d'extension conservées**, chacune là où Noam l'utilise : formule du Dashboard (C − SMA50) / ATR14 pour le SPY dans le SA ; DEC 01 pour les actions (= formule du Dashboard × C / SMA50). |
| 12/12 | D43 | **Validité des scans quotidiens** : Gap = la séance du gap uniquement ; Power Consolidation = 5 séances (jonction avec le recalcul Weekly et l'hystérésis). |
| 12/12 | D44 | **Source du daily** (mesure P1-02 étape B sur 2018-01 et 2026-11, titres liquides) : les OHLC de day_aggs Massive sont ceux de la séance normale avec la clôture officielle (H et L identiques à la séance dans 99 % des cas). → OHLC de day_aggs jusqu'au 2026-12-04 ; reconstruction depuis la minute à partir du 2026-12-07 (clôture approchée par l'Open de la barre de 16:00, sinon le close de 15:59 ; environ 25 séances concernées, source signalée). |
| 12/12 | D45 | **Volumes** : le volume de day_aggs est consolidé sur toute la journée (≥ volume 04:00–20:00, de 9 à 20 % au-dessus de la séance). On garde V (consolidé, comme TC2000) pour les scans, AVGVn, AVGV90 > 500 000, V > 90 000 et le volume en dollars ; et V_RTH (somme minute 09:30–16:00) pour le dénominateur du RVOL, dont le numérateur est le volume de séance cumulé. La barre minute de 16:00 (fixing + after-hours) reste stockée mais ne sert ni aux signaux ni aux stops intraday. |
| 12/12 | D46 | **V_RTH inclut la barre de 16:00** : l'enchère de clôture fait partie de la séance normale (poids médian 0,4 % du volume de séance). |
| 12/12 | D47 | **Disque de données** : N: est un disque dur USB (~30 Mo/s), pas un SSD. Critère de lecture de 200 tickers d'une séance assoupli à < 2 s à froid et < 0,2 s en cache (seuil relevé de 0,1 à 0,2 s pour éviter un test instable) ; pré-lecture de la séance suivante prévue dans la passe B (P1-09). Si les backtests sont trop lents, `base/` passera sur un SSD externe USB-C. |
| 12/12 | D48 | **Univers (P1-03)** : places XNYS et XNAS ; **NYSE American (XASE) exclu par défaut** (paramètre `exchanges`) ; types CS et OS = actions ordinaires, ADRC, NYRS et GDR = ADR ; titres sans type exclus et comptés ; symboles de test exclus ; titres « when-issued » exclus (doublons du titre définitif). Environ 4 600 (2017) à 5 400 (2022) titres par séance. |
| 12/12 | D49 | **Identité** : instrument_id ancré sur le share_class_figi, sinon composite_figi, sinon CIK, sinon (symbole, première séance) (ADR 0008). Titre successeur sous le même symbole avec FIGI différent (holding, changement de domicile, nouveau CUSIP) : relié au même instrument si la cotation est ininterrompue et le prix continu (saut ≤ 50 %) ou si le saut s'explique par un split validé ; sinon, deux instruments. |
| 12/12 | D50 | **Prix ajustés** : à une date t, les indicateurs voient les prix ajustés des seuls splits déjà survenus (« prix à l'échelle du jour t », ADR 0009). Les splits contredits par les prix bruts sont rejetés et listés. |
| 12/12 | D51 | **SPAC** : exclues avant fusion par heuristique (SIC 6770, nom, unités et warrants associés), impact quasi nul (une SPAC ne passe pas ADR > 4 %). **SIC** : Massive ne fournit pas de SIC daté ; SIC actuel utilisé, limite documentée, sans impact en V1 (tous les trades sont SWING). |
| 12/12 | D52 | **Earnings inconnus** (couverture EDGAR 71 à 77 % de l'univers, manques surtout sur les ADR qui déposent des 6-K) : dans le profil de référence, un titre sans date d'annonce connue **n'est pas bloqué** à l'achat (option C) ; le trade est marqué `earnings_unknown` et rapporté séparément. Variante « inconnu → bloqué » conservée. Heuristique sur les 6-K des émetteurs étrangers (option B) mesurée, non activée sans accord. Contrepartie acceptée : ces titres peuvent traverser une annonce sans protection HR-04 ni HR-05. |
| 12/12 | D53 | Annonce horodatée **pendant la séance** : traitée comme une annonce avant l'ouverture pour HR-05 (sortie à la clôture de la veille). |
| 12/12 | D54 | Calendrier macro : seuls les événements **programmés** et connus à l'avance (FOMC réguliers, CPI, PCE, Jackson Hole) ; pas les réunions d'urgence. Source officielle sur chaque ligne. |
| 12/12 | D55 | **HR-03, jour de bourse fermée** : un événement macro qui tombe un jour sans séance (ex. Vendredi saint) bloque la dernière séance qui le précède (`closed_day_event: last_session_before`). |
| 12/12 | D56 | **Earnings, date inconnue** = aucune annonce connue à ±100 jours de la séance (`unknown_window_days: 100`). **Repli 10-Q/10-K** pour les sociétés sans 8-K 2.02 (aucun 8-K 2.02 de −75 à +5 jours) : date approchée `10q_proxy` ; HR-04 bloque les 7 jours qui précèdent (`proxy_blackout_days: 7`), HR-05 utilise la même fenêtre. Couverture de l'univers portée de 71–77 % à 77–82 % ; titres qui passent les filtres sans date : 13 à 22 % selon l'année. |
| 12/12 | D57 | **Sauts de type regroupement non expliqués** (hausse au ratio 2, 3, 4, 5 ou 10 avec volume en rapport inverse, sans split validé) : titre exclu de l'univers dès la séance du saut et pendant les 252 suivantes (14 titres sur 10 ans). Les baisses sont seulement signalées. Contrôle permanent dans `build-reference`. |
| 12/12 | D58 | **Dates de résultats des émetteurs étrangers (6-K)** : lecture de la page de garde des 6-K sur EDGAR (gratuit, ≤ 5 requêtes/s) pour les 1 108 émetteurs qui passent au moins une fois les filtres techniques. Pilote sur 10 ADR (2024), puis téléchargement restreint aux 6-K à ±100 jours d'une séance qui passe les filtres (~51 000 requêtes, ~3 h). Extension à tous leurs 6-K possible plus tard. |
| 13/12 | D59 | **Dates tirées des 6-K** : traitées comme exactes, décalées d'une séance plus tôt (`sixk_shift_sessions: 1`), puis règles normales (HR-04 : 3 jours ; HR-05 : sortie la veille). La fenêtre de 7 jours reste réservée aux dates approchées 10-Q/10-K. Pièces 99.1 des 6-K sans titre téléchargées. |
| 13/12 | D60 | **Taille des listes** : les « ~300 titres » de la feuille de route désignent la watchlist (titres retenus par au moins un scan, après rétention), pas la liste ACTIONNABLE. Pratique du propriétaire : 50 à 100 titres actionnables en permanence, certains imparfaitement dans les règles ; le filtre décisif était le passage en minute et le breakout. Le juge final de l'entonnoir est le nombre de trades par mois : **8 à 10 en moyenne** en swing trading (pratique du propriétaire, précisée le 13/12), soit environ une entrée toutes les 2 à 3 séances. L'extension EXT50 < 5 reste stricte. |
| 13/12 | D61 | Règles fermées (défauts de Claude Code validés) : impulsion de CON-001 mesurée de clôture à clôture ; une égalité de High casse le pivot (TEC-001, TEC-005) ; validité Gap = 1 séance ; mode de rétention fixe = sortie à la première fin de semaine sans détection. |
| 13/12 | D62 | **Trois périodes** (remplace D23), modifiables par run dans l'interface et dans le YAML (`research.periods`), sans chevauchement : **échauffement** 252 séances (2017, hors mesure) ; **entraînement** 2018–2022 : calibrage libre (entonnoir, variantes, performances) ; **test** 2023–2024 : on y joue les variantes retenues sur l'entraînement, chaque run sur le test incrémente le compteur d'essais affiché dans les rapports ; **validation** 2025–2026 : verrouillée, un seul run par configuration retenue, après déverrouillage explicite journalisé (`--unlock-validation`). Le walk-forward reste réservé au réglage de paramètres. |
| 13/12 | D63 | **Bad ticks** (mesure du 13/12, ADR 0014) : filtre minute à **5 %** au-dessus (ou au-dessous) des corps des 5 barres de chaque côté, sans confirmation par une voisine ; exemptions : barre de 9 h 30 (enchère) et reprise après suspension ≥ 5 min ; la barre de 16 h 00 reste filtrée. Corrections stockées dans une **table à part** appliquée à la lecture (base minute et raw/ inchangées), version des réglages dans le manifest de chaque run. `high_rth` / `low_rth` du daily calculés sur le minute nettoyé, correction de day_aggs au-delà de **X = 1 %** ; Open, Close, Volume de day_aggs conservés. Incidents connus listés à part (NYSE 2024-06-03 : barres ignorées). Les trades dont l'entrée, un stop ou un objectif dépend d'une barre corrigée ou exemptée sont marqués et comptés. Tout nouveau défaut de données va dans `docs/data_issues.md` et ne bloque l'avancement que s'il fausse des trades. |
| 13/12 | D64 | **Critères du verdict, fixés avant tout résultat** (P1-17), nets de coûts : sur l'entraînement, au moins **100 trades** ; espérance **> 0,15 R** avec borne basse de l'intervalle à 95 % **> 0** ; profit factor **≥ 1,3** ; espérance toujours > 0 avec **coûts × 2** et **sans les 5 meilleurs trades** ; drawdown maximal **≤ 27 %** ; durée maximale **sous l'eau ≤ 12 mois** ; espérance supérieure à au moins **90 % des tirages d'entrée au hasard** (mêmes titres ACTIONNABLES, même gestion, dates d'entrée tirées au sort, 200 tirages) ; puis espérance **> 0 sur le test** 2023–2024. Tous les critères doivent être remplis ; un critère manqué ne se rattrape pas en changeant le seuil après coup. |
| 13/12 | D65 | **Diagnostic d'un run** (écran et rapport, P1-18, après le premier verdict) : (1) classement des pertes par façon de sortir, MAE/MFE ; (2) conditions simples à l'entrée qui reviennent dans les pertes ; (3) **trades fantômes** : même entrée et même gestion sur les signaux écartés par un seul critère ou par une hard rule, espérance comparée aux trades retenus ; (4) voisinage des paramètres déclarés réglables (`research.tunable`). **Garde-fous contre le surapprentissage** : analyse sur l'entraînement seulement ; une condition n'est proposée que si elle porte sur ≥ 30 trades, garde le même signe au moins 4 années sur 5 et une explication de trading écrite ; une seule condition par proposition (pas de combinaisons) ; nombre de conditions testées affiché avec le nombre attendu par hasard (test par permutation) ; toute proposition devient une variante jouée sur le test et comptée comme un essai ; les hard rules sont mesurées, jamais assouplies depuis cet écran. |
| 13/12 | D66 | **Choix de la variante de base** (V0 à V3, réglages du YAML) : on retient la plus fidèle aux règles de Noam, dans l'ordre V0, V1, V2, V3, qui atteint en moyenne **8 à 10 trades par mois sur l'entraînement**. Mesure faite dès que les passes A à C tournent, en comptant les trades **sans regarder les gains**. |
| 13/12 | D67 | **Entrée au hasard** (référence de D64) : même liste ACTIONNABLE, jour tiré au sort dans la fenêtre de validité du titre ; entrée à l'**Open de la barre de 09:35** (aucune entrée avant, MAR-003), slippage et coûts normaux ; stop à entrée − k × ATR14 de D−1, avec k = distance médiane entrée–stop (en ATR) des vrais trades du même run ; gestion en R, dimensionnement, hard rules et passe C identiques ; 200 tirages, graine fixée. Variante pour information seulement : entrée au premier déclenchement de la stratégie ce jour-là (isole l'apport du choix du jour). |
| 13/12 | D68 | **Déclencheur d'entrée** (P1-09) : (1) un seul seuil T = max(High de 09:30–09:35, pivot de base) + 1 tick, actif dès 09:35 ; il réunit ENT-005, ENT-006 et ENT-007 (si le High de l'OR est sous le pivot, T = pivot + 1 tick). (2) **Gap négatif** (ouverture strictement sous la clôture de la veille) : pas de scénario opening range ce jour-là ; seule la cassure du pivot (ENT-007, T = pivot + 1 tick, nouveau franchissement après 09:35) reste possible. Ouverture égale à la clôture : ENT-006. (3) **Réarmement** : après un signal refusé (VWAP, RVOL, distance ATR) ou non exécuté (EXE-003), un nouveau signal exige une clôture minute sous T puis un nouveau passage au-dessus ; jamais de rattrapage. Nouvelle entrée possible le même jour après une sortie (compte pour HR-02), un seul trade par titre à la fois. (4) **Fin de la fenêtre d'entrée** : 30 minutes avant la clôture (MAR-003), soit 15:30, ou 12:30 les jours de séance écourtée. |
| 14/12 | D69 | **RVOL et capitalisation** (P1-09) : la lecture de la SPEC est confirmée : RVOL = volume cumulé depuis 09:30 / moyenne du volume de séance complet sur 50 jours (pas de volume normalisé à la même heure, ENT-001) ; seuils 20 / 40 / 60 % selon l'heure (ENT-002). Le filtre ne vaut que sous 10 Md$ de capitalisation : en P1, la capitalisation **point-in-time** est calculée = nombre d'actions du dernier dépôt EDGAR connu à D−1 (dei:EntityCommonStockSharesOutstanding, 10-Q/10-K/20-F) × clôture de D−1, à l'échelle du jour ; sans donnée, le filtre reste appliqué. Un RVOL sous le seuil est FAUX (motif « capitalisation inconnue » à part), jamais INCONNU. |
| 14/12 | D70 | **Variante de référence = V2** (complète D66, comptages D69 sur l'entraînement, sans gains) : aucune variante n'atteint 8 à 10 titres-jours exécutés par mois (borne haute avant passe C : V0 1,7 ; V1 2,4 ; V2 6,4 ; V3 7,5). V2 (base min(4 × ADR20, 35 %) sur 5 à 25 séances, TEC-007 en bonus) est retenue : elle porte l'essentiel du gain de volume en restant dans l'esprit de la pratique du propriétaire. V0 (règles strictes) est rapportée pour information. **Les règles d'entrée de Noam (RVOL ENT-002, distance ATR ENT-003, VWAP) ne sont pas assouplies pour atteindre un nombre de trades** : leur utilité se mesure par les trades fantômes du diagnostic (P1-18), sous les garde-fous de D65. Âge maximal du nombre d'actions pour MKT_CAP : celui de FON-001, 180 jours après un 10-Q, 550 jours après un 10-K ou 20-F ; au-delà, capitalisation inconnue (filtre RVOL appliqué). |

## 3bis. Avancement

- **30/10** — Étape 1 : échantillon daily, script de téléchargement Massive, parité TC2000 prévue.
- **11/12** — **S1 terminé et vérifié** (rapport d'intégrité OK du 11/12, `F:\NOAM_DATA`) :
  - day_aggs et minute_aggs : 2 495 séances chacun, du 03/01/2017 au 04/12/2026, aucune séance NYSE manquante, aucun fichier manquant ni illisible ; daily 0,49 Go, minute 46,74 Go.
  - Référentiel : tickers actifs et radiés, types, splits, 120 instantanés mensuels. CBOE VIX et SEC (3 fichiers) téléchargés.
  - Table `base/daily_brut` : 24,8 M lignes, 0,51 Go ; de 9 458 tickers (2017) à 14 669 (2026) tous types confondus, avant filtre D13. Les jours de semaine sans fichier correspondent aux fermetures NYSE, y compris le 05/12/2018 (G. H. W. Bush) et le 09/01/2025 (J. Carter).
  - L'archive s'arrête le 04/12/2026, donc **avant** le changement overnight des day aggs Massive du 07/12/2026 : le daily historique n'est pas concerné. Le sujet reviendra pour les mises à jour live.
  - Conséquence : avec des données à partir du 03/01/2017 et 252 séances d'échauffement, les premiers signaux complets sont possibles début janvier 2018, ce qui correspond au début de la période d'exploration (D23).
- **12/12** — Kit Claude Code livré (`claude/app/`, v0.2) : CLAUDE.md, ARCHITECTURE.md, STRATEGY_TEMPLATE.md, BACKLOG_P1.md, NOAM_RULES.md, fiche short QQQ.
- **12/12** — **SPEC v1.1** livrée puis révisée (r3) : toutes les questions de règles fermées (D39 à D43).
- **12/12** — **P1-00 à P1-02 terminés** (dépôt `Epsilon_Trading`) : monorepo, CLI `noam`, CI ; ingestion portée (`noam data download|verify|check`), archive à jour jusqu'au 11/12/2026 (2 500 séances) ; base Parquet : minute de séance 52 Go (3,53 Md barres), `daily_raw` 24,9 M lignes. Symboles de test repérés (ATEST.G, ZXZZT, IBO ?) à exclure en P1-03.
- **12/12** — **P1-03 terminé** : dernier téléchargement de l'API Massive fait (détails, changements de symbole, splits, 454 510 dividendes depuis 2016) ; 25 086 instruments ; univers point-in-time validé (CELG, FB → META, AAPL/TSLA/NVDA/IBO, SPY exclu).
- **12/12** — **P1-04 terminé** (calendrier XNYS, VIX, SPY, QQQ, IWM, 11 ETF sectoriels) ; **P1-05** : 168 352 annonces de résultats EDGAR ; calendrier macro en cours (accès web autorisé).
- **13/12** — **P1-05 terminé** (earnings : 8-K, repli 10-Q/10-K, 6-K ; titres actifs sans date de résultats ramenés à 4–8 %). **P1-06 sur données réelles** : magasin de features en 6 min ; watchlist 65 à 210 titres par séance (médiane annuelle), ACTIONNABLE 2 à 8,5 ; défaut de données repéré (High/Low aberrants, ex. NVDA 2024-06-10) ; élargissement de la base CON-001 à l'étude.
- **13/12** — **Maquettes de l'application** (canevas Design, thème A sombre et clair) : résultats, entonnoir avec sensibilité des critères, stratégie réglable sans YAML, lancement avec périodes et progression, comparaison de runs, données, mobile.
- **13/12** — **Mesure des bad ticks** (a) à (c) terminée : les mèches daily > 50 % sont surtout de vrais mouvements (titres illiquides, reprises après suspension) ; filtre minute proposé à 5 % avec exemption de la barre d'ouverture ; colonnes `high_rth`/`low_rth` dans `daily_raw` ; décision D63. Le soir : **P1-07 terminé** (schéma des stratégies, `noam strategy validate`, trois périodes D62), 51 993 corrections minute, HAPP expliqué (mouvement réel sous le symbole PAVS, pas un défaut), contrôle permanent ajusté/brut sur 24 920 instruments sans défaut ; 391 tests verts.

## 4. Points ouverts

- **Rendement de l'entrée** (P1-09, 14/12) : 52 titres-jours exécutés en 5 ans sur l'entraînement (0,87 par mois) contre 8 à 10 visés (D60, D66) ; RVOL premier motif de refus. Après D69 (capitalisation) : V0 1,7 / V2 6,4 / V3 7,5 par mois en borne haute ; tranché par D70. Le nombre réel de trades par mois viendra de la passe C (P1-11), à 10 000 $ et 50 000 $.
- **SPEC v1.1 r4** : plus aucun point ouvert de règle (section 20 fermée le 12/12).
- **Effet des coûts sur petit capital** (SPEC § 15 et EXE-004) : avec 10 000 USD et 1,5 USD par ordre, tout budget de risque < 30 USD interdit le montage à trois stops (règle coûts ≤ 20 % du risque). À observer dans les premiers résultats.
- **Sauvegarde** : copier `raw/` (~48 Go) sur un autre support avant la résiliation de Massive ; le disque de données est un disque dur unique.
- **Abonnement Massive Developer** : couper le renouvellement automatique ; garder l'accès jusqu'à la fin de la période payée pour faire P1-03 (référentiel point-in-time) et compléter éventuellement par l'API (événements de changement de ticker, détails des titres radiés).
- CR-01 à CR-08 du backlog ; protection des 3 stops avec fills partiels chez IBKR (CR-05) ; historique causal des earnings (CR-06).

## 5. Avis de faisabilité (30/10/2026)

Faisable pour un particulier compétent en informatique, en validant d'abord l'existence d'un edge par un backtest, puis en industrialisant. Quality/Growth fondamental, EP/POSITION et l'exception restent hors V1.

## 6. Mémos pour plus tard

- **Live Market Scan** (hors V1, SCN-007) : scan en séance sur les critères tendance haussière puissante, prix au-dessus des MM, momentum, RS en hausse, ADR > 4 %, action pas trop étendue, breakout d'une consolidation (baisse des volumes et contraction de la volatilité) ; puis critères de timing : RVOL élevé au moment de l'entrée et potentiel par rapport à l'ATR < 60 %.
- **EP Catalyst** : hors V1 (SCN-005), à reprendre plus tard.
