# Architecture — NOAM

Version 0.1 du 12/12/2026. Document de référence technique. Les règles métier sont dans `NOAM_RULES.md` et les décisions dans `reference/NOAM_Contexte_et_decisions.md`.

## 1. Vue d'ensemble

```
                ┌───────────────────── disque dur USB (DATA_ROOT) ─────────────────────────┐
 Massive S3 ──► │ raw/ (immuable) ──► base/ (Parquet) ──► features/ (cache) ──► runs/      │
 SEC EDGAR ──►  │                     events/ (earnings, macro)   db/noam.sqlite            │
 CBOE VIX  ──►  └──────────────────────────────────────────────────────────────────────────┘
                              ▲                          ▲
                              │ DuckDB / Polars          │ SQLAlchemy
                ┌─────────────┴──────────────────────────┴──────────────┐
                │ backend Python (noam)                                 │
                │  data · features · strategy · engine · guards ·       │
                │  research · api (FastAPI + worker)                    │
                └───────────────┬───────────────────────────────────────┘
                                │ REST + WebSocket (OpenAPI → client Dart généré)
                ┌───────────────┴──────────────┐
                │ app Flutter (web, puis mobile)│
                └──────────────────────────────┘

 P3 : VPS Linux ── noam-live (mêmes paquets core/strategy/guards) ── IB Gateway ── IBKR
```

### Déploiement (décembre 2026, ADR 0036, `DEPLOIEMENT_VPS.md`)

```
PC Windows / téléphone ──Tailscale──► VPS OVH « noam-vps » (VPS-3 : 6 vCores, 12 Go, NVMe ; Ubuntu 24.04)
                                       ├─ /home/noam/Epsilon_Trading   dépôt git, Claude Code (tmux)
                                       ├─ /srv/noam_data               DATA_ROOT : base/ events/ db/ review/ logs/ tmp/ (NVMe)
                                       │     features/ runs/ dataset/  disque supplémentaire 50 Go, montés en bind
                                       ├─ noam-api (systemd)           FastAPI + worker, 127.0.0.1:8000
                                       ├─ Caddy :8080                  app web (/srv/noam_web) + /api → 127.0.0.1:8000
                                       └─ noam-backup.timer            sauvegarde quotidienne
                                                  │ rclone
                                       OVH Object Storage (SBG, privé)
                                       ├─ noam-data/    copie de DATA_ROOT, dont raw/ (archive immuable, pas sur le VPS)
                                       └─ noam-backup/  base (45 jours), runs/, review/, logs/
P3 : un second petit VPS « noam-live » (IB Gateway), sans historique minute.
```

Pare-feu limité à l'interface Tailscale : ni SSH ni l'app ne sont joignables depuis Internet. La copie Windows (`N:`) reste un retour arrière possible.

### Principes

1. **Un moteur, plusieurs horloges.** Les blocs de stratégie sont des fonctions pures. Le backtest les applique à l'historique ; le live les applique au flux IBKR. Seuls les adaptateurs changent (`MarketData`, `Broker`, `Clock`).
2. **L'entonnoir d'abord.** Chaque étage réduit la population et journalise ses motifs. On mesure le nombre de candidats par jour (médiane, p95, max) à chaque étage.
3. **Hard rules au-dessus des stratégies** (`guards/`), communes à toutes les stratégies d'un compte.
4. **Point-in-time strict** et données brutes immuables.
5. **Recherche honnête** : hypothèse écrite, période verrouillée, compteur d'essais.

## 2. Données

### 2.1 Organisation de `DATA_ROOT`

Sur le VPS, `DATA_ROOT=/srv/noam_data` sans `raw/` (rapatrié du bucket `ovh:noam-data` seulement si une reconstruction l'exige) ; `features/`, `runs/` et `dataset/` sont sur le disque supplémentaire (ADR 0036). `tmp/heavy.lock` est le verrou des commandes lourdes.

```
DATA_ROOT/
  raw/                         immuable (ajout seul), produit par noam data download (ex-kit S1)
    massive/day_aggs_v1/AAAA/MM/AAAA-MM-JJ.csv.gz
    massive/minute_aggs_v1/AAAA/MM/AAAA-MM-JJ.csv.gz
    massive/reference/         tickers (actifs, radiés, instantanés mensuels), types, splits ; api_AAAA-MM-JJ/ (détails, événements, dividendes)
    cboe/                      VIX
    sec/                       companyfacts, submissions
  base/                        régénérable depuis raw/
    daily_raw/   year=AAAA/part.parquet        OHLC bruts de séance normale, V consolidé, V_RTH, source (ADR 0007)
    daily_adj/   year=AAAA/part.parquet        par instrument_id, ajustés des splits à l'échelle de la dernière séance, facteur F(s) (ADR 0009)
    minute/      date=AAAA-MM-JJ/part.parquet  barres 1 min de séance normale, 16:00 incluse (is_close_bar), triées par ticker
    reference/   instruments, listings (intervalles de cotation datés), instrument_ciks, successors, splits (contrôlés), sic ; universe/year=AAAA/ (MAR-001, ADR 0008)
    market/      vix.parquet, proxies.parquet (SPY, QQQ, IWM, ETF sectoriels)
    fundamentals/ shares_outstanding.parquet  nombre d'actions par dépôt 10-Q/10-K/20-F/40-F, pour MKT_CAP point-in-time (D69, D70, ADR 0017)
  events/        earnings.parquet (EDGAR 8-K 2.02), macro_calendar.csv (FOMC, CPI, PCE, Jackson Hole)
  fundamentals/  facts_pit.parquet (P2)
  features/      <clé>/{buckets,pct,results}/bucket=NN.parquet, cascade/ (ADR 0013)
  runs/          <run_id>/ (voir §6)
  dataset/       <nom>.parquet, dictionnaire, comptes, manifeste (`noam lab dataset`, entraînement seulement, ADR 0032)
  review/        sessions.json : séances à étiqueter (`noam lab sessions`, jamais remplacé, ADR 0104) ; sessions_extra.json : séances de plus (D86, ajouts seulement) ; exemples_pivot_line/ (dessins de l'ADR 0033)
  db/noam.sqlite
  logs/
```

### 2.2 Choix de stockage

- **Daily** : tout le marché, ~6 000 titres × ~2 500 séances ≈ 15 M lignes. Tient en mémoire avec Polars (1 à 2 Go).
- **Minute** : partitionné **par date**, un fichier par séance, **trié par ticker** avec des row groups de ~50 000 lignes. Lire les 200 candidats d'une séance = une lecture filtrée (pushdown des statistiques de row group). Les barres 5 min sont dérivées à la volée (ou mises en cache par run).
- **Prix** : on conserve les bruts. Les indicateurs utilisent `daily_adj`. La simulation utilise les prix bruts négociables et applique les splits aux positions détenues (EXE-006) : c'est ce qui se passe en réel.
- **Identifiant stable** (ADR 0008) : `instrument_id` interne, ancré sur le FIGI de classe, sinon le FIGI composite, sinon le CIK, relié aux symboles datés. Un changement de symbole ne casse pas l'historique ; un symbole réutilisé par une autre société devient un autre instrument.
- **Univers point-in-time** (ADR 0008) : `universe(date)` renvoie les instruments cotés ce jour-là (radiés inclus jusqu'à leur dernière séance), NYSE et Nasdaq, actions ordinaires (CS, OS) et ADR (ADRC, NYRS, GDR), hors symboles de test et SPAC (heuristique).
- **Splits** (ADR 0009) : rattachés à l'instrument et contrôlés contre les prix bruts ; les indicateurs à la date t utilisent prix ajusté × F(s) / F(t), donc seulement les splits connus à t.
- **Séance normale** (ADR 0007) : `minute` ne garde que [ouverture, clôture] XNYS, clôture incluse. La barre de clôture (`is_close_bar`, enchère + after-hours de la minute) est stockée mais exclue des signaux et des déclenchements de stop intraday (D45).
- **Source du daily** (D44) : `day_aggs` jusqu'au 2026-12-04 (OHLC de séance, clôture officielle) ; reconstruction depuis la minute à partir du 2026-12-07 (Massive y inclut la session overnight), colonne `source`.
- **Calendrier** : `noam.core.calendar.xnys()` (sessions, ouverture et clôture en UTC, séances écourtées, `previous_session`, `minutes_since_open`), chargé une fois depuis `exchange_calendars`, est la seule source des séances pour les données, le moteur et le live.
- **Marché** (P1-04) : `base/market/vix.parquet` (CBOE, séances XNYS) et `proxies.parquet` (SPY, QQQ, IWM, ETF sectoriels SPDR, depuis `daily_adj`), sans trou sur 2017–2026.
- **Deux volumes** (D45) : `volume` (V, consolidé sur la journée) pour les scans, AVGVn et le volume en dollars ; `volume_rth` (V_RTH, somme minute de séance, barre de 16:00 et enchère de clôture comprises) pour le dénominateur du RVOL.

### 2.3 Événements

- **Earnings** (ADR 0010) : dates réelles des 8-K item 2.02 (EDGAR submissions), placées sur le calendrier par l'heure d'acceptation : `before_open`, `during_session`, `after_close`, `unknown` (traitée comme avant l'ouverture, D31) ; `reaction_session` = première séance qui réagit. Rattachées par CIK à chaque instrument qui l'a porté (`instrument_ciks`). Repli pour les sociétés sans 8-K 2.02 : un 10-Q/10-K sans 8-K 2.02 à −75/+5 jours devient une date approchée (`proxy`, earnings_proxy). Émetteurs étrangers : un 6-K dont le document principal (ou la pièce 99.1) annonce des résultats donne une date `6k_exhibit`, que les garde-fous avancent d'une séance (`guard_dates`, `sixk_shift_sessions`) puis traitent comme exacte (ADR 0012). Limite connue : la date réelle peut différer de la date annoncée à l'époque (CR-06) ; approximation acceptée (D31).
- **Earnings inconnus** (D52) : un titre sans aucune date d'annonce connue n'est pas bloqué à l'achat (`unknown_date_blocks: false` dans HR-04, variante `true` conservée) ; ses trades sont marqués `earnings_unknown` dans le journal des décisions et rapportés à part. Date inconnue = aucune annonce à ±100 jours (`unknown_window_days`). Date approchée : HR-04 bloque les 7 jours calendaires qui la précèdent (`proxy_blackout_days`), HR-05 suppose l'annonce au début de cette fenêtre (`proxy_window_days`). Pour HR-05, une annonce `during_session` est traitée comme `before_open` (`intraday_filing: before_open`, D53).
- **Macro** (ADR 0011) : `macro_calendar.csv` versionné dans le dépôt (`config/macro_calendar.csv`), validé et copié dans `events/` par `noam data build-macro` ; colonnes `date, time_et, type, source_url, note` ; événements programmés seulement (D54) ; `reaction_session` = la date si c'est une séance, sinon la suivante ; `eve_session` = dernière séance avant l'événement, bloquée par HR-03.

## 3. Features et langage d'expressions

- Bibliothèque d'indicateurs vectorisés Polars, calculés **une fois par jeu de features** et mis en cache (`features/<clé>/`). La clé dépend des règles demandées (texte canonique), de la version du code et des fichiers d'entrée. Les instruments y sont répartis en 32 paquets : chaque indicateur de série est calculé sur tout l'historique de l'instrument ; les percentiles sont calculés par séance sur tout l'univers (ADR 0013).
- Conventions de calcul figées (D26, D27, DEC 01) : `ATR14` = SMA du True Range sur 14 ; MM = SMA ; RS = ((RSL/RSL25) − 1) × 100 avec RSL = C / C_SPY ; extension DEC 01.
- **Langage d'expressions TC2000-like** pour écrire les conditions des stratégies (`C > AVGC50 AND ADR20 >= 4`), compilé en expressions Polars. Grammaire et fonctions : `STRATEGY_TEMPLATE.md` §4. Il rend les stratégies lisibles, portables et indépendantes du code Python.
- Toute feature daily d'une séance D n'est disponible qu'après la clôture de D (`available_at = close(D) + délai`). Le moteur décale automatiquement d'une séance pour les décisions intraday de D+1.

## 4. Moteur de backtest en trois passes

Le chemin de prix d'un trade (quand il entre, quand chaque stop ou objectif est touché) **ne dépend pas du portefeuille**. Seuls le fait de prendre ou non le trade et sa quantité en dépendent. On sépare donc :

```
Passe A  Entonnoir (daily, vectorisé, parallélisable par année)
         univers(D) → régime(D) → étages du funnel → liste ACTIONNABLE pour D+1
         sortie : funnel_log (membres, étage atteint, motifs, niveaux figés : pivot, ADR, ATR…)

Passe B  Chemins de trades (intraday, parallélisable par séance)
         pour chaque candidat de D+1 : barres 1 min → déclencheurs d'entrée → pour chaque signal,
         chemin complet jusqu'à la sortie selon les règles de gestion (stops, BE, partiels, J4,
         extensions, sortie de tendance, earnings), en unités de prix et de R_prix
         sortie : trade_paths (signal, événements horodatés, prix, motifs) — sans quantités,
         et paths (un chemin par signal exécuté et par montage : trois stops, stop unique ; ADR 0021),
         session_note (entrées de la note de séance de la SA à chaque minute de décision)
         et marks (prix des chemins ouverts aux minutes de décision et à la clôture ; ADR 0024)

Passe C  Portefeuille (séquentielle, rapide, sur la liste d'événements triés)
         régime intraday (SA) → hard rules → sizing (risque % × SA × palier DD, plafonds)
         → quantités entières et tranches → coûts → PnL, R_monétaire, r, paliers DD, equity
         sortie : trades, fills, equity quotidienne, journal des décisions, paliers DD, trades à blanc,
         profil de référence + profil défensif de comparaison dans defensive/ (D77, ADR 0026),
         stats.md (comptes seulement) ; runs/portfolio/<id>/<période>_<hash>_<capital>usd (ADR 0024)
```

Avantages : la passe B, la plus lourde, se parallélise et se met en cache ; on peut rejouer la passe C seule pour comparer des règles de risque, des hard rules ou des coûts sans resimuler l'intraday ; le Monte Carlo (P2) ne coûte presque rien.

### 4.1 Couplages à traiter explicitement

- **Ventes partielles et arrondis** : la passe B émet des événements en pourcentage du restant ; la passe C les convertit en quantités entières (règle du plus grand reste, MM-006, TG-003).
- **Slot risky** : un trade libère son slot quand tous ses stops sont ≥ entrée et confirmés. La passe B horodate cet événement ; la passe C l'utilise pour les hard rules.
- **SA intraday** : les termes gap, watchlist et Top10 sont calculés en passe B (indépendants du portefeuille, `session_note`). Le terme *Holdings* dépend des positions détenues et se calcule en passe C sur les `marks` de la passe B (dernier cours connu à t, ADR 0024).
- **Plusieurs signaux pour un même titre** : la passe B émet tous les signaux valides de la séance ; la passe C prend le premier autorisé (un seul trade par symbole à la fois).
- **Classement des signaux simultanés** : clés `risk.priority` lues à D−1 et portées par les signaux de la passe B (Quality Growth, rating, `instrument_id`, EXE-005), appliquées en passe C.
- **Equity** : espèces + positions au dernier cours connu, lu dans les `marks` de la passe B (clôture de D−1 tant que le titre n'a pas traité). Les quantités sont en actions à l'échelle de J1 ; un split les multiplie par le `scale` du chemin.

### 4.2 Résolution des chemins

- Barres 1 min sur toute la détention (P1-10, ADR 0021) : une seule boucle de séances lit les candidats et les titres détenus ; dans une séance, un chemin saute à la prochaine barre où un stop, un niveau ou une revue peut agir.
- Option `path_resolution: daily_with_minute_fallback` (reportée) : pour les jours suivants, barres daily, avec repli sur la minute uniquement quand une même journée touche plusieurs niveaux (ambiguïté). Elle n'économise rien tant que la partition minute de chaque séance est lue pour les candidats.
- Un **mode de référence** événementiel (boucle minute par minute, identique au runtime live) sert à valider la passe B + C sur un échantillon : un test d'équivalence compare les deux (`noam reference`, ADR 0027). Il réutilise les mêmes blocs, découpés pas à pas (chemins, carnet de chemins, portefeuille).
- **Minute de décision** : une entrée se décide à la minute du fill (minute du signal + 1, Open de la barre suivante). La note de séance et les marques sont lues à cette minute, dans les deux modes (ADR 0027).

### 4.3 Modèle d'exécution simulé

- **Entrée** (EXE-003) : achat limite après un nouveau franchissement ; limite = trigger + min(0,1 % × trigger, 0,10 × D). Proxy minute : fill à l'Open de la minute suivante si ≤ limite, sinon aucun achat (non-exécution journalisée).
- **Slippage** (D24) : par palier de dollar-volume 20 j : > 100 M$ 5 pb ; 20–100 M$ 10 pb ; < 20 M$ 20 pb ; minimum 1 cent. Paramétrable dans `config/costs.yaml` ou dans la stratégie.
- **Stops** : franchissement → fill au stop moins le slippage ; gap à travers le stop → fill à l'ouverture.
- **Même barre stop + objectif** : scénario défavorable (stop d'abord), signalé.
- **Commission** : IBKR Fixed (D76, ADR 0025), par ordre exécuté, y compris chaque sortie partielle : max(1,00 ; 0,005 × actions), plafonnée à 1 % de la valeur de l'ordre ; les ventes ajoutent les frais SEC et FINRA TAF. Elle remplace 1,5 USD par ordre (D21). Frais d'emprunt pour le short : taux annualisé paramétrable.
- **Rejet coût/risque** (EXE-004) : plan rejeté si coûts estimés > 20 % du risque initial.

## 5. Garde-fous (`guards/`)

- `config/hard_rules.yaml` : règles globales du compte (D25), chargées par toute exécution. Chaque règle est un objet avec `id`, `enabled`, paramètres, et une fonction `check(intent, account_state, market_state) -> RuleResult`.
- La stratégie peut ajouter des règles plus strictes dans sa section `account_rules` ; le validateur refuse toute valeur plus permissive que la hard rule globale.
- État de risque (paliers START/DD1–DD4, dette de pertes, séries, permission MM-009) : machine à états déterministe dans `guards/drawdown.py`, mise à jour à chaque clôture complète de trade (MM-004, MM-008).

## 6. Recherche et registre des runs

- Un **run** = (stratégie figée, période, profil de coûts, graine) → dossier `runs/<run_id>/` (`noam backtest`, ADR 0028) :
  `manifest.json` (hash stratégie, commit git, version des données, paramètres), les Parquet du profil de référence (`trades`, `fills`, `decisions`, `equity`, `ladder`, `shadows`) et le profil défensif dans `defensive/` (D77), `metrics.json`, `equity.json`, `trades.json`, `metrics_defensive.json`, `report.html`. Les sorties de l'entonnoir et des chemins restent dans les dossiers des passes A et B, réutilisés d'un run à l'autre (même commit propre, même version des données).
- Deux runs identiques donnent les mêmes fichiers à l'octet près ; l'identifiant du run et les horodatages ne vivent que dans le manifeste.
- Une `meta.version` correspond à un seul contenu : un run est refusé si la même version a déjà servi avec un autre hash (STRATEGY_TEMPLATE §5.7).
- La table `runs` (SQLite) indexe les runs pour l'API et la comparaison.
- **Métriques** (`research/metrics.py`, fonctions pures, sur le profil de référence) : espérance en R (monétaire), taux de réussite, gain et perte moyens en R, profit factor, CAGR, drawdown max (valeur par part, flux externes corrigés), plus longue période sous l'eau, Sharpe, Sortino, exposition, trades par mois, durée moyenne, coût par trade (glissement d'entrée compris), non-exécutions ; comparaison SPY ; découpage par année et par régime de marché ; statistiques de l'entonnoir.
- **Périodes** (D62, remplace D23) : déclarées dans la stratégie (`research.periods`), modifiables dans l'interface, sans chevauchement. Défauts : échauffement 252 séances, entraînement 2018–2022 (runs libres), test 2023–2024 (chaque run incrémente le compteur d'essais de la famille), validation 2025–2026 (verrouillée : refusée sans `--unlock-validation`, chaque déverrouillage journalisé). Contrôle : `noam.research.periods.check_run_period`.
- **Compteur d'essais** : chaque run incrémente le compteur de la *famille* de stratégie (hash de la stratégie sans les valeurs de paramètres). Affiché à côté des métriques.
- **Verdict** (D64, D67, ADR 0029) : `noam verdict <run_id>` ajoute à un run de l'entraînement le stress des coûts (passe C rejouée à ×2 et ×3), l'intervalle à 95 %, l'entrée au hasard (200 tirages, chemins en cache dans `runs/random_entry/`) et les dix critères ; sorties `verdict.json`, `verdict.html` et `verdict/`. Les seuils sont dans le code, dans aucun YAML.
- **P2** : walk-forward, sensibilité des paramètres (± X %), Monte Carlo (ordre des trades, bruit d'exécution, perturbation des paramètres).

## 7. API et jobs

- FastAPI, schémas Pydantic partagés avec le moteur, OpenAPI exporté dans `app/openapi.json` pour générer le client Dart.
- Ressources principales :
  `GET /market/regime?from&to` · `GET /universe/{date}` (tickers et données daily du jour) · `GET /instruments/{id}/bars?tf=1d|5m|1m` · `GET /fundamentals/compare?ids=` (P2) · `GET|POST|PUT /strategies` + `POST /strategies/validate` · `POST /runs` (crée un job) · `GET /runs`, `GET /runs/{id}`, `/runs/{id}/trades`, `/equity`, `/funnel` · `GET /runs/compare?ids=` · `WS /ws/jobs/{id}` (progression).
- **Jobs** : table `jobs` en SQLite + un process worker (`noam worker`, lancé par `noam serve`) qui exécute les backtests avec un pool de processus pour les passes A et B. Pas de broker de messages en P1.
- **Une commande lourde à la fois** (ADR 0036) : le worker exécute ses jobs un par un, chacun sous le verrou `DATA_ROOT/tmp/heavy.lock` que prennent aussi les commandes lourdes de la CLI ; un job qui attend le dit dans son journal et reste annulable.
- **Servi en P1-14** (ADR 0019) :
  - `GET /runs`, `POST /runs`, `GET /runs/{id}` et ses `/trades`, `/equity`, `/funnel` ;
  - `GET|DELETE /jobs/{id}`, `WS /ws/jobs/{id}` ;
  - `GET /strategies`, `POST /strategies` (nouvelle stratégie, D72), `GET /strategies/schema`, `GET|PUT /strategies/{id}`, `POST /strategies/{id}/validate`, `GET /strategies/{id}/file` ;
  - `GET /health`.
- **Vues en lecture seule** sur les sorties du moteur (ADR 0020) : `GET /market/sessions` et `/market/sessions/{date}`, `GET /strategies/{id}/sensitivity`, `GET /instruments?q=`, `GET /instruments/{id}` et `/bars?tf=&prices=&from=`, `GET /data/status`, `POST /data/verify`, `GET /runs/compare?ids=`.
- **Verdict** (ADR 0029 et 0102) : `GET /runs/{id}/verdict`, écran `/verdict` de l'application.
- Les règles (hard rules, verrou D62, compteur d'essais) passent par le registre partagé `noam/research/registry.py`, pour la CLI comme pour l'API.
- Le worker joue le même calcul que `noam backtest` (passes A, B et C) : le run finit `succeeded` avec son résumé. Un run qui s'arrête sans passe C reste `partial` : aucune métrique de gain, jamais un essai.
- Sécurité P1 : écoute sur `127.0.0.1` uniquement. Sur le VPS, Caddy la sert sous `/api` (préfixe retiré, WebSocket compris) avec l'app web, sur le port 8080 joignable par Tailscale seulement ; réglages hors dépôt dans `/etc/noam/noam.env` (`root:noam`, 640). P3 : authentification (jeton).

## 8. Application Flutter

- Web en P1 (usage bureau), mobile en P3. Architecture par fonctionnalité : `lib/features/<feature>/{data,domain,presentation}` ; socle commun dans `lib/core/` (API, thème, routage, mise en page, graphiques).
- Les écrans ne connaissent que l'interface `NoamApi` (`lib/core/api/`). Elle est servie par `HttpNoamApi`, qui passe par le client généré depuis `app/openapi.json` (`tool/generate_api_client.dart`, ADR 0019). `FixtureNoamApi` (JSON de `app/assets/fixtures/`) reste disponible pour les tests et avec `--dart-define=NOAM_API=fixtures`. L'adresse de l'API vient de `--dart-define=API_BASE_URL=...` (`http://127.0.0.1:8000` par défaut, `/api` sur le VPS ; WebSocket dérivés, DEP-01 point 10).
- Graphiques : Syncfusion, derrière des widgets maison (`EquityChart`, `TradeChart`) ; choix et limites dans l'ADR 0018.
- Écrans P1 : **Marché** (VIX, SPY/QQQ/IWM et leurs MM, SA historique) · **Univers du jour** (tickers listés à une date, filtres, données daily) · **Stratégies** (liste, fiche, éditeur YAML avec validation, formulaire des paramètres) · **Backtest** (lancement, progression) · **Résultats** (métriques, courbe d'equity, drawdown, tableau des trades, graphique d'un trade avec entrée, stops et sorties, statistiques de l'entonnoir) · **Comparaison** de runs.
- P2 : **Fondamentaux** (tableau comparatif). P3 : **Live** (positions, P&L, alertes, kill switch, promotion d'une stratégie validée vers paper puis réel).

## 9. Live (P3, aperçu)

- Service `noam-live` sur un **second VPS Linux dédié** (`noam-live`, distinct du VPS de recherche, même réseau Tailscale), avec IB Gateway piloté par IBC : un backtest ne retarde jamais un ordre, et aucune clé capable de passer des ordres n'est sur la machine de recherche. Il importe `core`, `strategy`, `guards` et les blocs : aucune logique dupliquée.
- Boucle : rapprochement au démarrage (état `RECONCILIATION`), calcul de la liste ACTIONNABLE la veille (passe A sur le daily à jour), abonnements aux candidats et aux positions, évaluation minute par minute, ordres réels, protections.
- Le VPS n'a besoin que du daily récent (quelques Go) et du flux IBKR, pas de l'historique minute.
- Cycle de vie d'une stratégie : `draft → backtested → validated → paper → live`. La promotion (« bouton ») vérifie une checklist (run sur période verrouillée fait, métriques minimales, hard rules actives, compte paper connecté) et ne change que les adaptateurs.
- Kill switch : `PAUSE_ENTRIES` (garde les protections) et `FLATTEN` (clôture), exposés à l'app mobile.

## 10. Budget de performance (cible P1)

- Passe A sur 10 ans : < 2 min.
- Passe B : ~50–300 candidats par séance × ~2 500 séances, en parallèle : < 15 min la première fois, puis cache.
- Passe C : < 30 s. Un rerun de règles de risque doit sembler instantané dans l'interface.

Mesuré sur le VPS (20/12/2026, `docs/perf/vps_2026-12.md`), entraînement 2018–2022 sauf mention : features d'une stratégie 1 min 30 à 3 min à froid ; passe A v0.7.1 sur 2018–2024 1 min 51 s (pic 8,5 Go) ; passe B avec fantômes 1 min 56 s ; passe C 2 s ; verdict complet 1 min 45 à 3 min 48 s ; lecture de la minute de 200 titres d'une séance ~0,05 s. Sous Windows (disque USB) : passe B 17 à 31 min, entrée au hasard du verdict ~34 min.

## 11. Décisions d'architecture (ADR à créer en P1-00)

| ADR | Sujet |
|---|---|
| 0001 | Monorepo, `uv`, Python 3.12, Flutter |
| 0002 | Parquet + DuckDB + Polars ; SQLite pour les métadonnées |
| 0003 | Moteur en trois passes et mode de référence événementiel |
| 0004 | Stratégies en YAML + langage d'expressions TC2000-like + blocs Python |
| 0005 | Hard rules globales, durcissables mais jamais assouplissables |
| 0006 | Prix bruts pour l'exécution, ajustés pour les indicateurs |
