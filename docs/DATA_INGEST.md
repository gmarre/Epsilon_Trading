# Ingestion des données brutes (`noam data`)

Version 0.2 du 12/12/2026 (tâches P1-01 et P1-02). Le code du kit S1 est intégré dans `backend/src/noam/data/ingest/` et exposé par la CLI. Le kit lui-même n'est plus nécessaire.

## Commandes

Depuis `backend/` :

```powershell
uv run noam data check                                   # configuration, disque, accès Massive / CBOE / SEC
uv run noam data download --source flatfiles --simulation   # ce qui manque, sans rien écrire
uv run noam data download --source flatfiles             # day + minute manquants
uv run noam data download --source reference             # référentiel Massive (types, tickers, splits, instantanés)
uv run noam data download --source reference-api         # référentiel API complet, une fois avant la résiliation (P1-03)
uv run noam data download --source free                  # VIX (CBOE) + SEC EDGAR
uv run noam data download --source sec-6k --start 2017-01-01 --simulation   # 6-K à lire (P1-05, D58)
uv run noam data download --source sec-6k --start 2017-01-01                # ~51 000 documents, ~7 h
uv run noam data download --source sec-6k-exhibits                          # pièces 99.1 des 6-K sans titre
uv run noam data verify                                  # intégrité : daily complet, minute par échantillon
uv run noam data verify --full                           # intégrité : décompresse aussi toute la minute (~47 Go)
```

`--source` est obligatoire, pour éviter tout lancement par erreur. Options utiles : `--dataset day|minute|all`, `--start` et `--end` (AAAA-MM-JJ), `--workers`, `--repair`, `--no-snapshots`, `--no-sec`, et pour les 6-K `--rate` (requêtes par seconde, 5 au plus) et `--sixk-window` (jours, 100 par défaut ; 0 = tous les 6-K).

| Kit S1 | Commande NOAM |
|---|---|
| `01_tester_connexions.py` | `noam data check` |
| `02_telecharger_flatfiles.py --jeu day\|minute\|tous [--simulation]` | `noam data download --source flatfiles --dataset day\|minute\|all [--simulation]` |
| `03_telecharger_referentiel.py [--sans-instantanes]` | `noam data download --source reference [--no-snapshots]` |
| `04_telecharger_sources_gratuites.py [--sans-sec]` | `noam data download --source free [--no-sec]` |
| `05_verifier_integrite.py [--complet]` | `noam data verify [--full]` |
| `06_construire_daily_parquet*.py` | `noam data build-daily` (voir « Base Parquet ») |

## Configuration (`.env`, ignoré par git)

| Variable | Rôle |
|---|---|
| `DATA_ROOT` | Racine des données (chemin absolu). |
| `DATA_START_DATE` | Début de l'historique (ex-`DATE_DEBUT`), défaut 2017-01-01. |
| `MASSIVE_API_KEY`, `MASSIVE_S3_ACCESS_KEY`, `MASSIVE_S3_SECRET_KEY` | Clés Massive (secrets). |
| `MASSIVE_S3_ENDPOINT`, `MASSIVE_S3_BUCKET`, `MASSIVE_API_BASE` | Valeurs par défaut du kit. |
| `SEC_USER_AGENT` | Nom et e-mail exigés par la SEC (donnée personnelle, traitée comme un secret). |

Les secrets sont des `SecretStr` : ils n'apparaissent ni dans les journaux, ni dans les rapports, ni dans les messages d'erreur.

## Règles de l'archive brute

- **`raw/` en ajout seul.** Un fichier présent avec la taille publiée par Massive n'est jamais retéléchargé. Un fichier présent avec une **taille différente** est signalé et **laissé tel quel** ; il n'est remplacé qu'avec `--repair`.
- **Écriture atomique** : téléchargement dans `<nom>.part`, puis renommage.
- **Listings S3** : chaque téléchargement réel ajoute `raw/massive/<jeu>/_listings/listing_<AAAAMMJJTHHMMSSZ>.csv` (format du kit : `cle,taille,date`). Le `_listing_s3.csv` du kit n'est **jamais réécrit**. `verify` lit le listing le plus récent, ou à défaut celui du kit.
- **Référentiel et sources gratuites** : fichiers datés du jour (`ticker_types_<date>`, `<date>_VIX_History.csv`…) ; un fichier déjà présent n'est ni retéléchargé ni réécrit.
- **Référentiel API (`--source reference-api`, P1-03)** : téléchargé une fois avant la fin de l'abonnement Massive, dans `raw/massive/reference/api_<date>/` : listes du jour (titres cotés et radiés, instantané, splits, dividendes depuis 2016), détails de chaque titre de type action (CS, ADR, OS, sans type) à sa dernière date de cotation connue (`details/`, SIC, date d'introduction, actions en circulation), et changements de symbole par FIGI (`events/`). Les listes de requêtes sont figées dans `manifest_*.jsonl.gz` ; écriture par lots de 500, reprise du dossier inachevé, `complete.json` à la fin ; 404 enregistré, 401/403 arrêtent. Au plus 4 requêtes en parallèle. Non compris dans `--source all`.
- **6-K des émetteurs étrangers (`--source sec-6k`, P1-05, D58)** : document principal (page de garde et liste des pièces jointes) de chaque 6-K des émetteurs dont un titre passe au moins une fois les filtres techniques de NOAM (C > MM20 > MM50 > MM200, ADR20 > 4) sur la période `--start`/`--end`, déposé à 100 jours ou moins d'une séance où il les passe. Rangé compressé dans `raw/sec/6k/<cik>/<accession>.gz` ; un fichier présent n'est pas retéléchargé (reprise après coupure en relançant la même commande). Une requête à la fois, au plus 5 par seconde, avec le User-Agent déclaré (`SEC_USER_AGENT`). Lit `base/` (filtres, univers) : à lancer après `build-reference`. Non compris dans `--source all`.
- **Pièces 99.1 des 6-K (`--source sec-6k-exhibits`)** : pour les 6-K déjà téléchargés dont la page de garde ne titre pas le communiqué, page d'index EDGAR du dépôt puis pièce EX-99.1 (HTML ou texte), rangées dans `raw/sec/6k_ex99/<cik>/` (`<accession>.index.gz` et `<accession>.gz`) ; reprise sans rien redemander. Mêmes règles SEC. Classe d'abord les 6-K (cache `events/sixk_flags.parquet`, écrit sauf en `--simulation`). Premier passage du 2026-12-13 : 5 175 dépôts, 5 150 pièces, 25 sans pièce 99.1 lisible, 2 h 02 (ADR 0012).
- **`--simulation`** : lit seulement (listing S3 pour les flat files, aucun appel réseau pour le référentiel et les sources gratuites) ; aucun fichier, aucun dossier, aucun journal n'est écrit.
- **Journaux et rapports** : dans `DATA_ROOT/logs/` (`data_download_<horodatage>.log`, `data_verify_<horodatage>.log`, `rapport_integrite_<horodatage>.txt`).

## Contrôles de `verify`

Mêmes contrôles et même rapport que le script 05 du kit, par jeu (day, minute) :

- fichiers listés chez Massive (depuis `DATA_START_DATE`), présents et complets, volume ;
- manquants, taille différente, fichiers `.part` restants ;
- gzip lisible, en-tête attendu (`ticker, volume, open, close, high, low, window_start, transactions`), au moins une ligne de données ; le daily est toujours décompressé en entier, la minute seulement avec `--full` (sinon un fichier par mois et ceux de moins de 50 % de la médiane du mois) ;
- séances NYSE sans fichier chez Massive (information, pas une erreur).

Le calendrier NYSE vient d'`exchange_calendars` (XNYS) au lieu de `pandas_market_calendars`. Contrôlé : 2 495 séances du 2017-01-03 au 2026-12-04 ; le 2018-12-05 (G. H. W. Bush) et le 2025-01-09 (J. Carter) sont des fermetures. Aucune fermeture n'a dû être ajoutée à la main.

Code retour : 0 si `RÉSULTAT : OK`, 1 sinon.

## Fin de l'abonnement Massive

Après la résiliation (prévue vers le 8 janvier), `noam data check` et `noam data download` affichent « accès refusé par Massive : abonnement résilié ou expiré… » sans trace Python. Les données déjà présentes dans `DATA_ROOT` restent utilisables ; `noam data verify` fonctionne hors ligne.

## Changement Massive du 07/12/2026 : daily avec session overnight

À partir de la séance du **2026-12-07**, la barre daily Massive (`day_aggs_v1`) commence à **21 h ET la veille** : elle inclut la session overnight. Ces fichiers ne sont **pas comparables** à l'historique daily RTH (2017-01-03 → 2026-12-04).

- Les fichiers bruts sont conservés tels quels (`raw/` immuable).
- `noam data download` l'écrit en avertissement dans le journal dès qu'il télécharge un daily concerné.
- La note figure aussi dans `DATA_ROOT/raw/README.md`.
- **P1-02** : à partir de cette date, `base/daily_raw` reconstruit la barre depuis les barres minute (`source = "minute"`, D44, ADR 0007).

## Base Parquet (`base/`, tâche P1-02)

Depuis `backend/`, après le téléchargement :

```powershell
uv run noam data build-minute --from 2017-01-03 --to 2026-12-11   # base/minute (~40 min, ~50 Go)
uv run noam data build-quality                                    # base/quality : corrections minute (D63, ~1 h 20)
uv run noam data build-daily                                      # base/daily_raw, une partition par année
uv run noam data base-report                                      # rapport par année (lecture seule)
uv run noam data compare-daily --month 2018-01 --month 2026-11    # contrôle day_aggs / minute (étape B)
uv run noam data build-reference                                  # base/reference et base/daily_adj (P1-03)
uv run noam data build-market                                     # base/market : VIX et ETF de référence (P1-04)
uv run noam data build-links                                      # base/reference/instrument_ciks_v2.parquet (D85)
uv run noam data build-earnings                                   # events/earnings_v2.parquet (P1-05, D85)
uv run noam data build-macro                                      # events/macro_calendar.csv (P1-05)
uv run noam data build-shares                                     # base/fundamentals/shares_outstanding_v2.parquet (D69, D85)
```

- `build-minute` : séance normale seulement, [ouverture, clôture] XNYS incluse (391 barres, 211 un jour écourté) ; la barre de clôture est marquée `is_close_bar`. `--workers 3` par défaut (7,3 Go de RAM) ; une partition valide (même fichier source, même taille, même version de schéma) est sautée ; `--force` refait tout.
- `build-quality` (D63, ADR 0014) : table des corrections minute `base/quality/minute_corrections/year=YYYY/`, avec les bad ticks (`config/data_quality.yaml`) et les barres d'incident (`config/data_incidents.yaml`). `base/minute` n'est pas réécrit : la table est appliquée à la lecture. Une année est refaite si la `data_quality_version` ou une partition minute change. Avec `--workers 3` par défaut, environ 1 h 20 pour 2017–2026. Défauts connus et chiffres : `docs/data_issues.md`.
- `build-daily` : O, H, L, C, V de `day_aggs` jusqu'au 2026-12-04, reconstruction depuis la minute ensuite ; `volume_rth` et `n_bars` depuis `base/minute` (D44, D45). Schéma v2 (D63) : `high_rth` et `low_rth` sur le minute nettoyé ; High et Low de `day_aggs` ramenés à 1 % de cette plage et marqués `high_fixed` et `low_fixed`. À lancer après `build-quality`. Une année n'est refaite que si ses fichiers d'entrée changent. `--workers 2` par défaut (une année par processus ; le fichier d'échange de C: a atteint 17,7 Go avec 3). Code de sortie 1 si une séance du calendrier manque.
- `build-reference` (P1-03) : instruments, cotations, splits contrôlés, SIC, univers MAR-001 par année et `daily_adj` ; refait seulement si les instantanés, le dossier `api_*`, `submissions` ou `daily_raw` changent (`--force` sinon) ; `--exchanges XNYS,XNAS` par défaut. Le rapport donne les titres de l'univers par séance, les exclusions par motif (dont SPAC), les titres successeurs reliés ou bloqués (`base/reference/successors.parquet`), les splits décalés et rejetés, les sauts de type split sans split validé (hausses exclues de l'univers 252 séances, `--split-jump-sessions` ; baisses signalées ; `base/reference/split_jumps.parquet`), les contrôles manuels et le pic mémoire par étape (mesuré sous Windows : 2,6 Go en RAM, 7,7 Go engagés, environ 11 min ; sur le VPS le 24/12 : 9,3 à 9,9 Go en RAM, 5 min ; lit `raw/massive/reference`, 82 Mo, rapatrié du stockage objet) ; code de sortie 1 si un contrôle échoue. Un seul processus (pas de `--workers`). Détails : ADR 0008 et 0009.
- `build-market` (P1-04) : `vix.parquet` depuis le dernier `raw/cboe/<date>_VIX_History.csv` (séances XNYS seulement : depuis 2022 le CBOE publie aussi le VIX les jours fériés américains, ces lignes sont écartées et comptées) et `proxies.parquet` (SPY, QQQ, IWM, ETF sectoriels SPDR XLB, XLC, XLE, XLF, XLI, XLK, XLP, XLRE, XLU, XLV, XLY) depuis `daily_adj`. Chaque série est comparée au calendrier XNYS : un trou entre sa première et sa dernière ligne fait sortir en code 1 ; les séances de la base après la fin du fichier VIX sont signalées « non couvertes » (rafraîchir avec `download --source free`). Quelques secondes.
- `build-links` (D85) : liens titre → CIK des instantanés corrigés par `config/cik_links.yaml` et bornés dans le temps (fenêtre de validité de chaque lien) ; lus par `build-earnings` et `build-shares`, à lancer avant eux. Moins d'une seconde. Voir `data_issues.md` § 13.
- `build-earnings` (P1-05) : 8-K item 2.02 de la dernière archive SEC `submissions`, plus les 10-Q/10-K sans 8-K 2.02 à −75/+5 jours (dates approchées, colonne `proxy`), et les 6-K de résultats déjà téléchargés dans `raw/sec/6k` et `raw/sec/6k_ex99` (source `6k_exhibit`, ADR 0012), rattachés aux instruments par CIK (`instrument_ciks_v2`, dans la fenêtre du lien, D85) ; moment de l'annonce et séance de réaction (ADR 0010). Le classement des 6-K est gardé dans `events/sixk_flags.parquet` : environ 2 min, 8 à 12 min quand les documents sont à relire (premier passage, règles changées). Le rapport donne les annonces par année et la part des titres de l'univers couverts.
- `build-shares` (D69) : nombre d'actions `dei:EntityCommonStockSharesOutstanding` des 10-Q, 10-K, 20-F et 40-F (amendements ignorés, D70) de la dernière archive SEC `companyfacts` (déjà téléchargée par `--source free`, aucune requête), une ligne par instrument et date de dépôt, rattachée par CIK (`instrument_ciks_v2`, dans la fenêtre du lien, D85) ; pour un dépôt qui porte deux dates, la plus récente (page de garde). Contrôle d'échelle à deux sources et table `config/share_counts.yaml` (D85, `data_issues.md` § 13). Passage du 2026-12-21 : 4 min 30, 0,5 Go. Sert à `MKT_CAP` : le magasin de features prend à chaque séance le dernier dépôt de date ≤ séance, ramené à l'échelle des prix ajustés (ADR 0017). Le magasin écarte un dépôt de plus de 180 jours (10-Q) ou 550 jours (rapport annuel), selon FON-001 (D70). Passage du 2026-12-14 avec les 40-F : 7 649 CIK sur 10 409 avec un nombre d'actions, 244 555 dépôts (dont 1 053 40-F), 11 918 instruments, 4 min.
- `build-macro` (P1-05) : valide `config/macro_calendar.csv` (FOMC, CPI, PCE, Jackson Hole ; source sur chaque ligne) et le copie tel quel dans `events/`. Le rapport donne les événements par type, les années incomplètes, les publications un jour de bourse fermée et les notes (reports de shutdown). Code de sortie 1 si le fichier est mal formé. Détails : ADR 0011.
- Les journaux vont dans `DATA_ROOT/logs/` ; `raw/` n'est jamais modifié. Détails et chiffres : ADR 0007.
