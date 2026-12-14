# 0019 — Registre des runs partagé, API locale et worker de jobs

- Statut : Acceptée
- Date : 2026-12-14
- Exigences : décision D62 (périodes, compteur d'essais, verrou de la validation) ; ARCHITECTURE §6 et §7 ; STRATEGY_TEMPLATE §5.7 ; BACKLOG P1-13 et P1-14 ; complète les ADR 0005 et 0015

## Contexte

P1-14 demande une API qui lance des backtests, suit leur progression et enregistre les stratégies modifiées dans l'application. Le registre des runs (P1-13) et la passe C (P1-10, P1-11) n'existent pas encore : le moteur s'arrête à la passe B.

Trois règles doivent valoir pour la CLI comme pour l'API, et jamais seulement dans l'application :

- les hard rules (`config/hard_rules.yaml`) ;
- le verrou de la période de validation et son journal (D62, P1-07 et P1-08) ;
- le compteur d'essais par famille de stratégie (D62).

Décision du propriétaire du 2026-12-14 (option A) : un registre partagé dans `research/`, sous trois conditions :

1. réutiliser le verrou existant au lieu de le réécrire ;
2. un run incomplet n'affiche aucune métrique de gain et ne compte pas comme essai ;
3. la session moteur s'appuie sur ce registre en P1-13 au lieu de le recréer.

## Décision

1. **Registre partagé** : `noam/research/registry.py`, une table `runs` en SQLite (`DATA_ROOT/db/noam.sqlite`) et un dossier `DATA_ROOT/runs/<id>/`.
   - Le dossier contient `manifest.json` et `_strategy/strategy.yaml`, la copie du fichier exécuté.
   - Le préfixe `_` dispense la copie du contrôle « `meta.id` = nom du dossier ».
   - Le manifeste enregistre les éléments de reproductibilité : hash du contenu, famille, commit git, `data_quality_version`, paramètres et graine.
2. **Un seul point d'application des règles.**
   - `Registry.prepare` charge la stratégie avec `load_strategy`, qui vérifie les hard rules, puis appelle `check_run_period` (verrou D62) et contrôle le plafond `research.max_trials`.
   - `Registry.register` journalise un déverrouillage avec la fonction de `noam funnel` et `noam signals` (`_record_unlock`, `logs/validation_unlocks.jsonl`), avec la commande `api`.
   - Le worker recharge la copie du run (`Registry.reload`) et vérifie de nouveau son hash, les hard rules du jour et les périodes, sans journaliser une seconde fois.
3. **Ce qui compte comme essai.**
   - Seul un run `succeeded` qui a des résultats chiffrés (un `headline`) et qui touche la période de test incrémente le compteur de sa famille.
   - Un run qui s'arrête après les passes A et B a le statut **`partial`**. Il ne compte jamais, ne montre aucune métrique de gain et n'est pas refusé par `max_trials`. Une alerte le dit à la création.
   - Le statut `partial` est ajouté au contrat de l'application.
4. **Famille (D62).** La famille est le hash de la stratégie sans les valeurs de ses paramètres :
   - `meta` est retiré ;
   - chaque nombre, booléen et date devient un jeton, y compris les nombres écrits dans une expression (`ADR20 > 4`).

   Deux variantes qui ne diffèrent que par leurs seuils ou leurs périodes partagent donc la même famille et le même budget d'essais. `TODO(RULE?)` : une chaîne non numérique (liste de scans, type de déclencheur) est-elle une structure ou un paramètre ? Ici, c'est une structure.
5. **API locale** : `noam/api/`, FastAPI.
   - Elle écoute sur 127.0.0.1 seulement. Seules les origines locales sont acceptées pour les requêtes du navigateur (CORS). Pas d'authentification en P1.
   - Elle n'appelle `engine/`, `strategy/` et `data/` qu'à travers leurs fonctions publiques (et `_record_unlock`).
   - Les périodes envoyées par l'application ne servent qu'à borner le run. Le verrou se vérifie contre les périodes du fichier de la stratégie.
   - Codes de refus : 403 pour une période verrouillée, 409 pour un plafond d'essais atteint, une version périmée ou un fichier modifié entre-temps, 422 pour une stratégie ou des paramètres invalides.
6. **Jobs**.
   - Table `jobs` dans la même base SQLite. `noam worker` réclame les jobs un par un ; `noam serve` le lance avec l'API.
   - La progression (phases, compteurs, journal) est écrite dans la table, au plus toutes les 0,5 s. `WS /ws/jobs/{id}` la relit et envoie un message à chaque changement.
   - Annulation : immédiate si le job attend. S'il tourne, un drapeau est lu à la prochaine étape du moteur (chaque ligne de son journal).
   - Au démarrage, le worker passe en échec les jobs laissés « en cours » par un worker arrêté.
   - Pas de broker de messages.
7. **Enregistrement d'une stratégie.**
   - L'application renvoie le document JSON entier et le `content_hash` de la version qu'elle a modifiée.
   - Le serveur fusionne ce document dans le YAML analysé par ruamel.yaml (aller-retour) : les valeurs inchangées gardent leur nœud (guillemets, texte plié, commentaires) et une forme abrégée reste abrégée.
   - Les lignes que la modification ne touche pas sont recopiées du fichier d'origine octet pour octet : ruamel réécrit sinon les espaces dans `{ … }`.
   - La version passe à la mineure suivante si le contenu change et que `meta.version` n'a pas été modifiée.
   - Le résultat est validé (schéma et hard rules) avant de remplacer le fichier. S'il y a une erreur, rien n'est écrit.
   - `GET /strategies/{id}/file` renvoie ce même fichier.
8. **Client Dart.**
   - `noam openapi` exporte `app/openapi.json`. Les identifiants d'opération sont les noms des fonctions de route.
   - `tool/generate_api_client.dart` en tire `NoamApiClient` (une méthode par opération) et les énumérations du schéma.
   - Les modèles écrits à la main (`models.dart`) lisent le JSON.
   - Deux tests tiennent le contrat :
     - côté backend, les fixtures de l'application sont validées par les modèles Pydantic de l'API ;
     - côté app, le client généré est à jour et les énumérations de l'application sont celles du schéma.
   - `HttpNoamApi` implémente `NoamApi` ; `--dart-define=NOAM_API=fixtures` rétablit l'API factice.

## Conséquences

- P1-13 complète ce registre sans le recréer : passe C, `metrics.json`, `trades.json` et `equity.json` dans le dossier du run, un `headline` passé à `finish`, `noam backtest` et `noam runs`. Les écrans liront ces fichiers sans changement de l'API.
- Tant que la passe C manque, tous les runs lancés par l'API sont `partial`. Ils montrent leur entonnoir (passe A), aucun gain, et le compteur d'essais reste à zéro.
- Les écrans Marché, Titre et Données ne sont pas encore servis par l'API locale. Ils affichent « pas encore servi » au lieu de données d'illustration.
- Enregistrer depuis l'application modifie `strategies/<id>/strategy.yaml` dans le dépôt. L'historique des versions est celui de git. Chaque run garde de toute façon la copie qu'il a exécutée.

## Alternatives écartées

- **Compteur d'essais dans l'API seulement** : écarté, la CLI pourrait le contourner. C'est la condition 1 du propriétaire.
- **Compter un run des passes A et B qui touche le test** : écarté, il ne mesure aucun gain et brûlerait le budget sans information (condition 2, D62).
- **Celery ou Redis pour les jobs** : écarté en P1 (CLAUDE.md). SQLite suffit pour un utilisateur et un worker.
- **openapi-generator (JVM) ou swagger_parser (dio, retrofit, build_runner)** : écartés. Le premier produit beaucoup de code et des modèles à mapper vers ceux des écrans ; le second ajoute une chaîne de génération lourde. Le générateur maison fait moins de 250 lignes, il est déterministe, et la cohérence est vérifiée par les tests de contrat.
- **Réécrire le YAML depuis le JSON** : écarté, les commentaires du fichier (correspondance avec la SPEC, TODO) seraient perdus.
