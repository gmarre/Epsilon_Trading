# 0007 — Base minute en séance normale, source du daily et deux volumes

- Statut : Acceptée
- Date : 2026-12-12
- Décisions du propriétaire : D44, D45 (`docs/reference/NOAM_Contexte_et_decisions.md`)

## Contexte

La minute brute Massive couvre 04:00–20:00 ET (environ 47 Go pour 2 500 séances). Le moteur n'a besoin, pour l'entrée et la gestion intraday, que de la séance normale ; la SPEC exige des OHLC daily de séance normale avec la clôture officielle.

Depuis la séance du 2026-12-07, la barre `day_aggs` Massive commence à 21 h ET la veille (session overnight incluse).

La comparaison de P1-02 (étape B, `noam data compare-daily`, 2018-01 et 2026-11, titres liquides DVOL20 > 20 M$) a montré :

- les O, H, L, C de `day_aggs` sont ceux de la séance normale : Open identique à la minute de séance dans 100 % des cas ; quand l'extended dépasse la séance, le High et le Low de `day_aggs` suivent la séance dans 96 à 99 % des cas, la journée entière dans 0 à 2 % ;
- le Close de `day_aggs` est la clôture officielle (enchère) : il égale l'Open de la barre minute de 16:00 dans 79 à 88 % des cas quand elle existe ; le Close de cette barre, lui, contient des transactions after-hours de 16:00:00 à 16:00:59 ;
- la barre de 16:00 manque souvent (44 % présente en 2018, 75 % en 2026, sur les liquides) : la minute ne permet pas de retrouver la clôture officielle (au mieux 53 à 72 % de clôtures identiques, écart p99 de 0,6 à 0,7 %) ;
- le volume de `day_aggs` est consolidé sur toute la journée : supérieur ou égal au volume minute 04:00–20:00 dans 100 % des cas, de 9 à 20 % (médiane) au-dessus du volume de séance.

## Décision

1. **`base/minute`** : séance normale seulement, fenêtre [ouverture, clôture] **incluse** selon le calendrier XNYS (391 barres en séance pleine, 211 un jour écourté). La barre qui commence à la clôture est conservée et marquée `is_close_bar` : son Open approche la clôture officielle, mais elle mélange l'enchère et de l'after-hours. **Elle n'est utilisée ni pour les signaux ni pour les déclenchements de stop intraday** (D45). Le prémarket et l'after-hours restent dans `raw/`.
2. **Stockage minute** : une partition par séance (`date=AAAA-MM-JJ/part.parquet`), triée par (ticker, ts), row groups de 50 000 lignes, zstd, ticker en dictionnaire, statistiques et index de pages ; volumes en float64 (Massive fournit des volumes décimaux) ; métadonnées auto-descriptives (version de schéma, fichier source et sa taille, lignes). Écriture via `.tmp` puis renommage ; une partition valide n'est pas refaite.
3. **Source du daily (D44)** : `base/daily_raw` prend O, H, L, C et V dans `day_aggs` jusqu'au 2026-12-04 (`source = "day_aggs"`). À partir du 2026-12-07, la barre est reconstruite depuis la minute (`source = "minute"`) : Open = première barre de séance, High et Low = barres avant la clôture, Close = Open de la barre de clôture, sinon Close de la dernière barre avant elle, V = somme des barres brutes 04:00–20:00.
4. **Deux volumes (D45)** : `volume` (V) consolidé pour les scans, AVGVn et le volume en dollars ; `volume_rth` (V_RTH, somme des barres de `base/minute`, **barre de 16:00 comprise** : l'enchère de clôture fait partie de la séance, décision du propriétaire du 12/12/2026) pour le dénominateur du RVOL, dont le numérateur est le volume de séance cumulé. Colonnes supplémentaires : `n_bars`, `source`.
5. **Partition daily** : une par année, triée par (séance, ticker) ; reconstruite seulement si l'empreinte de ses entrées (tailles des fichiers day bruts et des partitions minute) change.

## Conséquences

- Base minute de 52,3 Go pour 2 500 séances (3,53 milliards de barres) ; `daily_raw` de 0,66 Go (24,9 M lignes).
- Lecture de 200 tickers d'une séance (`read_minute_bars`, scan Polars filtré sur le ticker) : environ 0,05 s quand la partition est en cache, de 0,5 à 1,3 s à froid sur le support actuel. Les 200 titres les plus liquides sont répartis dans tout l'alphabet : presque tous les row groups sont lus, et le temps à froid est celui du disque. `DATA_ROOT` est sur un **disque dur USB** (WD Elements 500 Go, environ 30 Mo/s en lecture à froid), pas sur un SSD. Le critère P1-02 est donc fixé à **< 2 s à froid** sur ce disque et **< 0,2 s en cache** (mesuré : de 0,05 à 0,085 s) (`tests/data/test_base_read.py`) ; la passe B (P1-09) masque la lecture à froid par une pré-lecture asynchrone de la séance suivante.
- **Si les backtests sont trop lents, l'option retenue est de déplacer `base/` sur un SSD externe** (USB 3 ou mieux) ; `raw/` peut rester sur le disque dur. Le NVMe interne (27,6 Go libres) ne peut pas accueillir les 52 Go de la base minute.
- Les environ 25 séances reconstruites depuis la minute (du 2026-12-07 à la fin de l'abonnement) ont une clôture approchée et un V sous-estimé de 7 à 17 % ; leur `source` le signale.
- Le moteur (passe B) et le runtime live filtrent `is_close_bar` avant toute évaluation de signal ou de stop.
- V_RTH inclut la barre de 16:00, comme la fenêtre de la base (part médiane du volume de séance : 0,4 %) ; paramètre `VOLUME_RTH_INCLUDES_CLOSE_BAR` dans `data/base/daily_raw.py`, enregistré dans les métadonnées de chaque partition.
- `day_aggs` contient des symboles de test (par exemple `ATEST.G`, `ZXZZT`) sans barre minute : le référentiel (P1-03) doit les exclure de l'univers.

## Alternatives écartées

- **Minute avec l'extended et un drapeau** : environ 25 % de lignes en plus, sans usage en P1.
- **Fenêtre [ouverture, clôture[ sans la barre de 16:00** : perd l'information de l'enchère de clôture.
- **Daily entièrement reconstruit depuis la minute** (série homogène) : clôture non officielle dans 30 à 50 % des cas, volume non consolidé, contraire à la SPEC.
- **Volume unique** : le RVOL compare un volume de séance cumulé ; un dénominateur consolidé le biaiserait de 9 à 20 %.
