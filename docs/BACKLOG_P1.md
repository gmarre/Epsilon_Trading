# Backlog P1 — backtest local

Version 0.1 du 12/12/2026. Une tâche ≈ une à trois sessions Claude Code. Faire dans l'ordre : chaque tâche s'appuie sur les précédentes. Une tâche n'est finie que si ses critères d'acceptation sont vérifiés et `pytest`, `ruff`, `pyright` passent.

Légende des dépendances métier : 🟢 aucune ; 🟡 utilise des règles de `NOAM_RULES.md` ; 🔴 attend une réponse du propriétaire.

## Socle

### P1-00 Amorçage du monorepo 🟢
- `uv` workspace (`backend/`), Python 3.12, ruff, pyright, pytest, pre-commit, GitHub Actions (lint + tests sans données).
- `.gitignore` (`.env`, `DATA_ROOT`, caches, `runs/`, `*.parquet`), `.env.example`, `settings.py` (pydantic-settings : `DATA_ROOT`, `DB_URL`, `LOG_LEVEL`).
- CLI Typer `noam` avec sous-commandes vides : `data`, `features`, `strategy`, `funnel`, `backtest`, `runs`, `serve`, `worker`.
- ADR 0001 à 0006 (voir ARCHITECTURE §11).
- **Acceptation** : `uv run noam --help` fonctionne sous Windows ; CI verte ; aucun secret versionné.

### P1-01 Intégration du kit S1 🟢
- Déplacer les scripts du kit S1 dans `noam.data.ingest` (téléchargement S3, référentiel, sources gratuites, intégrité) et les exposer en `noam data download|verify`.
- Conserver la reprise sur erreur et le rapport d'intégrité.
- **Acceptation** : `noam data verify --full` reproduit le rapport du kit sur le disque de données.

### P1-02 Base Parquet 🟢
- `minute` par date depuis `minute_aggs` : séance normale seulement, [ouverture, clôture] incluse (barre de 16:00 marquée `is_close_bar`, exclue des signaux et des stops), tri par ticker, row groups ~50 000 (`noam data build-minute`).
- `daily_raw` par année (`noam data build-daily`) : O, H, L, C, V de `day_aggs` jusqu'au 2026-12-04, reconstruction depuis la minute à partir du 2026-12-07 (D44) ; colonnes `volume_rth`, `n_bars`, `source` (D45).
- Idempotent et reprenable (une partition déjà valide n'est pas refaite). Schémas dans `data/base/schemas.py`. Décisions : ADR 0007.
- Contrôle du changement Massive du 07/12/2026 : fait (`noam data compare-daily`, étape B).
- **Acceptation** : rapport par année (séances, titres par séance, lignes ; `noam data base-report`) ; lecture des barres minute de 200 tickers d'une séance en < 2 s à froid sur le disque dur USB actuel et < 0,2 s en cache (`tests/data/test_base_read.py`, ADR 0007 ; marqueur `perf`, hors suite par défaut et hors CI, lancé à la demande avec `uv run pytest -m perf`, D73).

### P1-03 Référentiel et univers point-in-time 🟢
- Téléchargement unique de l'API Massive avant la résiliation (`noam data download --source reference-api`) : détails, changements de symbole, splits et dividendes à jour.
- `instruments` (`instrument_id` stable : FIGI de classe, sinon FIGI composite, sinon CIK ; ADR 0008), `listings` (intervalles de cotation par symbole, radiations), `successors` (titre successeur sous le même symbole relié si la cotation est ininterrompue et le prix continu ou expliqué par un split, sauf indice de faillite ; D49), `splits` (rattachés à l'instrument et contrôlés contre les prix bruts, date tolérée à ±2 séances, ±15 avec un critère strict), `split_jumps` (sauts au ratio d'un split sans split validé : hausses exclues de l'univers 252 séances, baisses signalées ; ADR 0009), `sic` (SIC actuel de SEC submissions, non daté).
- `daily_adj` (ajustement des splits, facteur F(s), convention « prix à l'échelle du jour t », ADR 0009), fonction `universe(date)` (MAR-001 / D13 : NYSE + Nasdaq, actions ordinaires CS/OS + ADR ADRC/NYRS/GDR, hors ETF, warrants, droits, unités, préférentielles, SPAC et symboles de test ; NYSE American exclu par défaut, paramètre `--exchanges`).
- Exclusion des symboles de test des bourses : `ATEST.G`, `ZXZZT`, motifs NYSE/Nasdaq/IEX/Cboe connus ; IBO 2017–2018 vérifié (absent des instantanés, 404 à l'API) : non attribué.
- Commande : `noam data build-reference` (rapport par année, exclusions SPAC, contrôles manuels).
- **Acceptation** : un titre radié en 2019 apparaît dans l'univers de 2018 et plus en 2020 ; un split 2:1 rend la série ajustée continue ; tests sur fixtures ; titres de l'univers par année (min / médiane / max par séance) ; 10 contrôles manuels (5 grandes capitalisations, 2 ADR, 1 radié, 1 symbole changé, 1 ETF exclu) ; continuité ajustée d'AAPL 4:1, TSLA 3:1, NVDA 10:1 et d'un regroupement (`tests/data/test_reference_real.py`).

### P1-04 Marché et calendrier 🟢
- SPY, QQQ, IWM, ETF sectoriels SPDR (depuis `daily_adj`) ; VIX (CBOE, fichier déjà dans `raw/cboe/`) ; calendrier NYSE (`noam.core.calendar`, `exchange_calendars`, séances écourtées).
- Commande : `noam data build-market` (`base/market/vix.parquet`, `proxies.parquet`, contrôle des trous contre le calendrier).
- **Acceptation** : série VIX et proxys sans trou sur 10 ans ; `is_session`, `previous_session`, `minutes_since_open` testés (dont une séance écourtée).

### P1-05 Événements 🟢
- `earnings.parquet` depuis EDGAR submissions (8-K item 2.02), avec heure si connue (D31) : `noam data build-earnings`, moment de l'annonce et séance de réaction (ADR 0010). Dates approchées : 10-Q/10-K sans 8-K 2.02 (D56). 6-K de résultats des émetteurs étrangers, documents téléchargés par `download --source sec-6k` puis `sec-6k-exhibits` (D58, ADR 0012).
- `config/macro_calendar.csv` 2016–2026 : FOMC (Fed), CPI (BLS, relevé par ALFRED), PCE (BEA), Jackson Hole, avec la source de chaque ligne ; événements programmés seulement (D54) ; `noam data build-macro` le valide et le copie dans `events/` (ADR 0011).
- **Acceptation** : contrôle par échantillon (10 sociétés, 10 événements macro) contre les sources officielles.

## Calcul et stratégies

### P1-06 Features et langage d'expressions 🟡
- Bibliothèque d'indicateurs (STRATEGY_TEMPLATE §4) avec les conventions D26, D27, DEC 01 ; cache par hash.
- Parseur d'expressions (grammaire TC2000-like) → expressions Polars ; erreurs lisibles ; séparation des espaces daily et intraday.
- **Acceptation** : chaque indicateur testé sur un petit jeu calculé à la main ; `EXT50` conforme à DEC 01 ; `ATR14` en SMA ; harnais de parité TC2000 (comparer un export TC2000 fourni par le propriétaire à une date).
- **Fait (code, 2026-12-13)** :
  - langage, bibliothèque et magasin de features (ADR 0013) ;
  - cas V23 à V30 en tests ;
  - registre des candidats `strategy/blocks/retention.py` (V29, V33, V34, semaines écourtées), réutilisé par P1-08 ;
  - commandes `noam features check | build | stats | explain | parity`.
- Pas d'export TC2000 pour l'instant : le harnais `parity` est testé sur une fixture. La validation repose sur `explain` (10 cas) et sur les comptes par séance de `stats`.
- **Calcul réel (2026-12-13, 2018–2026)** : magasin de features en 6 min 24 s.
  - Comptes par séance en médiane : univers 4 600 à 5 300 ; au moins un scan 65 à 210 ; ACTIONNABLE 2 à 8,5, plafond de 300 jamais atteint, 172 séances sur 2 249 sans actionnable.
  - Critères les plus éliminatoires : TEC-002, MOM-004, CON-001, MAR-002.
  - D60 : les ~300 désignent la watchlist (au moins un scan après rétention), qui reste sous ce seuil en médiane ; l'alerte de `stats` porte sur elle. Juge final de l'entonnoir : 8 à 10 trades par mois en moyenne, mesurés après P1-11. Règles gardées telles quelles en attendant (décision du 2026-12-13).
  - Variantes mesurées (comptes de candidats seulement, script hors dépôt, aucune règle changée). Médiane ACTIONNABLE par séance sur 2018–2026 et part des séances sans actionnable :

    | Variante | Médiane | Séances à 0 | Médiane par année (min–max) |
    |---|---|---|---|
    | V0 règles actuelles | 4 | 7,6 % | 2 à 8,5 |
    | CON-001 sans impulsion (seuil 0 %) | — | — | 2 à 10 |
    | Sans TEC-007 | — | — | 5 à 22 |
    | Sans CON-001 ni TEC-007 | — | — | 9 à 53 |
    | V1 : amplitude de base ≤ min(4 × ADR20, 35 %), 5 à 25 séances | 7 | 3,1 % | 2 à 14 |
    | V2 : V1 + TEC-007 en bonus de classement | 15 | 0,5 % | 6 à 38 |
    | V3 : V2 + DVOL20 ≥ 10 M$ | 20 | 0,1 % | 10 à 44 |

    Le bonus TEC-007 de V2 ne change aucun compte : le plafond de 300 n'est jamais atteint.
  - Défaut de données relevé : des High aberrants dans `base/daily_adj` (par exemple NVDA le 2024-06-10, High 195,95 $ pour une clôture de 121,79 $) ; 1 712 lignes de l'univers à plus de 50 % au-dessus du corps, de la clôture de la veille et des High voisins.
  - **Recomptage sur données nettoyées (D63, 2026-12-13)** : `daily_raw` v2, `daily_adj` et magasin de features reconstruits (`data_quality_version` `q1-803a510a8e7c`).
    - Les médianes par séance sont inchangées à toutes les étapes, ainsi que le tableau des variantes ci-dessus (V0 4 / 7,6 %, V1 7 / 3,1 %, V2 15 / 0,5 %, V3 20 / 0,1 %).
    - Écarts au niveau des lignes (séance, titre) : CON-001 élimine 78 066 lignes au lieu de 78 179 ; MAR-002 13 186 au lieu de 13 180. Lignes ACTIONNABLE en plus de V0 : V1 8 651 (8 660 avant), V2 30 944 (30 973), V3 42 534 (42 571).
    - Les High aberrants du daily ne faussaient donc l'entonnoir qu'à la marge. Détail des défauts : `docs/data_issues.md`.

### P1-07 Schéma des stratégies 🟢
- Modèles Pydantic des dix sections, chargeur YAML, validateur (STRATEGY_TEMPLATE §5), export JSON Schema, registre de blocs.
- `config/hard_rules.yaml` chargé et validé ; refus de tout assouplissement dans `account_rules`.
- Périodes D62 intégrées au schéma : `train`, `test`, `validation` sans chevauchement ; contrôle d'un run (`noam.research.periods.check_run_period`) prêt pour P1-13.
- **Acceptation** : `noam strategy validate strategies/_template` passe ; des fixtures invalides échouent avec un message précis.
- **Fait (2026-12-13)** :
  - `strategy/schema.py` (dix sections, JSON Schema via `noam strategy schema`), `strategy/validate.py` (chargeur et contrôles du §5), `strategy/hard_rules.py` (chargement de `config/hard_rules.yaml`, table du sens de durcissement de chaque paramètre), `strategy/registry.py` (types de blocs par famille, implémentations enregistrées par P1-08 à P1-11), `research/periods.py` (D62) ;
  - `noam strategy validate` passe sur `_template` et sur la fiche short QQQ ; 41 tests, dont une vingtaine de fixtures invalides avec l'emplacement et le message attendus.
- Reste ailleurs : VIX dans le magasin de features (P1-08). Le contrôle « `meta.version` a changé » est fait avec P1-13.

### P1-08 Passe A — entonnoir 🟡
- Exécution des sections `universe`, `regime` (D−1) et `funnel` sur une période ; cadences daily et weekly ; `valid_sessions` ; niveaux figés (`pivot`, ADR, ATR…).
- Sortie `funnel_log` et statistiques par étage (médiane, p95, max par jour).
- Brancher `VIX` dans les séries de référence du store (le compilateur l'accepte déjà, P1-07 : `VIX.C > 20` du modèle).
- **Critères ratés (D65)** : pour chaque titre de la watchlist et chaque séance, la liste des critères non remplis (FAUX ou INCONNU) avec leurs valeurs et seuils. Elle sert à repérer les titres écartés par un seul critère, les candidats aux trades fantômes de P1-09. Mesure sur l'entraînement 2018–2022 : médiane de 4 titres par séance qui passent tout, 29 écartés par un seul critère (p95 59).
- **Variantes de base V0 à V3** (D66) : ce sont des réglages du YAML (paramètres de `base_len` et `base_updown`, amplitude maximale fonction de l'ADR pour V1, TEC-007 en bonus de classement pour V2, seuil de DVOL20 pour V3), pas du code. On retiendra la plus fidèle aux règles de Noam, dans l'ordre V0, V1, V2, V3, qui atteint en moyenne 8 à 10 trades par mois sur l'entraînement, comptés sans regarder les gains, dès que les passes A à C tournent. **Tranché par D70** : la V2 est la variante de référence (`strategies/noam_breakout_long`), le profil V0 est rapporté pour information (`strategies/_drafts/noam_breakout_long_v0`), V1 et V3 restent disponibles.
- `noam funnel` applique le verrou de la période de validation (D62) : refus sans `--unlock-validation`, déverrouillage journalisé.
- **Acceptation** : `noam funnel --strategy <id> --from 2018-01-01 --to 2024-12-31` en < 2 min ; test de causalité (tronquer après T ne change rien avant T).
- **Fait (2026-12-13)** :
  - `engine/funnel.py` (passe A), `engine/pass_a.py` et `noam funnel` ; blocs génériques `strategy/blocks/candidates.py` (registre d'un étage union, équivalent à SCN-006) et `strategy/blocks/regime.py` ; critères nommés et clé `BONUS` dans le schéma ; VIX dans le magasin de features ; décisions dans l'ADR 0015.
  - `strategies/noam_breakout_long/strategy.yaml` : sections `universe`, `regime` et `funnel` (variante V0) ; les autres sections sont provisoires jusqu'à P1-09 à P1-11 et P1-17.
  - Données réelles, 2018–2024 : magasin de la stratégie calculé une fois en 8 min, puis **passe A en 30 s**. Le YAML redonne la cascade de P1-06 ligne à ligne : mêmes candidats, même liste ACTIONNABLE, mêmes rangs (test `tests/data/test_funnel_real.py`).
  - Médianes par séance : univers 5 017, watchlist 107, ACTIONNABLE 4 (p95 10, max 20) ; 161 séances sur 1 761 sans ACTIONNABLE. La SA à D−1 ne bloque aucune séance (VIX toujours présent) ; conditions défavorables daily : 0 sur 658 séances, 1 sur 707, 2 sur 396.
  - Critères ratés (D65) : enregistrés par titre et par séance sous forme de deux listes (FAUX, INCONNU), sans valeurs ni seuils. Ceux-ci se relisent avec `noam features explain`, qui lit pour l'instant le catalogue P1-06, identique à V0. Sur l'entraînement, par séance en médiane : 3 titres passent tout, 14 sont écartés par un seul critère (p95 38) ; 25 (p95 66) si l'on ne compte pas TEC-007, INCONNU dès que CON-001 ne trouve pas de base. Ces derniers n'ont pas de pivot.
  - V1 s'écrit dans le YAML depuis l'ajout de `least` / `greatest` et d'une amplitude de base en expression (`base_len(5, 25, least(4 * ADR20, 35))`) ; les quatre variantes V0 à V3 sont donc des réglages.
  - Décisions du 2026-12-13 sur P1-08 :
    - identifiants seuls dans le journal des critères ratés ;
    - `noam funnel` sur le test ne compte pas comme essai ;
    - lecture défensive d'un régime inconnu non bloquant (ADR 0015) ;
    - `explain --strategy` reporté en P1-18.
- **Suite (2026-12-14)** : section `funnel.context` (valeurs affichées, jamais des règles) écrite dans `funnel_log` (`ctx_<nom>`). Le YAML de Noam y déclare `base_sessions` (`base_len`) et `base_depth_adr` (amplitude de la base / ADR20), avec les paramètres de sa base. La vue Marché les lit (ADR 0020 : ils restaient nuls).

## Moteur

### P1-09 Intraday et entrées (passe B, partie 1) 🟡
- Barres 5 min dérivées, VWAP (proxy (H+L+C)/3 pondéré), RVOL_DAY, LOD, OR, `minutes_since_open`, gap.
- Déclencheurs `opening_range_breakout`, `level_breakout` (et versions `breakdown`), `daily_next_open`, `daily_level_break` ; filtres intraday ; stop initial.
- Modèle d'entrée EXE-003 (limite, proxy de l'Open suivant, non-exécutions).
- Pré-lecture asynchrone des barres minute de la séance suivante pendant le traitement de la séance courante (lecture à froid de 0,5 à 2 s sur le disque dur USB, ADR 0007).
- **Trajectoires fantômes (D65), en option** (`--ghosts`, désactivée par défaut) : mêmes déclencheurs, même stop et même gestion appliqués aux titres écartés par un seul critère (liste de P1-08 : `n_failed = 1`, FAUX et INCONNU comptés, donc titres sans base exclus ; environ 14 par séance sur l'entraînement ; l'effet de CON-001 se mesure par les variantes V0 à V3) et aux signaux refusés par une hard rule ou faute de place (renvoyés par la passe C). Marquées `ghost` avec leur motif, jamais comptées dans le portefeuille ni dans les métriques du run.
- **Acceptation** : cas SPEC V01, V04, V05, V19 en tests golden.
- **Fait (2026-12-14)** :
  - **Code.**
    - `features/intraday.py` : état causal des barres d'une séance.
    - `strategy/blocks/triggers.py` et `strategy/blocks/orders.py` : seuils, nouveau franchissement, stop initial, limite EXE-003.
    - `engine/signals.py`, `engine/pass_b.py` et `noam signals --strategy --from --to [--ghosts]`.
  - **Schéma.** `against_gap` sur les cassures de l'OR ; filtres d'entrée nommés (`id`) ; formule `band` contrôlée par le validateur. Décisions dans l'ADR 0016, sémantique dans STRATEGY_TEMPLATE §2.4.
  - **YAML de Noam.** Section `entry` selon D68 : un déclencheur `opening_range_breakout` (OR 5 min, pivot, `against_gap: level_only`), filtres ENT-004, ENT-002 et ENT-003, fenêtre 09:35–15:30, stop LOD − 1 tick.
  - **Tests.**
    - Golden : V01, V04, V05, V19 et V28.
    - Réarmement, gap négatif, fins de fenêtre 15:30 et 12:30, priorité entre déclencheurs, marquage D63.
    - Causalité (hypothesis) sur l'état et sur les signaux ; rejeu ; bout-en-bout CLI sur un DATA_ROOT synthétique.
  - **Données réelles 2018–2022, avec fantômes** (1 244 séances).
    - Chronométrage :
      - magasin de features reconstruit une fois en 16 min (nouveaux programmes `d1:`) ;
      - passe B en 20 min 12 s : passe A 1 min 00, contexte daily 11 s, lecture des barres minute 17 min 21, calcul des signaux 1 min 04.
      - La lecture du disque USB domine (≈ 0,8 s par séance avec ≈ 25 tickers).
    - ACTIONNABLES :
      - 5 114 candidats, 6 154 signaux, 298 acceptés, 232 exécutés, dont 72 marqués D63, surtout un LOD de la barre de 09:30.
      - Une fois les répétitions d'un même titre dans la journée retirées : **52 titres-jours exécutés, soit 0,87 par mois**.
      - Le RVOL (ENT-002) refuse 830 des 911 premiers signaux. La capitalisation étant inconnue en P1, ENT-002 vaut VRAI ou INCONNU, jamais FAUX.
      - Médiane de 5 signaux par titre-jour : une barre qui touche T et clôture dessous réarme aussitôt (36 % des barres de signal).
    - Fantômes : 23 201 candidats, 1 122 exécutions, 242 titres-jours. Exécutions par critère manqué : TEC-007 374, MOM-004 345, seuils `tradable` 239.
- **Fait (2026-12-14, D69)** :
  - **Capitalisation point-in-time** (ADR 0017).
    - `noam data build-shares` lit `dei:EntityCommonStockSharesOutstanding` (10-Q, 10-K, 20-F) dans l'archive companyfacts d'S1, sans téléchargement.
    - `MKT_CAP` = clôture × actions du dernier dépôt connu, à l'échelle du jour ; nouvelle fonction `known()`.
    - ENT-002 vaut FAUX quand la capitalisation est inconnue, avec le motif `cap_unknown` (`notes` d'un filtre d'entrée), jamais INCONNU.
  - **Variantes V1 à V3** dans `strategies/_drafts/` (D66) ; correction d'un classement sur `BONUS` en passe A (V2 et V3).
  - **Comptages sur l'entraînement 2018–2022, sans gains** : titres-jours avec au moins une exécution, sur 60 mois. « Sans RVOL » retire ENT-002 ; « sans ATR » garde seulement une distance positive.

    | variante | règles D69 | sans RVOL | sans distance ATR 0,60 | cap connue (% des signaux) | signaux ≥ 10 Md$ |
    |---|---|---|---|---|---|
    | V0 | 102 (1,70/mois) | 396 (6,60/mois) | 253 (4,22/mois) | 77,0 % | 797 |
    | V1 | 146 (2,43/mois) | 484 (8,07/mois) | 422 (7,03/mois) | 80,8 % | 1 072 |
    | V2 | 384 (6,40/mois) | 1 392 (23,2/mois) | 1 088 (18,1/mois) | 78,7 % | 3 251 |
    | V3 | 449 (7,48/mois) | 1 717 (28,6/mois) | 1 370 (22,8/mois) | 80,7 % | 3 406 |

    - Refus des premiers signaux de chaque titre-jour : ENT-002 en échec sur 81 % (V0) à 79 % (V3), seul en échec sur 45 % à 42 % ; ENT-003 sur 47 % à 50 % ; ENT-004 marginal. Environ 10 % des premiers signaux sont refusés pour la seule capitalisation inconnue.
    - Durée : magasin de features 9 à 12 min par variante, passe B 24 à 28 min, dominée par la lecture des barres minute.
  - **Suite D70** : V2 devient la fiche de référence ; âge maximal du nombre d'actions selon FON-001 (180 jours après un 10-Q, 550 après un rapport annuel), 40-F ajoutés, amendements ignorés ; catégories d'actions multiples notées dans `data_issues.md` (§ 9). Les filtres d'entrée ENT-002, ENT-003 et ENT-004 ne changent pas.

### P1-10 Gestion des trades (passe B, partie 2) 🟡
- Règles de `management` : tranches, BE, partiels en R, J4, paliers d'extension (D28), sortie sous MM, trailing, sortie temporelle ; règle earnings HR-05 ; slippage D24 ; gaps ; ambiguïté même barre.
- Sortie `trade_paths` (événements en % du restant, sans quantités), horodatage du passage risky → free.
- Option `path_resolution: daily_with_minute_fallback`.
- Qualité des données (D63) : lire le minute nettoyé (`read_clean_minute`, table de corrections) ; marquer chaque trade dont l'entrée, un stop ou un objectif dépend d'une barre corrigée ou d'une barre de 09:30 exemptée (un faux High peut créer une fausse entrée ou un faux objectif atteint).
- Pour chaque trade (réel ou fantôme) : **MAE et MFE en R** (pire et meilleur écart au prix d'entrée pendant la détention, rapportés à R_prix) et **type de sortie** (stop initial, BE, partiel, objectif, sortie sous MM, trailing, temporelle, earnings HR-05, fin de données).
- **Acceptation** : cas V03, V06, V09, V15 ; parallélisation par séance ; cache des chemins.
- **Fait (2026-12-14, ADR 0021)** :
  - automate par trade (`engine/paths.py`) sur la section `management` et HR-05 ;
  - deux chemins par signal exécuté (trois stops et stop unique) ;
  - événements en % du restant dans `trade_paths.parquet`, une ligne par chemin dans `paths.parquet` (type de sortie, MAE/MFE en R, passage à libre, `late_1r` / `late_2r`, revues HR-05, marque D63) ;
  - golden V03, V06, V09, V15 (avec TG-001 et TG-005), causalité et rejeu ;
  - run réel 2018–2022 (stratégie 0.3.0, fantômes compris) : passe B en 15 min 29 s, dont 11 s pour les chemins ; 2 137 trades exécutés parmi les actionnables et 4 236 fantômes, soit 6 373 chemins par disposition.
- **Reporté** :
  - option `path_resolution: daily_with_minute_fallback`, sans gain ici : la partition minute de chaque séance est lue de toute façon pour les candidats ;
  - parallélisation par blocs de séances ;
  - cache des chemins (avec le dossier de run, P1-13) ;
  - participation de 1 % du volume (passe C).

### P1-11 Portefeuille (passe C) 🟡
- Régime intraday (SA, terme Holdings), hard rules HR-01 à HR-05, sizing (taux × SA × palier, plafonds), tranches entières (MM-006), coûts (D21), cash et exposition, R_monétaire et r (MM-008), paliers DD (MM-004), MM-009 (désactivée par défaut), splits sur positions.
- Journal des décisions (motif de chaque refus).
- Choix de la variante (D66) : compter les trades par mois avec un capital initial de 10 000 $ et de 50 000 $. Cela sépare l'effet du capital (SA 0,25 et règle de coût EXE-004, qui refusent les petits budgets) de celui de l'entonnoir.
- Earnings (ADR 0010) : HR-04 avec `unknown_date_blocks: false` (D52), date inconnue = aucune annonce à ±100 jours, dates approchées (`proxy`, 10-Q/10-K) bloquantes sur les 7 jours qui précèdent (HR-05 : même fenêtre), dates 6-K lues par `guard_dates` (avancées de `sixk_shift_sessions` séances, puis règles normales ; marque `source = 6k_exhibit` gardée dans le journal), trades d'un titre sans date connue marqués `earnings_unknown` et rapportés à part, variante `true` comparée ; HR-05 avec `intraday_filing: before_open` (D53). HR-03 lit `events/macro_calendar.csv` (ADR 0011) et bloque `eve_session` (dernière séance avant l'événement, même un jour de bourse fermée) ; calendrier absent = entrées bloquées.
- **Acceptation** : cas V02, V10, V11, V12, V13, V16, V17, V18, V20 ; rejeu identique.
- **Fait (2026-12-15)** :
  - Passe C (`engine/portfolio.py`, `engine/pass_c.py`, `noam portfolio`) ; blocs `strategy/blocks/sizing.py`, `progressive.py`, note de séance dans `regime.py` ; `guards/entry.py` (HR-01 à HR-04) ; décisions dans l'ADR 0024 (D75, lectures validées).
  - La passe B écrit en plus `session_note.parquet` et `marks.parquet` ; YAML de Noam en 0.4.0 (paliers DD actifs, `risk.priority`, `participation_max_pct: 1`).
  - Les neuf cas de la SPEC passent, ainsi que le rejeu et les tests de causalité de la passe C.
  - Données réelles, entraînement 2018–2022 (V2) : passe B en 17 min, passe C en 1 s par capital. 2 137 signaux exécutés en passe B.
  - Comptes D66 (aucun gain) :

    | Capital | Trades | Par mois | Premier motif de refus |
    |---|---|---|---|
    | 10 000 $ | 5 | 0,08 | coûts EXE-004 1 528, budget 235, HR-03 184, HR-04 157, déjà en position 28 |
    | 50 000 $ | 15 | 0,25 | coûts EXE-004 1 608, HR-03 184, HR-04 155, budget 100, déjà en position 75 |

  - **TODO(RULE?) ouvert : palier absorbant.**
    - Les paliers descendent vite : à 10 000 $, DD2 dès juillet 2018 ; à 50 000 $, DD4 dès juin 2018. Un stop au BE compte comme une perte, car r est négatif à cause des coûts (MM-008).
    - Le palier n'en sort plus. Le budget y est trop petit pour le contrôle des coûts EXE-004, aucun trade n'est pris, donc aucune remontée n'est possible (MM-004).
    - Mesure pour information, paliers désactivés (script hors dépôt, YAML inchangé) : 73 trades à 10 000 $ (1,2 par mois), 222 à 50 000 $ (3,7 par mois).
  - Note de séance (D75) : aucune décision avec une note inconnue ni avec un membre de la watchlist sans transaction. La watchlist ACTIONNABLE compte 24 titres en médiane aux minutes de décision, tous cotés dès la cinquième minute.
  - **D76 (2026-12-15, ADR 0025)** : commissions IBKR Fixed, capital de référence 28 000 USD, trades à blanc pour les paliers, résultat nul à ±0,1 R. Le YAML passe en 0.5.0. Comptes sur l'entraînement, sans gain :

    | Profil | 28 000 $ | 10 000 $ | 50 000 $ |
    |---|---|---|---|
    | YAML (paliers actifs, trades à blanc) | 8 (0,13 / mois) | 1 | 46 |
    | Risque constant (paliers désactivés) | 236 (3,9 / mois) | 155 | 236 |
    | REPLI_STOP_FINAL, paliers actifs (information) | 56 | 5 | 166 |
    | REPLI_STOP_FINAL, risque constant (information) | 272 | 272 | 272 |

    - Paliers à 28 000 $ :
      - 93 % des séances en DD4 (atteint dès fin février 2018) ;
      - 12 changements de palier, dont 10 après un trade à blanc ;
      - 4 remontées DD4 → DD3, chacune suivie d'une rechute ;
      - 312 trades à blanc.
    - En DD4, le budget de 28 000 $ (17,50 $ × SA) ne passe jamais le contrôle des coûts d'un montage à trois stops.
    - Condition de D64 (plus de 100 trades sur l'entraînement à 28 000 $) : non remplie avec les paliers (8), remplie en risque constant (236).
  - **D77 (2026-12-15, ADR 0026)** : le verdict D64 porte sur le profil « risque constant » (START 1 % × SA, paliers désactivés), profil de référence de P1-17. Le profil défensif (paliers DD1–DD4, trades à blanc) est calculé à chaque run et rapporté à côté (`defensive/`, comparaison EXE-008). Règles de paliers inchangées avant le verdict. YAML en 0.6.0 (`risk.drawdown_ladder.role: companion`).
  - Correction (ADR 0027) : la note de séance et les marques sont lues à la minute du fill (signal + 1), et non plus à la minute du signal. Comptes sur l'entraînement après correction, sans gain :

    | Capital | Référence (risque constant) | Défensif (comparaison) | Trades à blanc |
    |---|---|---|---|
    | 28 000 $ | 236 (3,93 / mois) | 9 (0,15 / mois) | 312 |
    | 10 000 $ | 155 | 1 | 319 |
    | 50 000 $ | 236 | 46 | 282 |

    - À 28 000 $, profil défensif : 12 changements de palier ; séances par palier START 10, DD1 9, DD2 16, DD3 53, DD4 1 171 (93 %).
    - Passe B 0.6.0 sur 2018–2022 : 32 min 41 s ; 24 327 signaux ACTIONNABLES, 2 137 exécutés, 905 marqués D63 ; 4 236 fantômes exécutés.
- Stress des coûts (×2, ×3) : fait avec P1-17 (ADR 0029).
- Reste : passe C short ; profil V0 (D70) à mesurer.

### P1-12 Mode de référence et équivalence 🟢
- Boucle événementielle minute par minute utilisant les mêmes blocs (préfigure le runtime live).
- **Acceptation** : sur 3 mois et 20 titres, mêmes trades et même equity qu'avec les passes B + C.
- **Fait (2026-12-15, ADR 0027)** :
  - `engine/reference.py` (boucle minute par minute, état intraday recalculé sur les barres connues, fill à l'Open de la barre suivante, mêmes blocs découpés pas à pas), `engine/equivalence.py`, commande `noam reference --strategy --from --to --capital --tickers 20`.
  - Minute de décision = minute du fill dans les deux modes (correction du moteur rapide).
  - Équivalence : trades (à 1e-6 USD), equity quotidienne et décisions comparés pour chaque profil (D77). Comptes seulement, aucun gain :

    | Échantillon | Candidats | Décisions par profil | Trades (référence / défensif) | Verdict | B + C | Référence |
    |---|---|---|---|---|---|---|
    | Synthétique (test unitaire) | — | 82 | 4 / 4 | équivalents | — | — |
    | T1 2021, 20 titres les plus souvent ACTIONNABLES | 438 | 11 | 2 / 2 | équivalents | 2 min 40 s | 5 min 10 s |
    | T1 2022, 20 titres les plus exécutés | 330 | 285 | 18 / 7 | équivalents | 3 min 21 s | 6 min 18 s |

  - Les fixtures de chemins rejouent chaque chemin barre par barre et vérifient qu'il donne les mêmes événements qu'en bloc.
- Reste : test d'équivalence `@pytest.mark.data` sur DATA_ROOT (facultatif).

## Recherche

### P1-13 Registre des runs et métriques 🟢
- Dossier de run (manifest avec `data_quality_version` (D63), parquets, `metrics.json`), table `runs`, compteur d'essais par famille incrémenté par chaque run qui touche la période `test`, verrouillage de la période `validation` (D62, `check_run_period`), journal des déverrouillages. Contrôle « `meta.version` a changé si le contenu a changé » (STRATEGY_TEMPLATE §5.7).
- Rapport : nombre de trades marqués « barre corrigée » ou « barre de 09:30 exemptée » (D63).
- Métriques et découpages d'ARCHITECTURE §6, rapport HTML simple.
- **Acceptation** : `noam backtest --strategy <id>` produit un run complet ; un second lancement identique donne les mêmes fichiers ; run qui touche `validation` refusé sans `--unlock-validation`, déverrouillage journalisé ; run sur `test` compté comme essai.
- **Déjà en place (P1-14, ADR 0019)** : la session moteur s'appuie sur `noam/research/registry.py` au lieu de le recréer.
  - Il contient la table `runs`, le dossier `DATA_ROOT/runs/<id>/` (manifest, copie `_strategy/strategy.yaml`), la famille, le verrou D62 (`check_run_period`, journal de P1-08) et le plafond `max_trials`.
  - Il reste à P1-13 :
    - écrire `metrics.json`, `trades.json` et `equity.json` dans le dossier ;
    - appeler `Registry.finish(..., "succeeded", headline=...)` ;
    - `noam backtest` et `noam runs` sur ce registre.
  - Seul un run `succeeded` avec des résultats chiffrés qui touche le test compte comme essai. Un run `partial` (passes A et B) ne compte jamais.
- **Fait (2026-12-15, ADR 0028)** :
  - `research/backtest.py` (`run_backtest`, moteurs `fast` et `reference`, passe B réutilisée si même commit propre et même version des données), `research/metrics.py` (fonctions pures), `research/cli.py` ; commandes `noam backtest --strategy --from --to --capital --engine --seed --unlock-validation` et `noam runs list`.
  - Dossier de run : Parquet du profil de référence, profil défensif dans `defensive/`, `metrics.json`, `equity.json`, `trades.json`, `metrics_defensive.json`, `report.html` (trades marqués D63 compris).
  - Registre : refus d'un run quand la même `meta.version` a déjà servi avec un autre contenu (STRATEGY_TEMPLATE §5.7). Modification de `research/registry.py` signalée au propriétaire.
  - La passe C écrit `fill_price` (Open brut de la minute du fill) : le coût par trade compte le glissement d'entrée.
  - Le worker de l'API appelle le même calcul : les runs finissent `succeeded`.
  - Tests (données synthétiques) : run complet, rejeu à l'octet près (`metrics.json`, `trades.json`, `equity.json`, `report.html`, `trades.parquet`), essai compté sur le test, validation refusée sans le drapeau puis journalisée, refus d'une version réutilisée.
  - La CLI n'affiche que des comptes ; aucun backtest réel n'a été lu en gains (D66, jusqu'à P1-17).
- Stress des coûts : `noam backtest --costs 2|3` avec le moteur `fast` (fait avec P1-17, ADR 0029).

## API et application

### P1-14 API et worker 🟢
- Endpoints d'ARCHITECTURE §7, jobs en SQLite, progression par WebSocket, export OpenAPI.
- **Acceptation** : lancer un backtest via l'API et suivre sa progression ; tests d'API avec données de fixture.
- **Fait (2026-12-14, ADR 0019)** :
  - `noam/api/` (FastAPI sur 127.0.0.1) :
    - runs : liste, détail, trades, equity, entonnoir, création ;
    - jobs : progression, annulation, `WS /ws/jobs/{id}` ;
    - stratégies : liste, détail, schéma, validation, enregistrement, téléchargement du fichier.
  - `noam serve` (API + worker), `noam worker`, `noam openapi` → `app/openapi.json`.
  - Le worker joue les passes A et B ; sans passe C, le run finit `partial` (aucune métrique de gain, jamais un essai).
  - Enregistrement d'une stratégie par ruamel.yaml : commentaires conservés, lignes non touchées identiques, validation (schéma, hard rules), puis version mineure suivante.
  - App : `HttpNoamApi` derrière `NoamApi`, client généré par `tool/generate_api_client.dart`. L'API factice reste disponible (`--dart-define=NOAM_API=fixtures`, tests).
  - Tests : API sur un DATA_ROOT temporaire et un worker à faux moteur ; fixtures de l'app validées par les modèles de l'API ; client Dart à jour.
  - Vérifié : `flutter build web` sur l'API locale affiche la liste des runs servie par `noam serve`.
- **Fait ensuite (2026-12-14, branche `app`)** :
  - D72 : famille déclarée (`meta.family`), compteur d'essais par famille, `POST /strategies` pour une nouvelle famille avec son README ;
  - vues Marché, Titre (barres 1 j, 5 min, 1 min), Données, Sensibilité et `GET /runs/compare`, en lecture seule (ADR 0020) ; l'app ne lève plus « pas encore servi ».
  - Vérifié sur DATA_ROOT : run partiel 2022-03 (passes A et B) lancé par `HttpNoamApi` ; statut `partial`, progression par phase (construction du magasin de features comprise), non compté comme essai ; vue Marché servie sur cette sortie.
- Fait ensuite (P1-13) : le worker joue les passes A, B et C (`backtest_runner`) ; un run de l'API finit `succeeded` et compte comme essai s'il touche le test. Vérifié par les tests d'API ; pas encore lancé par l'app sur DATA_ROOT.

### P1-15 Squelette Flutter 🟢
- Guide d'installation Windows (`docs/SETUP_FLUTTER.md` : SDK, Chrome, `flutter doctor`), projet `app/`, Riverpod, go_router, thème, mise en page responsive, client généré depuis l'OpenAPI.
- Choix des composants graphiques : prototype Syncfusion (licence Community) contre TradingView Lightweight Charts intégré ; décision consignée en ADR.
- **Acceptation** : `flutter run -d chrome` affiche la liste des runs depuis l'API locale.
- **Fait (2026-12-14)**, branche `p1-15-flutter` :
  - Flutter **3.50.3** figé (`environment.flutter` de `app/pubspec.yaml`, lu aussi par le job « Flutter » de la CI : format, analyze, test) ; installation décrite dans `docs/SETUP_FLUTTER.md`.
  - `app/` : Material via `material_ui` (sorti du framework depuis Flutter 3.47), Riverpod 3, go_router ; thèmes sombre et clair tirés des maquettes (`NoamColors`, `ThemeExtension`), Inter et JetBrains Mono embarquées (OFL) ; menu latéral de 210 px à partir de 900 px, tiroir en dessous (aligné sur `docs/design/DESIGN_SYSTEM.md`).
  - API : interface `NoamApi` et implémentation factice `FixtureNoamApi` sur des JSON générés (`tool/generate_fixtures.dart`, données d'illustration) ; contrat provisoire dans `app/assets/fixtures/README.md`.
  - Écrans : liste des runs, résultats d'un run (indicateurs, equity et drawdown, entonnoir, par année, par régime, trades filtrables) ; écrans de P1-16 annoncés.
  - Graphiques : prototype Syncfusion contre Lightweight Charts (`#/labo/graphiques`), décision dans l'ADR 0018 (Syncfusion).
  - 28 tests (unitaires et de widgets), `flutter analyze` propre ; `flutter run -d chrome` vérifié.
- Reste : l'acceptation « depuis l'API locale » attend P1-14 (client généré depuis `app/openapi.json` à brancher derrière `NoamApi`) ; `dio` et la génération de code arriveront avec ce client.

### P1-16 Écrans P1 🟢
- Marché, Univers du jour, Stratégies (liste, fiche, éditeur YAML + validation), Backtest (lancement, périodes modifiables, progression), Résultats (métriques, equity, drawdown, trades, graphique d'un trade, entonnoir), Comparaison.
- **Acceptation** : parcours complet sans ligne de commande : choisir une stratégie, ajuster une période, lancer, lire les résultats, comparer deux runs.
- **Fait sur données d'illustration (2026-12-14)**, branche `p1-15-flutter`, écran par écran (maquettes de `docs/design/`) :
  - Stratégie (`/strategies/:id`) : formulaire de réglages généré depuis le JSON Schema de `noam strategy schema`, différences avec le fichier, contrôles (ordre des périodes D62, essais restants), aperçu du YAML et téléchargement. Enregistrer attend l'API (P1-14).
  - Lancement (`/runs/new`) : périodes D62 modifiables, validation verrouillée sauf déverrouillage explicite, compteur d'essais, progression simulée des passes A, B et C, annulation.
  - Marché et entonnoir (`/market`) : régime de la séance, cascade avec les titres éliminés et leur critère en échec, sensibilité des critères en comptes de titres, liste ACTIONNABLE et vérifications EXE-007 de chaque titre.
  - Comparaison (`/compare`) : equity superposées, réglages du run qui diffèrent, indicateurs et écarts, trades communs sur les séances partagées, rappel du compteur d'essais.
  - Données (`/data`) : état de DATA_ROOT, intégrité, graphique d'un titre en 1 jour, 5 min et 1 min, prix à l'échelle du jour, ajustés ou bruts, splits, earnings et corrections, présence dans l'entonnoir, export CSV, qualité par année.
- Reste : brancher l'API locale (P1-14) ; les endpoints proposés par l'app (`GET /strategies/schema`, `/market/sessions`, `/strategies/{id}/sensitivity`, `/data/status`, `POST /data/verify`, `prices=` des barres) sont décrits dans `app/assets/fixtures/README.md`. L'acceptation « parcours complet » se vérifiera sur l'API réelle.

## Première stratégie

### P1-17 Stratégie NOAM et premier verdict 🟡🔴
- `strategies/noam_breakout_long/` à partir de la SPEC v1.1 (correspondance dans `docs/NOAM_RULES.md`) ; README avec l'hypothèse.
- Premier verdict (D62) : run sur l'entraînement 2018–2022, puis sur le test 2023–2024 (compté comme essai) ; la validation 2025–2026 reste verrouillée. Rapport par année et par régime.
- **Critères du verdict (D64)**, fixés avant tout résultat, nets de coûts. Le rapport les affiche un par un, avec la valeur mesurée, le seuil et « rempli » ou « non rempli » :
  1. au moins 100 trades sur l'entraînement ;
  2. espérance > 0,15 R ;
  3. borne basse de l'intervalle à 95 % de l'espérance > 0 ;
  4. profit factor ≥ 1,3 ;
  5. espérance > 0 avec les coûts doublés ;
  6. espérance > 0 sans les 5 meilleurs trades ;
  7. drawdown maximal ≤ 27 % ;
  8. durée maximale sous l'eau ≤ 12 mois ;
  9. espérance supérieure à au moins 90 % de 200 tirages d'entrée au hasard (D67) :
     - même liste ACTIONNABLE, jour tiré au sort dans la fenêtre de validité du titre (`valid_sessions`) ;
     - entrée à l'Open de la barre de 09:35 du jour tiré (aucune entrée avant, MAR-003), slippage et coûts normaux ;
     - stop = entrée − k × ATR14 de D−1, où k est la distance médiane entrée–stop, en ATR, des vrais trades du même run ;
     - gestion en R, dimensionnement, hard rules et passe C identiques ; graine fixée et enregistrée ;
     - chemins de toutes les entrées possibles calculés une fois et mis en cache ; seuls les tirages de la passe C sont rejoués ;
     - pour information seulement, hors critère : la variante « entrée au premier déclenchement de la stratégie le jour tiré », qui isole l'apport du choix du jour ;
  10. puis espérance > 0 sur le test 2023–2024.
- Tous les critères doivent être remplis ; un seuil ne change pas après coup.
- **Acceptation** : rapport lisible répondant à « la stratégie de Noam a-t-elle un edge, net de coûts ? », avec le nombre de trades, l'intervalle d'incertitude de l'espérance et le tableau des dix critères ; les 200 tirages sont rejoués à l'identique avec la même graine.
- **Fait, première partie (2026-12-15, ADR 0029)** :
  - stress des coûts en passe C (`cost_multiplier`), entrée au hasard (`research/random_entry.py`, chemins en cache), dix critères (`research/verdict.py`), page HTML (`research/verdict_html.py`) ;
  - commande `noam verdict <run_id>` (entraînement seulement) et route `GET /runs/{id}/verdict`, lue par l'écran Verdict de l'application (ADR 0102) ;
  - lectures des critères fixées et commitées avant le premier calcul.
  - premier verdict calculé sur l'entraînement (run 2, 2018–2022, 28 000 USD, V2, risque constant, commit `1caafe3`, graine `20261215`) : 236 trades, 200 tirages, rejeu identique à l'octet près. Résultats dans `DATA_ROOT/runs/2/` (`verdict.html`, `verdict.json`), à lire avec le propriétaire ; aucun gain n'est recopié ici (dépôt public).
- Lectures de l'ADR 0029 validées (D78) : verdict négatif pour la V2.
- **Version fidèle au plan (D79 à D81, ADR 0030 et 0031)** : `noam_breakout_long` 0.7.0 (2 trades en 5 ans), puis 0.7.1 (impulsion et base jugées séparément), comptées sur l'entraînement sans lire aucun gain. Reste : vérification à l'œil de titres-jours par le propriétaire, réponses aux `TODO(RULE?)` de l'ADR 0031, puis décision avant tout verdict. Aucun run sur le test avant cette décision.

### P1-18 Diagnostic d'un run 🟢
- Écran et rapport (D65), après le premier verdict. Toutes les analyses portent sur l'**entraînement seulement**.
- Classement des pertes par type de sortie ; distributions de MAE et MFE en R (P1-10).
- Conditions simples à l'entrée qui reviennent dans les pertes, avec les garde-fous de D65 :
  - au moins 30 trades concernés ;
  - même signe au moins 4 années sur 5 ;
  - explication de trading écrite ;
  - une seule condition par proposition, sans combinaison ;
  - nombre de conditions testées affiché avec le nombre attendu par hasard (test par permutation).
- Trades fantômes (P1-09) : espérance des signaux écartés par un seul critère ou par une hard rule, comparée à celle des trades retenus ; les hard rules sont mesurées, jamais assouplies depuis cet écran.
- Voisinage des paramètres déclarés dans `research.tunable`.
- `noam features explain --strategy <id>` : valeurs et seuils des critères d'une stratégie YAML quelconque (le journal de P1-08 ne garde que les identifiants des critères ratés).
- Toute proposition devient une variante jouée sur le test et comptée comme un essai (P1-13).
- **Acceptation** : sur un run de fixture, chaque section du rapport est remplie ; une condition qui ne respecte pas un garde-fou n'est pas proposée et le motif est affiché.
- **Fait (2026-12-14, branche `app`)** : écran Diagnostic sur fixtures (run 125), contrat d'API accepté (ADR 0023, D74, `app/assets/fixtures/README.md`). L'acceptation de l'écran est vérifiée par les tests de l'app.
- Reste : les calculs du backend et `noam features explain --strategy`, après P1-17.

## Laboratoire breakout (D83, `docs/PLAN_V2.md`)

### LAB-1 Jeu de données des candidats 🟢
- Famille `breakout_lab` (compteur séparé, 10 essais au plus), `noam lab dataset`, définitions dans l'ADR 0032. Entraînement 2018-2022 seulement.
- **Acceptation** : retirer toute donnée postérieure à D-1 ne change aucune mesure (test) ; rapport du nombre de lignes, de signaux et de trades simulés par année et par niveau de SA ; aucun gain lu à ce stade.
- Les sept lectures `/lab` de l'ADR 0104 servent ce tableau à l'application ; `noam lab sessions` tire les cinq séances à étiqueter.
- Version 2 (`candidates_v2`, 2026-12-16) : opening range à 09:35, dates de résultats, taille et tendance à D-1, premier signal exécuté au marché, pivots sur les corps et droite de résistance (D84, ADR 0033). L'API sert la droite et enregistre les traits du propriétaire ; l'écran de revue les affiche (ADR 0105). L'application lit encore `candidates_v1`.
- Version 3 (`candidates_v3`) : code prêt (D86) : droite v1 sur l'enveloppe des corps (pivot de plus), plafond au-dessus de chaque pivot, mèches hautes, qualité de tendance, escalier, assèchement du volume (ADR 0032, ADR 0033 amendée). Le jeu sera construit sur le VPS, après DEP-07 et les corrections de D85.
- Reste : étiquettes du propriétaire, puis phases 2 et suivantes du plan v2.

## Hors P1 (rappel)

P2 : fondamentaux EDGAR point-in-time et tableau comparatif, walk-forward, sensibilité, Monte Carlo, support du short validé avec la fiche QQQ, Live Market Scan, macro FRED. P3 : VPS, IBKR paper, runtime live, app mobile (suivi, alertes, kill switch), promotion des stratégies. P4 : réel.
