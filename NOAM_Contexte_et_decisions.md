# NOAM — Contexte et journal des décisions

Point d'entrée du projet. À lire en premier à chaque session. Mis à jour le 12 décembre 2026 (r2).

## 1. Le projet

Automatiser en Python avec Interactive Brokers une stratégie long momentum sur actions US (NYSE et NASDAQ) issue d'une formation de trading (Plan de Trading, captures Noam, Dashboard WSA, scans TC2000).

- Sélection en daily après la clôture : scans puis filtres de tendance, momentum et base.
- Entrée intraday dès 9h35 New York : cassure de l'opening range de 5 minutes ou du pivot de base, avec VWAP, RVOL, stop au LOD et distance au plus 0,60 ATR.
- Gestion SWING sur 3 tranches de stops, ou POSITION, avec conservation sur plusieurs jours ou semaines.
- Risque : 1 % de l'equity × SA, plafonné à 2,5 %. Paliers défensifs DD1 à DD4. Permission exceptionnelle unique (MM-009).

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
| 0 | **Ce journal des décisions** (prime sur la SPEC en cas d'écart) | 12/12/2026 r2 | `claude/NOAM_Contexte_et_decisions.md` |
| 1 | Spécification fonctionnelle (76 exigences, dont MM-008 et MM-009) | v1.0 du 23/10/2026 | `claude/Specification_Trading_Automatise_v1_0.md` |
| 1bis | Compléments scans SPEC, ARCH et REAL + note d'impact | v0.2 du 26/10, v0.1 du 25/10 | `Complement_*_v0_2.docx`, `Note_Impact_*` |
| 2 | Dossier d'architecture IBKR | v1.0 du 22/10/2026 | `Dossier_Architecture_Trading_Automatise_IBKR_v1_0.docx` |
| 2bis | Kit Claude Code : CLAUDE.md, ARCHITECTURE, STRATEGY_TEMPLATE, BACKLOG_P1 | v0.1 du 12/12/2026 | `claude/app/` |
| 3 | Dossier de réalisation (backlog ChatGPT) | v1.0 du 23/10/2026 | `claude/Dossier_Realisation_Backlog_v1_0.md` |
| 3bis | Feuille de route données et backtest (sprints S1 à S7) | r1 du 05/12/2026 | `claude/NOAM_Feuille_de_route_donnees_backtest.md` |
| — | Spécification v0.3 (historique) | v0.3 | `Specification_Trading_Automatise_v0_3.docx` |
| — | Définition des scans (squelette, titres seuls) | — | `Définition des scans.docx` |

Écart connu (CR-00) : l'ARCH cite 74 exigences et la SPEC v0.3, alors que la SPEC v1.0 en compte 76.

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
| 11/12 | D08 | Déploiement **incrémental** : P1 = backtest seul, en local, sur les données du SSD. Puis un **VPS uniquement pour le trading auto des stratégies validées**. |
| 11/12 | D09 | Mobile : suivi des positions et alertes, kill switch, consultation des résultats et des listes. Pas d'édition ni de lancement de backtest sur mobile. |
| 11/12 | D10 | **Hard rules** (voir D25 pour la liste définitive) : règles de compte indépendantes des stratégies, paramétrables, appelées « hard rules ». |
| 11/12 | D11 | `NOAM_RULES.md` est construit à partir de la SPEC v1.0 et des décisions, puis **relu en détail par le propriétaire**. Le format de stratégie est indépendant du moteur, idéalement exportable. |
| 11/12 | D12 | Paliers DD1 à DD4 actifs dans NOAM v1 ; permission exceptionnelle MM-009 codée mais désactivée par défaut. |
| 11/12 | D13 | Univers : NYSE et Nasdaq, actions ordinaires et ADR ; sans ETF, warrants ni SPAC. |
| 11/12 | D14 | Tableau fondamental V1 (EDGAR, point-in-time) : PE TTM, CA et croissance, résultat net, marges brute/opérationnelle/nette, croissance du BPA, dette/capitaux propres, capitalisation, secteur (SIC). |
| 11/12 | D15 | Santé du marché pour NOAM = le **SA de la SPEC** (VIX > 20, SPY/QQQ/IWM vs SMA20, extension SPY vs SMA50, note de séance). Macro FRED = option future. |
| 11/12 | D16 | Stratégies en **YAML déclaratif** + briques Python. Multi-stratégies prévu dans l'architecture ; une seule stratégie active en V1. |
| 11/12 | D17 | Short : seulement le **support technique** dans le moteur et le format. |
| 11/12 | D18 | Mono-ticker : prévu dans le format, sans cas d'usage immédiat. |
| 11/12 | D19 | Compte en **USD** ; conversion affichable avec un taux saisi. |
| 11/12 | D20 | Périodes **paramétrables**. Premier objectif : savoir si la stratégie de Noam est rentable. |
| 11/12 | D21 | Coûts fixes sur tout le backtest : **commission 1,5 USD par ordre** ; slippage fixe proposé par Claude. Monte Carlo en P2. |
| 11/12 | D22 | Environnement : **Windows**, Git installé, Flutter à installer ; scripts du kit S1 intégrés dans `backend/`. |
| 12/12 | D23 | **Périodes par défaut** (modifiables dans l'interface et dans le YAML) : échauffement 252 séances ; exploration 2018–2024 ; période verrouillée 2025–2026 ; walk-forward seulement si réglage de paramètres. |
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
| 12/12 | D34 | **RS en hausse** = RS25 > 0. La condition « ligne RS au-dessus de sa MM50 » (MOM-001) devient **optionnelle** (paramètre activable), pour mesurer son effet sur la sélection. |
| 12/12 | D35 | **Durée de surveillance** : les scans de Noam sont weekly ; un titre retenu reste surveillé **une semaine** (5 séances). Proposition de rétention prolongée à l'étude (voir § 4). |
| 12/12 | D36 | **Seuil du scan Gap** : **2 %** à l'ouverture officielle, modifiable dans le template de stratégie. Le scénario d'entrée « OR avec gap » garde la règle SPEC (tout gap positif). |
| 12/12 | D37 | **RVOL = 100 × V / AVGV50** (en %). En séance, V = volume cumulé depuis 9 h 30, hors prémarket ; seuils ENT-002 inchangés (20 / 40 / 60 %). Remplace la moyenne sur 20 séances d'ENT-001. |

## 3bis. Avancement

- **30/10** — Étape 1 : échantillon daily, script de téléchargement Massive, parité TC2000 prévue.
- **11/12** — Données S1 : tous les flat files sont sur le SSD. Conversion en Parquet après vérification d'intégrité.
- **12/12** — Kit Claude Code v0.1 livré (`claude/app/`) : CLAUDE.md, ARCHITECTURE.md, STRATEGY_TEMPLATE.md, BACKLOG_P1.md, fiche short QQQ. Prochain livrable : `NOAM_RULES.md` (à relire en détail par le propriétaire).

## 4. Points ouverts

- **Rétention dans la liste actionnable** (question du propriétaire, 12/12) : garder un titre au-delà d'une semaine tant qu'il respecte encore les critères ? Proposition de Claude : profil de référence = 1 semaine (fidèle à Noam) ; variante « rétention avec hystérésis » comparée dans un second run. Décision attendue.
- CR-01 à CR-08 du backlog ; protection des 3 stops avec fills partiels chez IBKR (CR-05) ; historique causal des earnings (CR-06).

## 5. Avis de faisabilité (30/10/2026)

Faisable pour un particulier compétent en informatique, en validant d'abord l'existence d'un edge par un backtest, puis en industrialisant. Quality/Growth fondamental, EP/POSITION et l'exception restent hors V1.

## 6. Mémos pour plus tard

- **Live Market Scan** (hors V1) : scan en séance sur les critères tendance haussière puissante, prix au-dessus des MM, momentum, RS en hausse, ADR > 4 %, action pas trop étendue, breakout d'une consolidation (baisse des volumes et contraction de la volatilité) ; puis critères de timing : RVOL élevé au moment de l'entrée et potentiel par rapport à l'ATR < 60 %.
- **EP Catalyst** : hors V1, à reprendre plus tard.
