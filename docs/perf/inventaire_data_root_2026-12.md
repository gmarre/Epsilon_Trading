# Inventaire de DATA_ROOT, décembre 2026 (DEP-01 point 1)

Mesuré le 18/12/2026 sur `N:\Epsilon_Trading\NOAM_DATA`, avec un script en lecture seule qui additionne la taille des fichiers sans les ouvrir. Tailles en Go décimaux (10⁹ octets), avant compression éventuelle par rclone.

## Par dossier

| Dossier | Taille | Fichiers | Part du VPS |
|---|---|---|---|
| `base/` | 54,47 Go | 2 561 | chaud |
| ↳ `base/minute` | 52,27 Go | 2 500 | |
| ↳ `base/daily_raw` | 0,84 Go | 10 | |
| ↳ `base/daily_adj` | 0,81 Go | 10 | |
| ↳ `base/daily_brut` (ancienne table du kit, plus lue) | 0,51 Go | 11 | |
| ↳ `base/reference`, `market`, `quality`, `fundamentals` | 0,05 Go | 30 | |
| `runs/` | 0,42 Go | 315 | chaud, croît avec les essais |
| `dataset/` (`candidates_v1`, `candidates_v2`) | 0,05 Go | 12 | chaud |
| `events/` | < 0,01 Go | 3 | chaud |
| `db/noam.sqlite` | 40 Ko | 1 | chaud, irremplaçable |
| `logs/`, `review/`, `docs/`, `tmp/` | < 0,01 Go | 105 | chaud |
| **Total chaud** (tout sauf `raw/` et `features/`) | **54,95 Go** | 2 997 | |
| `features/` (cache régénérable) | 14,60 Go | 1 363 | à part |
| `raw/` | 50,84 Go | 67 061 | stockage objet seulement |
| ↳ `raw/massive/minute_aggs_v1` | 46,88 Go | 2 502 | |
| ↳ `raw/massive/day_aggs_v1` | 0,50 Go | 2 502 | |
| ↳ `raw/massive/reference` | 0,08 Go | 177 | |
| ↳ `raw/sec` (companyfacts, submissions, 6-K) | 3,38 Go | 61 877 | |
| ↳ `raw/cboe` | < 0,01 Go | 2 | |
| **Total** | **120,39 Go** | 71 421 | |

`raw/sec` compte 61 877 petits fichiers (pages de garde et pièces des 6-K) : l'envoi par rclone sera limité par leur nombre plus que par leur taille.

## Le cache `features/`

14 magasins d'environ 1,1 Go chacun, un par jeu de réglages de la passe A. Chacun est nommé dans le manifest d'un run ou d'un jeu de données. Ceux qui servent encore :

| Magasin | Taille | Utilisé par |
|---|---|---|
| `78a96d8e93373059` | 1,12 Go | `candidates_v1` (lu par l'app jusqu'au jeu corrigé, D85) |
| `e10d038d0f3f9502` | 1,17 Go | `candidates_v2` |
| magasin du run 2 du verdict | ~1,1 Go | rejeu de DEP-07, reconstruit sur le VPS |

Les 11 autres servent aux runs d'entonnoir de V0 à V3 et des versions 0.7. On ne les envoie pas (DEP-05a) ; un magasin se reconstruit à la demande, en quelques minutes.

Choix du propriétaire le 18/12 : **VPS-4** (200 Go), pour la marge du cache, les sessions parallèles et un second projet ; budget dans `docs/DEPLOIEMENT_VPS.md` §3. Le calcul ci-dessous était celui du VPS-3.

Révision du 19/12 : le VPS-4 n'étant pas disponible en Europe, le propriétaire a retenu un **VPS-3** (6 vCores, 12 Go, 100 Go NVMe, Strasbourg) **plus un disque supplémentaire de 50 Go** qui reçoit `features/`, `runs/` et `dataset/` ; budget révisé dans `docs/DEPLOIEMENT_VPS.md` §3.

## Budget disque du VPS-3 (100 Go)

| Poste | Taille |
|---|---|
| Ubuntu, paquets, swap 4 Go | ~10 Go |
| Flutter, cache pub, uv, `.venv`, dépôt | ~6 Go |
| Données chaudes | 55 Go |
| `features/` : 3 magasins | ~3,5 Go |
| **Total** | **~75 Go** |
| Libre | ~25 Go (25 %) |

Le total chaud (55 Go) reste sous le seuil de 70 Go du plan : le VPS-3 suffit si le cache se limite aux magasins utiles. Chaque nouvelle variante ou nouveau jeu de données ajoute environ 1,1 Go de magasin ; la correction D85 en ajoute un (`candidates_v3`). Il faudra donc purger les magasins inutilisés de temps en temps. Les 14 magasins actuels ajouteraient 11 Go, et la marge tomberait à 14 %, sous les 15 à 20 % visés.

`base/daily_brut` (0,51 Go) n'est plus lu ; il n'a pas été supprimé de N:. Il n'a pas besoin d'aller sur le VPS.
