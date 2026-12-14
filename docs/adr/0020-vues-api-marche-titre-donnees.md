# 0020 — Vues de l'API pour les écrans Marché, Titre, Données et Sensibilité

- Statut : Acceptée
- Date : 2026-12-14
- Exigences : ARCHITECTURE §7 ; BACKLOG P1-14 et P1-16 ; EXE-007 (journal explicable) ; D63 (corrections de données) ; D72 (famille déclarée) ; ADR 0009 (prix ajustés et facteur F), 0019 (API et worker)

## Contexte

Après l'ADR 0019, l'API servait les runs, les jobs et les stratégies. Les écrans Marché, Titre (graphique d'un instrument), Données et Sensibilité tournaient encore sur les fixtures.

Le propriétaire a demandé de les servir depuis l'API, en **lecture seule** sur les sorties du moteur :
- `funnel_log` et `sessions` de la passe A ;
- le magasin de features ;
- la base minute et ses corrections.

Contraintes :
- ne rien modifier dans `engine/`, `strategy/blocks/` ni `data/` : la session moteur y travaille en parallèle (P1-10) ;
- le disque de données est un disque USB que la session moteur lit en même temps : pas de balayage complet d'une table à chaque requête.

## Décision

1. **Trois modules de vues, dans `noam/api/`** : `market.py`, `instruments.py` et `data_status.py`.
   - Ils ne font qu'appeler le moteur et les lecteurs de `data/`.
   - Aucune décision n'est recalculée : comptes, éliminations et rangs sont ceux écrits par la passe A.
2. **Sortie de la passe A affichée.** Pour une stratégie (par défaut, la première de `strategies/` qui a une sortie), on prend le dossier `runs/funnel/<id>/<période>_<hash>/` dans cet ordre de préférence :
   - celui dont le hash correspond à la version actuelle ;
   - sinon le plus récent par date de fin, puis par période la plus longue.
   - Le champ `strategy_current` dit si la sortie vient d'une autre version ; l'écran Marché l'affiche.
   - Les critères (libellés, expressions) viennent du fichier actuel. Un critère présent dans le journal mais absent du fichier garde son identifiant, avec la note « absent de la version actuelle ».
3. **EXE-007 pour la liste ACTIONNABLE.**
   - Les critères de chaque titre sont réévalués par l'`Explainer` de `features/explain.py`, sur la ligne de D−1 et pour chaque morceau élémentaire avec ses opérandes.
   - Les données lues sont les lignes préparées du magasin nommé par le manifeste de la sortie (`features/<clé>/buckets` et `pct`), filtrées par instrument et par fenêtre de 420 jours.
   - Si ce magasin a disparu ou si l'évaluation échoue, seuls les verdicts du journal sont montrés.
   - Les colonnes de contexte EXT50, ADR20 et RS25 sont des indicateurs du langage, pas des règles. RS25 est en points de % (`STRATEGY_TEMPLATE`).
   - `base_sessions` et `base_depth_adr` restent nuls : ils dépendent des paramètres de la base de la stratégie. La valeur figure dans le contrôle CON-001.
4. **Régime.**
   - La passe A ne lit que la partie daily de la SA (ligne de D−1) : `size_multiplier` est nul à ce stade, puisque le multiplicateur se fixe minute par minute en passes B et C.
   - Prochain événement macro : `events/macro_calendar.csv`, veille bloquée par HR-03.
5. **Sensibilité, en comptes seulement.**
   - Les « quasi-retenus » sont les lignes du journal avec un seul critère en échec ou inconnu (`n_failed = 1`).
   - Pour chaque critère, on donne sa part de ces quasi-retenus et la médiane d'ACTIONNABLE par séance si on l'enlevait.
   - Cette médiane est bornée par la taille du classement et vaut zéro les séances où le régime bloque.
   - Aucune métrique de gain : ce n'est pas un essai (D62).
6. **Barres d'un titre.**
   - Daily : les lignes du magasin de features (rangées par instrument, environ 9 Mo par seau), sinon `base/daily_adj`.
     - `adjusted` : prix ajustés aux splits.
     - `session` (« Bruts, tels que cotés ») : prix ajustés divisés par F (la correction de plage D63 est déjà dans `daily_raw`).
     - Une séance qui contient une minute corrigée est marquée `corrected`.
   - Intraday :
     - par fenêtre (`from`, 5 séances en 5 min, 1 en 1 min, 20 au plus) ;
     - `session` : `read_clean_minute` (corrections appliquées, barres écartées retirées, barre corrigée marquée) ;
     - `adjusted` : divisé par le produit des splits validés postérieurs.
     - La barre de l'enchère de clôture est exclue.
   - Deux échelles seulement : une barre n'a qu'une valeur brute, celle de sa séance. L'option « brut avant correction » a été retirée (révision du 14/12) : la valeur reçue reste dans `corrections[]` de la fiche.
7. **État des données.**
   - Comptes tirés des pieds de page Parquet et des listings, jamais d'une lecture complète.
   - Les lignes de chaque partition minute sont gardées dans `DATA_ROOT/tmp/api/minute_footers.json` (régénérable, hors `raw/`) : un redémarrage ne relit que les partitions nouvelles.
   - L'intégrité affichée est le dernier rapport `logs/rapport_integrite_*.txt`.
   - `POST /data/verify` lance `noam data verify` sans `--full` (listing local, tailles, en-têtes gzip), une vérification à la fois.
8. **`GET /runs/compare?ids=`** :
   - renvoie les runs chiffrés dans l'ordre demandé, et met à part les autres avec la raison (partiel, introuvable) ;
   - donne les réglages et les chemins du YAML copié qui diffèrent, et le compteur d'essais de chaque famille.
   - Les courbes et les trades communs restent calculés dans l'application.

## Conséquences

- L'application sert tous ses écrans depuis l'API locale. `HttpNoamApi` ne lève plus `NotServedException`.
- Mesuré sur le vrai DATA_ROOT, cache disque froid, pendant que la session moteur lisait le disque :
  - séance du Marché : 3 à 5 s au premier appel, puis cache mémoire (32 séances) ;
  - fiche d'un titre : 1,3 s ;
  - barres daily : moins de 0,1 s ;
  - état des données : 6 s au premier appel, moins d'une seconde ensuite.
- Un changement de format de sortie de la passe A (colonnes de `funnel_log`, manifeste) se voit dans `tests/unit/api/test_views.py`, qui lance une vraie passe A sur le petit marché synthétique.
- Les fixtures de l'application restent validées par les modèles de l'API (`test_contract.py`). Les champs ajoutés par l'API sont facultatifs dans ces modèles.

## Alternatives écartées

- **Écrire des sorties dédiées à l'API dans la passe A** (valeurs des critères, présence par titre). C'est plus rapide à lire, mais il faut modifier `engine/`, aujourd'hui réservé à la session moteur. Cette option reste ouverte si les temps de réponse deviennent gênants.
- **Lire `daily_adj` et `universe` pour chaque titre.** Les partitions annuelles ne sont pas triées par instrument : 20 à 40 s par titre sur le disque USB.
- **Recalculer l'entonnoir d'une séance à la demande.** Cela duplique le moteur et risque de diverger de ce que le run a réellement décidé.
