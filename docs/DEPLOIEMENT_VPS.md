# Déploiement de NOAM sur un VPS Linux (OVH) + stockage objet

Version 0.2 du 18/12/2026, validée par le propriétaire (v0.1 relue : ordre inventaire → commande, deux sessions, gel de la revue, rejeu hors compteur d'essais, audit avant push). Ce document est destiné à Claude Code : il décrit la cible, les tâches dans l'ordre, les commandes et les critères d'acceptation. À placer dans `docs/DEPLOIEMENT_VPS.md` du dépôt `Epsilon_Trading`.

Documents liés : `docs/ARCHITECTURE.md` (§1, §2, §7, §9, §10), `docs/reference/NOAM_Contexte_et_decisions.md` (D08, D22, D33, D47, D73, D78, D85), `CLAUDE.md`.

---

## 0. Pourquoi, et ce qui change

**Constat.** `DATA_ROOT` est sur un disque dur USB (~30 Mo/s, D47). La lecture disque prend l'essentiel du temps des passes (signaux intraday sur 2018–2022 : 20 min dont 17 de lecture). Le dépôt lui-même (`N:\Epsilon_Trading`), le `.venv` et les builds Flutter sont sur ce même disque.

**Cible.**

```
PC Windows / téléphone ──Tailscale (VPN privé)──► VPS OVH « noam-vps » (Ubuntu 24.04, NVMe)
                                                   ├─ /home/noam/Epsilon_Trading   dépôt git + Claude Code
                                                   ├─ /srv/noam_data               DATA_ROOT chaud : base/ features/ events/ runs/ db/ logs/
                                                   ├─ noam-api (systemd)           FastAPI + worker, écoute 127.0.0.1:8000
                                                   └─ Caddy :8080                  app Flutter web (statique) + /api → 127.0.0.1:8000
                                                              │ rclone
                                                   OVH Object Storage (bucket privé)
                                                   ├─ noam-data/    copie complète de DATA_ROOT, dont raw/ (archive immuable)
                                                   └─ noam-backup/  sauvegardes quotidiennes (SQLite, runs)
P3 (plus tard, hors de ce document) : un 2e petit VPS « noam-live » (IB Gateway + noam-live), sans historique minute.
```

**Principes.**

1. **Le calcul reste à côté des données chaudes.** `base/` est sur le NVMe du VPS. On ne lit jamais la minute depuis le stockage objet pendant un backtest.
2. **`raw/` ne vit pas sur le VPS.** Il est dans le stockage objet (archive + sauvegarde hors site, point ouvert « Sauvegarde » du journal). On le rapatrie seulement si une reconstruction l'exige.
3. **Rien n'est exposé sur Internet** sauf SSH, et SSH est fermé au public en fin de durcissement. L'API, l'app et les outils ne sont joignables que par Tailscale.
4. **Windows reste fonctionnel.** Le disque N: n'est pas modifié. Le code doit tourner sur les deux systèmes (`DATA_ROOT` par variable d'environnement, scripts PowerShell **et** bash). Retour arrière possible à tout moment.
5. **Mêmes résultats qu'avant.** La migration n'est acceptée que si le run du verdict (D78) rejoué sur le VPS donne les mêmes trades et les mêmes métriques.

**Offre retenue (décision du 19/12, après l'inventaire de DEP-01).** OVH **VPS-3** (gamme VPS 2027) : 6 vCores, 12 Go de RAM, 100 Go NVMe (96 Go utiles), Linux (Ubuntu 24.04 LTS), datacenter **Strasbourg** (SBG), **plus un disque supplémentaire de 50 Go** pour `features/`, `runs/` et `dataset/` (DEP-02 étape 7). Le VPS-4 visé le 18/12 (8 vCores, 24 Go, 200 Go) n'était pas disponible en Europe. Raisons du dimensionnement : données chaudes 55 Go sur le NVMe ; magasins de features 14,6 Go (environ 1,1 Go par version de stratégie, 14 magasins en une semaine) sortis du NVMe sur le disque supplémentaire ; trois sessions Claude Code, builds Flutter et passes parallèles en même temps ; un second projet personnel (développement seulement, sans service public) hébergé sous un utilisateur Linux distinct, sans accès à `/srv/noam_data` ni à `/etc/noam`. La RAM (12 Go) est le point à surveiller : les mesures de DEP-07 décident (✋), et l'on réduit `NOAM_WORKERS` avant toute autre option. Stockage objet OVH Standard, même région que le VPS (SBG).

---

## 1. Répartition des rôles

| Qui | Quoi |
|---|---|
| **Propriétaire** (Claude Code ne peut ni payer ni créer de comptes) | Commande du VPS et du stockage objet, création des comptes Tailscale et des clés, premier accès SSH, envoi des données depuis le PC (DEP-05a), validation des étapes marquées ✋. |
| **Claude Code sur Windows, session moteur** | DEP-01 sauf le point 10 ; fusion de la branche `app` ; audit avant push (DEP-01 point 13). |
| **Claude Code sur Windows, session app** | DEP-01 point 10 (URL de l'API et des WebSocket dans l'app Flutter), sur la branche `app`. |
| **Claude Code sur le VPS** | DEP-03 à DEP-10. Les commandes `sudo` sont proposées et exécutées une par une avec l'accord du propriétaire. |

Règles pour Claude Code pendant ces tâches :
- Ne jamais écrire de secret dans le dépôt (dépôt public, D33). Secrets dans `/etc/noam/noam.env` (hors dépôt) et dans la config rclone.
- Ne jamais ouvrir un port public autre que SSH (22), et seulement jusqu'à DEP-02 étape 6.
- Ne jamais supprimer ni modifier `raw/` (règle d'or 2), ni sur N:, ni dans le bucket.
- Toute commande destructive (suppression, `rclone sync` vers une destination non vide, changement de pare-feu) est annoncée et attend un « oui » explicite.

---

## 2. Tâches

Légende : ✋ = action ou validation du propriétaire. Une tâche n'est finie que si ses critères d'acceptation sont vérifiés.

### DEP-00 Commandes et comptes ✋ (propriétaire, ~30 min)

À faire **après** l'inventaire de DEP-01 point 1, qui décide entre VPS-3 et VPS-4 (retenu le 19/12 : VPS-3 + disque supplémentaire de 50 Go, le VPS-4 n'étant pas disponible en Europe). Les comptes Tailscale et le stockage objet peuvent être créés avant.

1. **OVH, VPS** : commander un **VPS-3** (gamme 2027) et un **disque supplémentaire de 50 Go**, image **Ubuntu 24.04 LTS**, localisation **Strasbourg** (SBG). Ajouter ta **clé SSH publique** à la commande (sinon OVH envoie un mot de passe par e-mail : le changer à la première connexion). Noter l'IPv4.
2. **OVH, stockage objet** : dans un projet Public Cloud, créer un **utilisateur S3** (Object Storage → Utilisateurs) et noter `access key` / `secret key`. Créer deux buckets **privés**, classe Standard, **même région que le VPS** (SBG) : `noam-data` et `noam-backup`. Noter l'**endpoint S3 exact** affiché par OVH (ici `https://s3.sbg.io.cloud.ovh.net`).
3. **Tailscale** : créer un compte (offre Personal gratuite), installer Tailscale sur le PC Windows (et le téléphone si tu veux l'app mobile).
4. **Sécurité des comptes** : activer la double authentification sur OVH, GitHub et Tailscale.
5. **Débit montant** : mesurer le débit d'envoi de ta connexion (speedtest). Il décide du temps de DEP-05a (110 Go ≈ 30 min à 500 Mbit/s, ≈ 2 h 30 à 100 Mbit/s, ≈ 25 h à 10 Mbit/s).
6. **Massive** : noter la date de fin de l'abonnement (renouvellement vers le 8 janvier). `raw/` doit être complet dans le bucket **avant** de résilier (critère de DEP-05a).

**Acceptation** : `ssh ubuntu@<IP>` (ou l'utilisateur indiqué par OVH) fonctionne avec la clé ; les deux buckets existent et sont privés ; Tailscale fonctionne sur le PC.

### DEP-01 Audit de portabilité et inventaire (Claude Code sur Windows)

But : que le même code tourne sous Windows et sous Linux, et savoir exactement quoi transférer.

1. **Inventaire de `DATA_ROOT`** : taille de chaque dossier de premier et second niveau (`raw/massive/day_aggs_v1`, `raw/massive/minute_aggs_v1`, `raw/sec`, `base/minute`, `base/daily_raw`, `base/daily_adj`, `base/reference`, `features/`, `events/`, `fundamentals/`, `dataset/`, `review/`, `runs/`, `db/`, `logs/`, `docs/`). Écrire le résultat dans `docs/perf/inventaire_data_root_2026-12.md`. En déduire le **budget disque du VPS** (voir §3) ; si le total « chaud » dépasse 75 Go, le signaler : VPS-4 directement.
2. **Chemins en dur** : rechercher `N:\`, `F:\`, `E:\`, `C:\`, `\\`, `"\\"` et les concaténations de chaînes pour des chemins ; tout doit partir de `settings.data_root` avec `pathlib`.
3. **Chemins absolus stockés dans les données** : vérifier ce que contiennent la table `runs` de `db/noam.sqlite`, les `manifest.json` des runs, la table `jobs`, les caches de features (clé de cache, index). Tout chemin absolu doit devenir **relatif à `DATA_ROOT`** (migration Alembic si besoin, avec test). Sans cela, les runs existants seront introuvables sur le VPS.
4. **Multiprocessing** : sous Linux, Python 3.12 utilise `fork` par défaut, ce qui peut bloquer Polars (avertissement de la doc Polars) et changer le comportement par rapport à Windows (`spawn`). Forcer explicitement `multiprocessing.get_context("spawn")` pour tous les pools (passes A et B, entrée au hasard, worker). Ajouter un test qui vérifie le contexte utilisé.
5. **Threads** : rendre configurables le nombre de processus du pool et `POLARS_MAX_THREADS` par processus (variables `NOAM_WORKERS`, `POLARS_MAX_THREADS`), pour éviter de lancer 6 processus × 6 threads sur 6 vCores.
6. **Sensibilité à la casse** : Linux distingue `Foo.parquet` et `foo.parquet`. Vérifier que les noms de fichiers générés et lus correspondent exactement.
7. **Fins de ligne** : ajouter `.gitattributes` (`* text=auto eol=lf`, `*.ps1 text eol=crlf`, `*.parquet binary`, `*.sqlite binary`).
8. **Fuseau** : aucune logique ne dépend du fuseau de la machine (stockage UTC, séance via le calendrier). Vérifier, puis forcer `TZ=UTC` dans le service.
9. **API** : `noam serve` doit accepter `--host` et `--port` (défaut `127.0.0.1:8000`, inchangé) et une liste d'origines CORS via `NOAM_CORS_ORIGINS` (vide par défaut). Vérifier que les routes HTTP et WebSocket fonctionnent derrière un préfixe retiré par le proxy (`/api/...` → `/...`) : pas d'URL absolue construite côté serveur.
10. **App Flutter** : l'URL de l'API vient de `--dart-define=API_BASE_URL=...`. Défaut inchangé pour Windows (`http://127.0.0.1:8000`). Valeur pour le VPS : `/api` (relatif, même origine). Les WebSocket dérivent leur URL de la même base (`ws`/`wss` selon la page).
11. **Scripts** : pour chaque script PowerShell de `scripts/`, un équivalent bash (`scripts/*.sh`, exécutable, `set -euo pipefail`).
12. **Secrets et fichiers locaux** : vérifier que `.gitignore` couvre `.env`, `*.env`, `rclone.conf`, `DATA_ROOT`, `app/build/`, et que le plan de Noam n'est nulle part dans le dépôt ni son historique poussé (D81).
13. **Audit avant push** (session moteur, après la fusion de `app`) : sur tout l'historique qui sera poussé, aucun secret (clés, identifiants de compte), aucune donnée de marché (`*.parquet`, `*.csv` de prix, images de graphiques réels), aucun document de Noam ni lien Google Drive privé, aucun gain chiffré. Vérifier que `origin/main` est un ancêtre de `main` (push sans `--force`) ; sinon, l'expliquer au propriétaire **avant** toute action. Donner au propriétaire la commande exacte de push.

**Acceptation** : `pytest`, `ruff`, `pyright`, `flutter analyze` et `flutter test` verts sous Windows ; un run court (un mois) donne les mêmes résultats avant et après ces changements ; inventaire écrit ; branche `app` fusionnée dans `main` ; audit avant push sans anomalie ; `main` poussée sur GitHub par le propriétaire.

### DEP-02 Durcissement du serveur ✋ (Claude Code propose, le propriétaire exécute ou valide chaque commande)

Connexion initiale avec l'utilisateur fourni par OVH (souvent `ubuntu`).

1. Mises à jour et paquets de base :
   ```bash
   sudo apt update && sudo apt -y full-upgrade
   sudo apt -y install git tmux htop ncdu unzip curl ca-certificates sqlite3 build-essential ufw unattended-upgrades
   sudo dpkg-reconfigure -plow unattended-upgrades   # répondre Oui
   sudo timedatectl set-timezone UTC
   sudo hostnamectl set-hostname noam-vps
   ```
   **Piège IPv6 (rencontré le 20/12/2026)** : Google refuse les connexions IPv6 de ce VPS (« service not available in your location »), ce qui casse les téléchargements de Flutter (stockage Google) et de pub.dev. Correctif : préférer l'IPv4 pour la résolution de noms, en décommentant ou ajoutant dans `/etc/gai.conf` la ligne
   ```
   precedence ::ffff:0:0/96  100
   ```
   (`echo 'precedence ::ffff:0:0/96  100' | sudo tee -a /etc/gai.conf`, sans redémarrage). Vérifier avec `getent ahosts storage.googleapis.com | head -1` : la première adresse doit être en IPv4.
2. Utilisateur dédié `noam` avec sudo et ta clé SSH :
   ```bash
   sudo adduser --disabled-password --gecos "" noam
   sudo usermod -aG sudo noam
   sudo mkdir -p /home/noam/.ssh && sudo cp ~/.ssh/authorized_keys /home/noam/.ssh/
   sudo chown -R noam:noam /home/noam/.ssh && sudo chmod 700 /home/noam/.ssh && sudo chmod 600 /home/noam/.ssh/authorized_keys
   echo "noam ALL=(ALL) ALL" | sudo tee /etc/sudoers.d/noam   # mot de passe sudo demandé
   sudo passwd noam                                             # choisir un mot de passe fort (sudo uniquement)
   ```
   Tester `ssh noam@<IP>` dans un **second terminal** avant de continuer.
3. SSH : clés uniquement, pas de root. Fichier `/etc/ssh/sshd_config.d/10-noam.conf` :
   ```
   PasswordAuthentication no
   KbdInteractiveAuthentication no
   PermitRootLogin no
   ```
   `sudo systemctl reload ssh`, puis re-tester dans un second terminal.
4. Swap de sécurité (12 Go de RAM) :
   ```bash
   sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
   echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
   echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swap.conf && sudo sysctl --system
   ```
5. Tailscale :
   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   sudo tailscale up --ssh --hostname noam-vps
   ```
   ✋ Ouvrir le lien affiché, rattacher la machine au compte ; dans la console Tailscale, **désactiver l'expiration de clé** pour `noam-vps`. Tester depuis le PC : `ssh noam@noam-vps`.
6. Pare-feu (dans cet ordre, **après** avoir vérifié l'étape 5) :
   ```bash
   sudo ufw default deny incoming
   sudo ufw default allow outgoing
   sudo ufw allow in on tailscale0
   sudo ufw allow 22/tcp          # temporaire
   sudo ufw enable
   ```
   ✋ Une fois l'accès par Tailscale confirmé plusieurs fois : `sudo ufw delete allow 22/tcp`. SSH n'est alors plus joignable depuis Internet. **Secours** : console KVM de l'espace client OVH.
7. **Disque supplémentaire OVH (50 Go)**, à faire juste après le clonage du dépôt (DEP-03) et **avant** DEP-05b. Il reçoit les dossiers qui grossissent : `features/` (cache), `runs/` et `dataset/`. `db/`, `base/` et le reste de `DATA_ROOT` restent sur le NVMe local.
   ```bash
   lsblk                                                        # repérer le disque de 50 Go sans partition montée (souvent /dev/sdb)
   sudo ~/Epsilon_Trading/scripts/setup_extra_disk.sh /dev/sdX  # remplacer sdX
   ```
   Le script affiche le disque, puis ✋ demande de **retaper le nom du périphérique** avant de le formater en ext4 (étiquette `noam-extra`) ; un disque qui porte déjà ce système de fichiers est gardé tel quel. Il le monte par UUID sur `/mnt/noam_extra` avec `nofail` (le VPS démarre même sans lui), puis monte `features/`, `runs/` et `dataset/` du disque en *bind* à leur place sous `/srv/noam_data` (entrées ajoutées à `/etc/fstab`, copie de l'ancien fichier dans `/etc/fstab.before-noam-extra`). Les points de montage vides du NVMe appartiennent à root en mode `000` : si le disque manque, une écriture échoue au lieu de remplir le NVMe, et `noam-api` ne démarre pas (`RequiresMountsFor`). Il refuse un dossier déjà rempli sur le NVMe et le disque du système. On peut le relancer sans risque : il n'ajoute que ce qui manque.

**Acceptation** : connexion `ssh noam@noam-vps` via Tailscale ; `ssh` sur l'IP publique refusé ; `sudo ufw status` ne montre que `tailscale0` ; `unattended-upgrades` actif ; swap visible dans `free -h` ; après `sudo reboot`, `findmnt /srv/noam_data/features`, `findmnt /srv/noam_data/runs` et `findmnt /srv/noam_data/dataset` montrent le disque supplémentaire.

### DEP-03 Outils de développement (Claude Code ou propriétaire, en `noam`)

```bash
# uv et Python 3.12
curl -LsSf https://astral.sh/uv/install.sh | sh
source ~/.bashrc && uv python install 3.12

# rclone (version récente, pas celle d'apt)
curl https://rclone.org/install.sh | sudo bash

# Caddy (dépôt officiel)
sudo apt -y install debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt -y install caddy

# Flutter : même version que sous Windows (relever `flutter --version` sur le PC)
git clone https://github.com/flutter/flutter.git -b stable ~/flutter
cd ~/flutter && git checkout <version_du_PC>
echo 'export PATH="$HOME/flutter/bin:$PATH"' >> ~/.bashrc && source ~/.bashrc
flutter config --enable-web && flutter doctor

# Claude Code (installeur natif), à lancer ensuite dans tmux
curl -fsSL https://claude.ai/install.sh | bash
```

Si une commande d'installation ne correspond plus à la documentation officielle de l'outil, suivre la documentation officielle et le noter dans le résumé.

GitHub : générer une clé dédiée au VPS (`ssh-keygen -t ed25519 -C "noam-vps"`), ✋ l'ajouter au compte GitHub, puis :

```bash
git clone git@github.com:<compte>/Epsilon_Trading.git ~/Epsilon_Trading
cd ~/Epsilon_Trading && git config user.name "<nom>" && git config user.email "<email>"
```

**Acceptation** : `uv --version`, `rclone version`, `caddy version`, `flutter doctor` (web OK, Android/Chrome non requis), `claude --version` ; dépôt cloné.

### DEP-04 Stockage objet et rclone

Config rclone (`rclone config`, ou fichier `~/.config/rclone/rclone.conf`, droits 600, **jamais dans le dépôt**) :

```ini
[ovh]
type = s3
provider = Other
access_key_id = <access key OVH>
secret_access_key = <secret key OVH>
endpoint = https://s3.sbg.io.cloud.ovh.net
region = sbg
acl = private
```

Même configuration à créer **sur le PC Windows** (rclone pour Windows, `rclone config`), pour DEP-05a.

**Acceptation** : `rclone lsd ovh:` liste `noam-data` et `noam-backup` depuis le VPS et depuis le PC ; un fichier test envoyé puis supprimé.

### DEP-05 Transfert des données

#### DEP-05a Envoi depuis le PC vers le bucket ✋ (propriétaire, PowerShell)

**Gel** : à partir du début de l'envoi et jusqu'à la bascule (DEP-11), aucune revue des setups, aucun run et aucune écriture dans `DATA_ROOT` sous Windows. Sinon les étiquettes et le registre divergent entre N: et le VPS (D85).

Désactiver la mise en veille pendant l'envoi. `features/` est un cache régénérable : on ne l'envoie pas.

N: est un disque à plateaux : `--transfers 4` limite les lectures en parallèle (plus de fichiers en même temps ferait sauter la tête de lecture d'un fichier à l'autre sans gagner de débit). Les journaux vont sur N: et pas sur C:, qui est presque plein.

```powershell
$SRC = "N:\Epsilon_Trading\NOAM_DATA"   # vérifier le chemin réel de DATA_ROOT
$LOG = "N:\dev\logs"                    # hors de DATA_ROOT : n'est pas envoyé
New-Item -ItemType Directory -Force $LOG | Out-Null
rclone copy $SRC ovh:noam-data --exclude "features/**" --transfers 4 --checkers 8 --progress --log-file "$LOG\rclone_upload.log" --log-level INFO
rclone check $SRC ovh:noam-data --exclude "features/**" --one-way --log-file "$LOG\rclone_check.log"
```

En cas de coupure, relancer la même commande : rclone ne renvoie que ce qui manque. `rclone check` doit finir avec 0 différence.

Option si le débit montant est trop faible (> 12 h) : tant que l'abonnement Massive est actif, `raw/massive/` peut être copié directement de l'S3 de Massive vers `ovh:noam-data/raw/massive/` depuis le VPS (rclone entre deux remotes, avec les clés S3 Massive du kit S1), et seuls `base/`, `events/`, `fundamentals/`, `raw/sec`, `raw/cboe`, `raw/massive/reference`, `runs/`, `db/`, `logs/` partent du PC. Vérifier ensuite que les fichiers raw ont les mêmes tailles que ceux de N: (liste comparée par Claude Code). Les données Massive restent dans un bucket **privé** (usage personnel).

Juste avant la bascule, relancer la même commande `rclone copy` puis `rclone check` (seuls les fichiers modifiés repartent, dont `db/noam.sqlite`), puis DEP-05b une seconde fois.

**Acceptation** : `rclone check` sans différence ; `raw/` complet dans le bucket (même nombre de séances que le rapport d'intégrité : 2 500 day et 2 500 minute au 11/12/2026). À partir de là, l'abonnement Massive peut être résilié sans perte (point ouvert du journal).

#### DEP-05b Rapatriement sur le VPS (Claude Code)

`/srv/noam_data` existe déjà (`noam:noam`, `750`, illisible par les autres utilisateurs, DEP-12) : le script du disque supplémentaire (DEP-02 étape 7) l'a créé et y a monté `features/`, `runs/` et `dataset/`. Vérifier ces montages **avant** la copie, sinon `runs/` et `dataset/` ne pourraient pas être écrits (points de montage en `000`) :

```bash
findmnt /srv/noam_data/runs && findmnt /srv/noam_data/dataset && findmnt /srv/noam_data/features
rclone copy ovh:noam-data /srv/noam_data --exclude "raw/**" --transfers 16 --checkers 32 --progress
rclone check ovh:noam-data /srv/noam_data --exclude "raw/**" --one-way
df -h /srv/noam_data /mnt/noam_extra && du -sh /srv/noam_data/*
```

`runs/` et `dataset/` arrivent sur le disque supplémentaire, le reste sur le NVMe ; `features/` reste vide jusqu'à DEP-06 étape 3, qui le régénère sur le disque supplémentaire. Le trafic entre le bucket et le VPS de la même région est rapide et sans frais de sortie.

**Acceptation** : `rclone check` sans différence ; espace libre ≥ 20 % du NVMe et du disque supplémentaire après rapatriement (sinon : décision ✋ entre agrandir le disque supplémentaire et purger de vieux runs ou magasins de features).

### DEP-06 Installation du backend

1. Fichier d'environnement hors dépôt, `/etc/noam/noam.env` (`sudo mkdir /etc/noam`, propriétaire `root:noam`, droits `640`). Reprendre **les mêmes noms de variables** que `.env.example` et `settings.py` ; au minimum :
   ```
   DATA_ROOT=/srv/noam_data
   DB_URL=sqlite:////srv/noam_data/db/noam.sqlite
   LOG_LEVEL=INFO
   TZ=UTC
   NOAM_WORKERS=5
   POLARS_MAX_THREADS=1
   NOAM_CORS_ORIGINS=
   SEC_USER_AGENT="<nom e-mail>"   # entre guillemets : la valeur contient une espace ; si une commande EDGAR est relancée
   ```
   Les clés Massive ne sont ajoutées que si un téléchargement est nécessaire.
   Modèle sans secret : `deploy/noam.env.example` (`sudo install -m 640 -o root -g noam deploy/noam.env.example /etc/noam/noam.env`). `POLARS_MAX_THREADS` n'y est pas fixé (voir DEP-07).
2. Installation et tests :
   ```bash
   cd ~/Epsilon_Trading/backend
   uv sync --frozen
   set -a && source /etc/noam/noam.env && set +a
   uv run pytest -q
   uv run pytest -q -m data          # tests qui lisent DATA_ROOT
   uv run ruff check . && uv run pyright
   uv run noam data verify            # sans --full : raw/ n'est pas sur le VPS ; adapter si la commande l'exige
   ```
3. Régénérer le cache `features/` avec la commande du projet (environ 6 min sur Windows, P1-06) et noter le temps.

**Acceptation** : tous les tests verts sous Linux avec `uv.lock` inchangé ; cache de features reconstruit ; aucune erreur de chemin.

### DEP-07 Recette : mêmes résultats, et plus vite

1. **Rejeu du verdict.** Rejeu technique : il **ne compte pas** comme un essai dans le compteur de la famille (D72) et ne touche pas au verrou de la validation. Retrouver le run 2 du verdict (D78 : V2, risque constant, 28 000 USD, entraînement 2018–2022) dans le registre, relire son `manifest.json` (stratégie, hash, paramètres, graine, commit) et le rejouer avec la même commande sur le VPS, au même commit.
   - Comparer : `metrics.json` (236 trades, espérance −0,089 R, PF 0,94, drawdown 15,1 %…), le contenu de `trades.parquet` et `fills.parquet` (comparaison des données triées, pas des octets du fichier, car les métadonnées Parquet peuvent différer), le nombre de signaux et d'exécutions de la passe B.
   - Toute différence bloque la suite : l'expliquer (version de bibliothèque, ordre de tri, chemin, multiprocessing) avant de continuer.
2. **Mesures de performance**, consignées dans `docs/perf/vps_2026-12.md`, avec les chiffres Windows en regard :
   - passe A sur 2018–2024 (Windows : 30 s) ;
   - signaux intraday sur 2018–2022 (Windows : 20 min dont 17 de lecture) ;
   - passe B chemins sur 2018–2022 (Windows : 15 min) ;
   - passe C et verdict complet (stress des coûts, 200 tirages au hasard) ;
   - lecture des barres minute de 200 tickers d'une séance, à froid et en cache : rétablir l'objectif initial de P1-02 (< 1 s à froid) pour les tests `perf` lancés sur le VPS (D47, D73).
   - essayer 2 ou 3 réglages `NOAM_WORKERS` × `POLARS_MAX_THREADS` (ex. 5×1, 3×2, 6×1) et garder le plus rapide ; relever le pic de RAM (`/usr/bin/time -v` ou `htop`). Si le pic dépasse ~9 Go (12 Go de RAM au total) ou si le swap sert pendant un run : ✋ décision, en réduisant d'abord `NOAM_WORKERS` avant toute autre option.

Fait le 20/12 (`docs/perf/vps_2026-12.md`, scripts `scripts/vps/replay_run.sh`, `compare_runs.py`, `perf_dep07.sh`) : rejeu identique, accepté ; `POLARS_MAX_THREADS` laissé non défini (6 threads, le plus rapide ; une valeur fixée bride aussi les passes du moteur, qui tournent dans un seul processus) ; `NOAM_WORKERS` sans effet sur le VPS (commandes de données qui lisent `raw/`). Pic de 8,5 Go en passe A : le propriétaire garde le VPS-3 avec **une seule commande lourde à la fois**, garantie par le verrou `DATA_ROOT/tmp/heavy.lock` (ADR 0036).

**Acceptation** : résultats identiques au run Windows ; tableau de performance rempli ; réglages retenus écrits dans `/etc/noam/noam.env`.

### DEP-08 Services : API, app web, accès

Les fichiers sont dans le dépôt (`deploy/`, `scripts/`) : les installer, ne pas les recopier à la main.

1. **Service API** `deploy/noam-api.service` (utilisateur `noam`, `EnvironmentFile=/etc/noam/noam.env`, `uv run --frozen noam serve --host 127.0.0.1 --port 8000`, redémarrage en cas d'échec, `RequiresMountsFor` sur `features/`, `runs/` et `dataset/` du disque supplémentaire) :
   ```bash
   sudo cp ~/Epsilon_Trading/deploy/noam-api.service /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now noam-api
   journalctl -u noam-api -f
   ```
   `noam serve` lance aussi le worker de jobs (P1-14).
2. **Build de l'app web** : `scripts/deploy_web.sh` vérifie la version de Flutter figée (`docs/SETUP_FLUTTER.md`), lance `flutter pub get` puis `flutter build web --release --dart-define=API_BASE_URL=/api`, et publie `build/web/` dans `/srv/noam_web` (`rsync --delete`). L'app n'utilise pas `build_runner`. Une fois, avant le premier lancement :
   ```bash
   sudo mkdir -p /srv/noam_web && sudo chown noam:noam /srv/noam_web
   ~/Epsilon_Trading/scripts/deploy_web.sh
   ```
3. **Caddy** `deploy/Caddyfile` (HTTP simple sur `:8080` : le trafic est déjà chiffré par Tailscale ; le pare-feu n'autorise que `tailscale0`). `handle_path /api/*` retire le préfixe `/api`, WebSocket compris, vers `127.0.0.1:8000` ; le reste sert `/srv/noam_web`, avec repli sur `index.html` pour le routeur de l'app.
   ```bash
   sudo cp ~/Epsilon_Trading/deploy/Caddyfile /etc/caddy/Caddyfile
   caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy
   ```
   Variante possible : `tailscale serve` pour obtenir une URL HTTPS sur le domaine Tailscale ; à n'adopter que si un besoin apparaît (ex. fonctionnalités web qui exigent HTTPS).
4. **Développement Flutter** (rechargement à chaud), si besoin : `flutter run -d web-server --web-hostname 0.0.0.0 --web-port 8081 --dart-define=API_BASE_URL=http://noam-vps:8080/api`, avec `NOAM_CORS_ORIGINS=http://noam-vps:8081` le temps du développement (redémarrer `noam-api`). Le port 8081 n'est joignable que par Tailscale.

**Jusqu'à la bascule** : le service est installé avec la surcharge de préproduction (`sudo install -D -m 644 deploy/noam-api-staging.conf /etc/systemd/system/noam-api.service.d/staging.conf`, après `scripts/vps/staging_data.sh`), retirée en DEP-11. Contrôle depuis le VPS : `scripts/vps/check_api_job.py http://noam-vps:8080/api` (backtest d'entraînement lancé à travers Caddy et suivi par WebSocket).

**Acceptation** : depuis le PC et depuis le téléphone connectés à Tailscale, `http://noam-vps:8080` ouvre l'app ; liste des runs affichée ; lancement d'un backtest court depuis l'app avec suivi de la progression par WebSocket ; `curl http://<IP publique>:8080` échoue depuis l'extérieur ; `noam-api` redémarre seul après `sudo reboot`.

Fait et accepté le 21/12 : app ouverte depuis le PC et le téléphone, backtest lancé depuis l'app suivi jusqu'au bout (run 9 de la préproduction), IP publique muette sur le port 8080 ; contrôle `check_api_job.py` réussi (88 s) ; services revenus seuls après trois redémarrages brutaux (incident OVH du 20/12).

### DEP-09 Sauvegardes automatiques

À sauvegarder : `db/noam.sqlite` (registre des runs, jobs, compteur d'essais, étiquettes et traits de la revue : **irremplaçable**), `review/`, `runs/` (sur le disque supplémentaire), `logs/`. Le code et les stratégies sont dans git. `base/` et `features/` sont régénérables (et `base/` est déjà dans `noam-data`) ; `dataset/` aussi (commande `noam lab`), à partir de `base/` et `features/`.

Fichiers du dépôt :
- `scripts/backup_vps.sh` : copie cohérente de la base (`sqlite3 .backup`, même pendant un run), vérifiée par `PRAGMA integrity_check` avant l'envoi, déposée sous `ovh:noam-backup/db/noam-<date et heure UTC>.sqlite` ; puis `rclone copy` de `runs/`, `review/` et `logs/` (copie : rien n'est supprimé côté bucket) ; enfin suppression des copies de la base de plus de 45 jours. Il ne lit que `DATA_ROOT` dans `/etc/noam/noam.env` (le fichier n'est pas exécuté par bash). Réglages facultatifs : `NOAM_BACKUP_REMOTE` (défaut `ovh:noam-backup`), `NOAM_BACKUP_KEEP_DAYS` (défaut 45).
- `deploy/noam-backup.service` (utilisateur `noam`, priorité basse, ne démarre que si `runs/` est monté) et `deploy/noam-backup.timer` (tous les jours à 03:30 UTC, `Persistent=true` : une sauvegarde manquée VPS éteint part au démarrage suivant).

Installation :

```bash
cd ~/Epsilon_Trading
sudo cp deploy/noam-backup.service deploy/noam-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now noam-backup.timer
sudo systemctl start noam-backup && journalctl -u noam-backup -n 20    # première exécution, à la main
```

✋ Activer aussi la sauvegarde automatique incluse du VPS dans l'espace client OVH (filet de sécurité supplémentaire, pas un remplacement).

**Acceptation** : une exécution manuelle réussit (dernière ligne du journal : `backup … done`) ; ✋ **test de restauration** : télécharger la dernière base dans `/tmp` (`rclone copy ovh:noam-backup/db /tmp/restore --max-age 2d`), l'ouvrir avec `sqlite3`, compter les runs ; la minuterie apparaît dans `systemctl list-timers`.

Fait le 21/12 : minuterie active (03:30 UTC), exécution par le service réussie ; restauration testée dans un dossier à part (base intègre, ses tables identiques au registre, `review/` et `runs/2` identiques au bit près).

### DEP-10 Poste de travail et documentation

1. **Travailler sur le VPS** : depuis le PC, VS Code + extension Remote-SSH vers `noam@noam-vps`, ou un terminal SSH. Lancer Claude Code **dans tmux** (`tmux new -s claude`, puis `claude` dans `~/Epsilon_Trading`) pour qu'une coupure réseau n'interrompe pas une session. Se réattacher avec `tmux attach -t claude`.
   **Une seule session depuis le 23/12 (D92)** : la session `moteur`, dans `~/Epsilon_Trading`, sur `main`, fait le moteur et l'app (`tmux new -s moteur`, puis `tmux attach -t moteur`). Jusqu'au 23/12 (D74), une seconde session travaillait sur la branche `app` dans le worktree `~/Epsilon_Trading_app` ; branche et worktree sont supprimés.
2. **Un seul endroit de travail à la fois** : avant de changer de machine, `git push` ; en arrivant, `git pull`. La copie Windows reste utilisable (avec `DATA_ROOT=N:\...`) mais n'est plus le poste principal.
3. **Mettre à jour la documentation** :
   - `CLAUDE.md` : « Phase en cours » (backtest sur le VPS, données sur NVMe), commandes bash en plus de PowerShell, emplacement de `DATA_ROOT`, rappel de tmux.
   - `docs/ARCHITECTURE.md` : §1 (schéma de déploiement ci-dessus), §2.1 (`DATA_ROOT` sur le VPS, `raw/` dans le stockage objet), §7 (sécurité : API sur 127.0.0.1 derrière Caddy, accès par Tailscale), §9 (le live sur un second VPS dédié), §10 (nouveaux temps mesurés).
   - ADR « Déploiement sur VPS Linux + stockage objet » (numéro suivant de la série concernée, D74).
   - `docs/reference/NOAM_Contexte_et_decisions.md` : ✋ proposer au propriétaire une décision (D87 ou suivante, D86 étant déjà prise) du type : « Données de travail et backtest déplacés sur un VPS OVH Linux (VPS-3, NVMe, disque supplémentaire de 50 Go) ; `raw/` et sauvegardes sur OVH Object Storage ; accès uniquement par Tailscale ; remplace la piste SSD externe de D47 ; le live (P3) aura son propre petit VPS. » avec les temps mesurés en DEP-07.

**Acceptation** : documentation à jour et poussée ; une session Claude Code complète (tâche du backlog) menée sur le VPS.

Fait le 21/12 : `CLAUDE.md`, `ARCHITECTURE.md`, ADR 0036 (acceptée avec D89, journal r40).

### DEP-12 Second projet personnel (développement seulement) ✋

Le VPS héberge aussi le **poste de développement** d'un second projet personnel, sous l'utilisateur Linux `racine`. La procédure complète est dans le document de ce projet (`Racine_Installation_dev_VPS.md`, rangé dans son propre dépôt, pas ici). Les deux projets s'ignorent : aucune session Claude Code de NOAM ne lit ni n'écrit dans `/home/racine`, et inversement.

À faire après DEP-02. Ce qui concerne NOAM :

1. **Isolement** : `racine` n'a pas sudo et n'est dans aucun groupe de NOAM. `/home/noam`, `/srv/noam_data` (750, DEP-05b) et `/etc/noam` (640 `root:noam`) lui sont illisibles. Vérification par le propriétaire :
   ```bash
   sudo -u racine ls /home/noam /srv/noam_data /etc/noam     # trois « Permission denied » attendus
   ```
2. **Ressources** : `racine` est plafonné (`MemoryMax=4G`, `CPUWeight=50` sur sa tranche systemd `user-<uid>.slice` ; 4 Go décidés par le propriétaire le 22/12, sur 12 Go). Les réglages `NOAM_WORKERS` de DEP-07 sont mesurés sans activité de `racine`, puis vérifiés une fois avec ses tests en cours.
3. **Ports** réservés au second projet, joignables seulement par Tailscale : 5173, 4173, 9323. NOAM garde 8000 (local), 8080 et 8081.
4. **Aucun service public** pour ce projet sur ce VPS : sa mise en ligne se fera ailleurs.

**Acceptation** : la vérification du point 1 donne trois refus ; `sudo -l -U racine` n'autorise rien.

### DEP-13 Relance des sessions Claude Code après un redémarrage

Demandée le 23/12 après les redémarrages d'OVH des 21 et 22/12 (le VPS a aussi changé d'hôte) : la session Claude Code `moteur` reprend seule dans tmux, sans attendre une connexion SSH. Depuis D92, elle est la seule (la session `app` est fermée).

- **Script** `deploy/claude-sessions.sh`, idempotent, pour la paire (`moteur`, `~/Epsilon_Trading`) : si la session tmux n'existe pas, il la crée détachée et y lance `claude --continue "<message>"` quand le dossier a une conversation à reprendre (`~/.claude/projects/<chemin>/*.jsonl`), sinon `claude`, puis un shell de connexion pour que la fenêtre reste ouverte. Message envoyé : « Le VPS a redémarré. Fais le point (git status, ce qui était en cours, montages, verrou des commandes lourdes) puis attends mes instructions, sans relancer de calcul lourd. » (`claude --help` : `claude [options] [prompt]`, le message suit `--continue`.) Il attend d'abord le réseau (résolution de `api.anthropic.com`, 2 min au plus). Si la session existe et qu'un processus `claude` tourne sous l'une de ses fenêtres (`claude --continue`, ou `claude attach` qui affiche une session du démon), il n'y touche pas. Si Claude Code en est sorti et que la fenêtre attend à l'invite du shell, il y tape la même commande ; une fenêtre occupée par autre chose est laissée telle quelle (correction du 23/12 : la première version ne regardait que l'existence de la session tmux).
- **Service utilisateur** `deploy/claude-sessions.service` (oneshot, `KillMode=process` pour que le serveur tmux survive au script), lié dans `~/.config/systemd/user/` et activé (`systemctl --user enable claude-sessions`).
- ✋ **Linger** (une fois, propriétaire) : `sudo loginctl enable-linger noam`, pour que le gestionnaire systemd de `noam` démarre au boot sans connexion.
- **Contrôle à distance** : `"remoteControlAtStartup": true` dans `~/.claude/settings.json` (hors dépôt), pour reprendre les sessions depuis l'application Claude.
- **Essai du 23/12, sans redémarrer le serveur** : avec `CLAUDE_SESSIONS` pointé sur une session `ztest` (dossier vide), le service a ouvert `claude` (écran « Trust this folder? »), la session tuée a été recréée au lancement suivant ; avec les paires par défaut, `moteur` et `app` sont restées telles quelles (« already running »). La branche `--continue` et son message ont été vérifiés avec un faux `claude` (`CLAUDE_BIN`, `CLAUDE_CONFIG_DIR`), pour ne pas reprendre une vraie conversation.
- **Essai de la correction, 23/12** (faux `claude` nommé `claudestub`, session `ztest`) : session absente → créée ; Claude en cours → « already running » ; Claude arrêté, fenêtre au shell → relancé dans la fenêtre ; fenêtre occupée par `sleep` → laissée. Avec la paire par défaut : `moteur: already running` (la fenêtre affiche cette session par `claude attach`).
- Commandes : `systemctl --user status claude-sessions`, `journalctl --user -u claude-sessions`, `tmux attach -t moteur`.

**Acceptation** : après le prochain redémarrage, `tmux ls` montre `moteur`, et la session a fait le point sans rien lancer de lourd.

### DEP-11 Bascule et retour arrière

- La bascule est effective quand DEP-07 et DEP-08 sont acceptés.
- **Jusqu'à la bascule** (décision du propriétaire du 20/12) : il peut encore relire des setups sous Windows. Sur le VPS, rien n'est écrit dans `db/noam.sqlite` ni dans `review/` de `/srv/noam_data` ; l'API tourne sur la préproduction `~/staging_data` (copie de `db/`, `runs/`, `review/` ; `scripts/vps/staging_data.sh`, surcharge `deploy/noam-api-staging.conf`) et tout essai se fait dans un `DATA_ROOT` à part.
- **Bascule faite le 21/12** : synchronisation finale du PC vers le bucket sans fichier nouveau (rien d'écrit sous Windows depuis le 20/12) ; `db/`, `review/` et `runs/` du bucket déjà identiques au VPS (`rclone check` : 0 différence), donc rien recopié ; surcharge de préproduction retirée, `/health` sur `/srv/noam_data` avec les runs 1 à 6 ; sauvegarde lancée ; `~/staging_data` supprimé (essais 7 à 9 seulement), le magasin de features `b09fb630f96c6efd` calculé à travers lui gardé dans `/srv/noam_data/features`. Depuis, plus rien n'est écrit sous Windows. **Acceptée le 21/12** : `rclone check` final du PC (`N:` ↔ `ovh:noam-data`, sans `features/`) : 0 différence sur 70 205 fichiers.
- **Marche de la bascule** :
  1. ✋ Propriétaire, sous Windows, après sa dernière revue : synchronisation finale `rclone copy` de `db/` et `review/` (et des runs faits entre-temps) vers `ovh:noam-data`, puis `rclone check` sans différence.
  2. Claude Code sur le VPS, après le « oui » du propriétaire (écrasement de `db/noam.sqlite` et de `review/`) : `rclone copy ovh:noam-data/db /srv/noam_data/db`, idem `review/` et `runs/`, `rclone check` de ces dossiers, `PRAGMA integrity_check`, nombre de runs comparé à celui de Windows.
  3. ✋ Retrait de la surcharge : `sudo rm /etc/systemd/system/noam-api.service.d/staging.conf && sudo systemctl daemon-reload && sudo systemctl restart noam-api` ; `/health` doit montrer `data_root: /srv/noam_data`.
  4. Première sauvegarde après la bascule (`sudo systemctl start noam-backup`), puis suppression de `~/staging_data` (avec l'accord du propriétaire).
- **Retour arrière** : à tout moment, le PC avec N: fonctionne comme avant (code compatible Windows, données intactes). Rien n'est supprimé de N: dans le cadre de ce document.
- Après un mois sans retour arrière, ✋ le propriétaire décide quoi faire de N: (archive froide hors ligne, par exemple).
- Si les runs produits sur le VPS doivent être consultés sous Windows : `rclone copy ovh:noam-backup/runs ...` vers N:, ou consulter l'app sur le VPS.

---

## 3. Budget disque du VPS-3 (100 Go NVMe + 50 Go supplémentaires)

Inventaire du 18/12 (`docs/perf/inventaire_data_root_2026-12.md`) : chaud 54,95 Go dont `base/minute` 52,27 Go ; `features/` 14,60 Go (14 magasins) ; `raw/` 50,84 Go (stockage objet seulement).

**NVMe (96 Go utiles)**

| Poste | Estimation |
|---|---|
| Ubuntu, paquets, swap 4 Go | ~7 Go (mesuré le 20/12, outils compris : 8,9 Go) |
| Flutter SDK + cache pub, uv + `.venv`, dépôt, builds web | ~4 Go |
| `base/` (minute 52,3 Go, daily brut et ajusté, référentiel, marché) | ~55 Go (mesuré) |
| `events/`, `fundamentals/`, `review/`, `db/`, `logs/` | < 1 Go (jusqu'à 3 Go) |
| Second projet personnel (utilisateur distinct : dépôt, `node_modules`, navigateurs de test) | ~5 Go |
| **Total** | **~72 à 74 Go, soit ~23 % libres** |

**Disque supplémentaire (49 Go utiles, DEP-02 étape 7)**

| Poste | Estimation |
|---|---|
| `features/` (cache régénérable) | ~1,1 Go par magasin ; 14,6 Go pour les 14 magasins du 18/12, seuls les magasins utiles sont reconstruits |
| `runs/` | 0,42 Go le 18/12, croît avec les essais |
| `dataset/` | 0,05 Go (`candidates_v1`, `v2`), `candidates_v3` à venir |

Marge à garder libre : ≥ 20 % sur chacun des deux disques. Le NVMe est juste au-dessus : tout nouveau gros poste va sur le disque supplémentaire, et les magasins de features inutilisés sont purgés. Si la RAM sature en DEP-07, réduire `NOAM_WORKERS` avant toute autre option.

---

## 4. Coûts mensuels attendus

| Poste | Coût |
|---|---|
| OVH VPS-3, Linux, Strasbourg, avec le disque supplémentaire de 50 Go (commande du 19/12) | 17,27 € TTC |
| OVH Object Storage, ~106 Go, à l'usage (environ 7 € par To et par mois annoncés par OVH) | < 1 € |
| Tailscale Personal | gratuit |
| **Total** | **~18 € TTC/mois** (contre ~25 € pour le VPS-4 visé le 18/12) |
| P3, plus tard : second VPS « noam-live » (VPS-1) | ~4,60 € TTC |

Prix de la commande du 19/12/2026 (VPS et disque) ; stockage objet facturé à l'usage.

---

## 5. Hors périmètre (P3, pour mémoire)

- Le live tourne sur un **second VPS** dédié (`noam-live`, VPS-1 ou VPS-2), dans le même réseau Tailscale : IB Gateway + IBC + `noam-live`. Raison : un backtest qui occupe tout le processeur du VPS de recherche ne doit jamais retarder un ordre ou un stop, et aucune clé capable de passer des ordres ne doit se trouver sur la machine de recherche (dossier d'architecture §19).
- Ce VPS n'a besoin que du daily récent (quelques Go), des stratégies validées et du flux IBKR ; pas de l'historique minute.
- Le kill switch et le suivi des positions de l'app mobile passeront par Tailscale, comme l'app de recherche.

---

## 6. Liste de contrôle sécurité (à cocher en fin de déploiement)

- [ ] Double authentification sur OVH, GitHub, Tailscale.
- [ ] SSH : clés uniquement, root interdit, port 22 fermé au public (`ufw` : `tailscale0` seul).
- [ ] API sur `127.0.0.1` uniquement ; app et API joignables seulement par Tailscale.
- [ ] Buckets privés ; clés S3 seulement dans `rclone.conf` (droits 600) sur le VPS et le PC.
- [ ] `/etc/noam/noam.env` en `640 root:noam` ; aucun secret dans git (vérifier `git log -p` sur les fichiers de config).
- [ ] Mises à jour de sécurité automatiques actives.
- [ ] Sauvegarde quotidienne testée par une restauration réelle.
- [ ] Plan de Noam absent du dépôt public et de son historique (D81).
- [ ] Utilisateur `racine` sans sudo et sans accès aux dossiers de NOAM (DEP-12).
