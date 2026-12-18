# 0034 — Données et réglages portables entre Windows et Linux

- Statut : Acceptée
- Date : 2026-12-18
- Plan : `docs/DEPLOIEMENT_VPS.md`, DEP-01 (points 2 à 9, 11 et 12)
- Code : `backend/src/noam/core/paths.py`, `backend/src/noam/data/process_pool.py`, `backend/src/noam/settings.py`, `backend/src/noam/api/serve.py`

## Contexte

`DATA_ROOT` et sa base SQLite quittent le disque N: de Windows pour un VPS Linux (`/srv/noam_data`). Le même code doit tourner sur les deux machines et donner les mêmes résultats.

## Décision

1. **Chemins gardés dans les données relatifs à `DATA_ROOT`**, avec `/`. Ils concernent le dossier d'un run (table `runs`), les liens entre passes des manifests (`funnel_run`, `signals_run`) et les entrées d'un magasin de features (`DONE.json`). Le chemin d'une stratégie est gardé relatif au dépôt.
2. **Les anciens chemins absolus restent lisibles.** `data_path` coupe un chemin d'une autre machine (`N:\...\NOAM_DATA\runs\2`) à son premier dossier de `DATA_ROOT` (`runs/2`). Il n'y a donc pas de migration de la base : les deux runs déjà enregistrés se lisent tels quels sous Linux.
3. **Processus et threads.**
   - Les pools de processus des commandes de données utilisaient déjà `spawn` sur tous les systèmes, test compris. Les passes A à C n'ont pas de pool : elles tournent dans un seul processus, et la passe B a un thread de pré-lecture.
   - `NOAM_WORKERS` plafonne le nombre de processus quand `--workers` n'est pas donné.
   - Chaque processus d'un pool reçoit `POLARS_MAX_THREADS` = cœurs / processus, sauf si la variable est déjà fixée.
4. **Fuseau.**
   - Aucune règle de trading ne lit le fuseau de la machine.
   - La date de fin d'un téléchargement et le contrôle de connexion lisaient la date locale ; ils lisent désormais celle de New York.
   - Les noms des journaux restent à l'heure de la machine : sur le VPS (`TZ=UTC`), un journal venu de Windows est daté avec une heure d'écart dans l'écran Données.
5. **API.**
   - `noam serve --host` est ajouté ; le défaut reste `127.0.0.1`.
   - `NOAM_CORS_ORIGINS` ajoute des origines navigateur aux origines locales ; la liste est vide par défaut.
   - L'API ne construit aucune URL absolue : elle fonctionne derrière un proxy qui retire `/api`. La page `/docs` ne marche pas derrière ce préfixe, sans gêner l'app.

## Vérifications

- **Mêmes résultats.** Deux backtests d'un mois (2022-03, v0.7.1 et V2, 28 000 USD, même graine), lancés avant puis après ces changements, sont identiques fichier par fichier : décisions, fills, trades, equity et métriques. Seuls diffèrent les identifiants, les dates, le commit et les chemins.
- **Casse des noms.** Aucun nom de fichier lu par le code ne diffère par la casse d'un nom de `DATA_ROOT`. Le dépôt n'a pas deux noms qui ne diffèrent que par la casse.
- **Fins de ligne.** `.gitattributes` existait déjà (LF partout, CRLF pour les scripts Windows) ; `*.sqlite` y est ajouté en binaire.
- **Scripts.** Le dépôt n'a aucun script PowerShell : il n'y a rien à traduire en bash. Les scripts du VPS (`deploy_web.sh`, `backup_vps.sh`) viendront avec DEP-08 et DEP-09.
- **Secrets et plan de Noam.**
  - `.gitignore` couvre aussi `*.env` et `rclone.conf`.
  - Le plan de Noam n'apparaît dans aucun commit, ni par son nom, ni par ses phrases.
  - L'historique ne contient aucun lien Google Drive.

## Conséquences

- Un run enregistré sur une machine se relit sur l'autre, base SQLite comprise.
- Les manifests écrits avant ce changement gardent leurs chemins absolus ; le code les relit par `data_path`.
