# 0036 — Déploiement sur un VPS Linux et stockage objet

- Statut : Proposée (acceptée avec la décision D89 du propriétaire)
- Date : 2026-12-20
- Plan : `docs/DEPLOIEMENT_VPS.md` (DEP-02 à DEP-11) ; décision du propriétaire D89
- Fichiers : `deploy/` (services systemd, Caddyfile, surcharge de préproduction, modèle de `noam.env`), `scripts/setup_extra_disk.sh`, `scripts/backup_vps.sh`, `scripts/deploy_web.sh`, `scripts/vps/`
- Mesures : `docs/perf/vps_2026-12.md`

## Contexte

`DATA_ROOT` était sur un disque dur USB (~30 Mo/s, D47) : la lecture de la minute prenait l'essentiel du temps des passes (25 min de lecture pour la passe B sur l'entraînement, 30 min pour l'entrée au hasard du verdict). Le dépôt, le `.venv` et les builds Flutter étaient sur le même disque. ADR 0034 a rendu le code et les données portables entre Windows et Linux.

## Décision

1. **Une machine de recherche** : VPS OVH VPS-3 (6 vCores, 12 Go de RAM, 100 Go NVMe), Strasbourg, Ubuntu 24.04, utilisateur `noam`. Le VPS-4 visé n'était pas disponible en Europe (19/12).
2. **Données chaudes sur le NVMe** : `DATA_ROOT=/srv/noam_data` (`noam:noam`, 750) avec `base/`, `events/`, `db/`, `review/`, `logs/`. Les dossiers qui grossissent (`features/`, `runs/`, `dataset/`) sont sur un **disque supplémentaire de 50 Go** monté par UUID sur `/mnt/noam_extra` et en *bind* à leur place ; les points de montage nus du NVMe sont en `000` (une écriture échoue si le disque manque) et les services exigent ces montages (`RequiresMountsFor`).
3. **`raw/` hors du VPS** : archive immuable dans le stockage objet OVH (bucket privé `noam-data`, région SBG, même région que le VPS), rapatriée seulement si une reconstruction l'exige. Le test de `raw/` est ignoré quand le dossier est absent.
4. **Accès par Tailscale seulement** : pare-feu limité à `tailscale0`, port 22 fermé au public. L'API écoute sur `127.0.0.1:8000` (service `noam-api`) ; Caddy sert l'app web et `/api` sur `:8080`, en HTTP simple (le trafic est chiffré par Tailscale).
5. **Réglages hors dépôt** dans `/etc/noam/noam.env` (`root:noam`, 640, modèle `deploy/noam.env.example`). `POLARS_MAX_THREADS` n'y est pas fixé : la variable bride aussi les passes du moteur, qui tournent dans un seul processus ; les pools des commandes de données répartissent déjà les cœurs (ADR 0034).
6. **Sauvegardes** quotidiennes vers le bucket `noam-backup` (`noam-backup.timer`, 03:30 UTC) : copie cohérente de la base vérifiée par `PRAGMA integrity_check`, plus `runs/`, `review/`, `logs/` ; copies de la base gardées 45 jours.
7. **Recette par rejeu** : la migration n'est acceptée que si un run de référence rejoué au même commit, dans un `DATA_ROOT` à part, donne les mêmes trades et les mêmes métriques (`scripts/vps/replay_run.sh`, `scripts/vps/compare_runs.py`). Le run 2 du verdict (D78) l'a été le 20/12. Les essais techniques se font toujours dans un `DATA_ROOT` à part : le registre principal, son compteur d'essais et le verrou de la validation n'en voient rien.
8. **Préproduction jusqu'à la bascule** : tant que le propriétaire peut encore travailler sous Windows, l'API du VPS tourne sur une copie (`~/staging_data`, surcharge `deploy/noam-api-staging.conf`), pour ne rien écrire dans le registre, `runs/` ou `review/` principaux. À la bascule (DEP-11), `db/` et `review/` sont recopiés du bucket et la surcharge est retirée.
9. **Une seule commande lourde à la fois sur la machine** (décision du propriétaire du 20/12, après la mesure de DEP-07 : 8,5 Go de pic pour la passe A sur 12 Go de RAM). Verrou de fichier du système (`flock`, `msvcrt.locking` sous Windows) sur `DATA_ROOT/tmp/heavy.lock`, pris par toutes les commandes lourdes (`noam funnel`, `signals`, `portfolio`, `reference`, `backtest`, `verdict`, `features build|stats`, `lab dataset|explore`, `data verify|build-minute|compare-daily|build-daily|build-quality|build-reference`) et par le worker de l'API autour de chaque job (`noam/core/heavy_lock.py`). Une seconde commande attend en disant laquelle tourne (pid, début) ; un job en attente le dit dans son journal et reste annulable. Le système libère le verrou à la fin du processus, même après un plantage. Les `DATA_ROOT` à part (préproduction, rejeu, mesures) relient `tmp/` à celui de `/srv/noam_data` pour partager ce verrou.
10. **Le live (P3) aura son propre petit VPS**, sans historique minute ni accès aux clés de recherche, pour qu'un backtest ne retarde jamais un ordre.

## Conséquences

- Les passes deviennent limitées par le calcul et non plus par le disque : verdict complet en moins de 4 min au lieu de plus de 30 ; lecture de la minute de la passe B en quelques secondes au lieu de 25 min.
- Disque NVMe à ~66 % après rapatriement : tout nouveau gros poste va sur le disque supplémentaire, et les magasins de features inutilisés sont purgés. La RAM (12 Go) est le point à surveiller : en cas de saturation, réduire d'abord le nombre de processus.
- Le dossier `/tmp` est vidé à chaque redémarrage : les scripts de travail vivent dans le dépôt (`scripts/vps/`), les journaux dans `~/logs` ou le `DATA_ROOT` concerné.
- Windows reste un retour arrière possible tant que N: n'est pas modifié (DEP-11).
