# Décisions d'architecture (ADR)

Une ADR consigne une décision technique structurante : contexte, décision, conséquences. Une ADR acceptée n'est pas réécrite : on en crée une nouvelle qui la remplace (statut « Remplacée par NNNN »).

Format des fichiers : `NNNN-titre-en-kebab-case.md`.

Numérotation : une seule suite depuis le 23/12 (D92), à partir du prochain numéro libre, **0110**. Jusque-là (D74), la session moteur tenait la suite principale (0001 à 0036) et la session app prenait les numéros à partir de 0100 (0100 à 0107).

| ADR | Sujet | Statut |
|---|---|---|
| [0001](0001-monorepo-uv-python-flutter.md) | Monorepo, `uv`, Python 3.12, Flutter | Acceptée |
| [0002](0002-parquet-duckdb-polars-sqlite.md) | Parquet + DuckDB + Polars ; SQLite pour les métadonnées | Acceptée |
| [0003](0003-moteur-trois-passes.md) | Moteur en trois passes et mode de référence événementiel | Acceptée |
| [0004](0004-strategies-yaml-expressions-blocs.md) | Stratégies en YAML + langage d'expressions TC2000-like + blocs Python | Acceptée |
| [0005](0005-hard-rules-globales.md) | Hard rules globales, durcissables mais jamais assouplissables | Acceptée |
| [0006](0006-prix-bruts-et-ajustes.md) | Prix bruts pour l'exécution, ajustés pour les indicateurs | Acceptée |
| [0007](0007-base-minute-seance-normale-et-daily.md) | Base minute en séance normale, source du daily, deux volumes | Acceptée |
| [0008](0008-identite-instruments-et-univers-pit.md) | Identité des instruments (`instrument_id`) et univers point-in-time | Acceptée |
| [0009](0009-ajustement-des-splits-a-l-echelle-du-jour.md) | Ajustement des splits à l'échelle du jour t | Acceptée |
| [0010](0010-earnings-edgar-moment-de-l-annonce.md) | Earnings depuis EDGAR : date et moment de l'annonce | Acceptée |
| [0011](0011-calendrier-macro-programme.md) | Calendrier macro : événements programmés, source sur chaque ligne | Acceptée |
| [0012](0012-dates-de-resultats-des-6-k.md) | Dates de résultats des émetteurs étrangers (6-K) | Acceptée |
| [0013](0013-magasin-de-features-et-langage-d-expressions.md) | Magasin de features et compilation du langage d'expressions | Acceptée |
| [0014](0014-qualite-des-donnees-minute-et-daily.md) | Qualité des données : bad ticks minute, plage daily, incidents (D63) | Acceptée |
| [0015](0015-passe-a-entonnoir-depuis-le-yaml.md) | Passe A : l'entonnoir exécuté depuis le YAML | Acceptée |
| [0016](0016-passe-b-signaux-d-entree.md) | Passe B, partie 1 : les signaux d'entrée intraday | Acceptée |
| [0017](0017-capitalisation-point-in-time.md) | Capitalisation point-in-time et motifs de refus des filtres d'entrée | Acceptée |
| [0018](0018-graphiques-syncfusion.md) | Graphiques de l'application : Syncfusion plutôt que Lightweight Charts | Acceptée |
| [0019](0019-registre-des-runs-api-et-worker.md) | Registre des runs partagé, API locale et worker de jobs | Acceptée |
| [0020](0020-vues-api-marche-titre-donnees.md) | Vues de l'API pour les écrans Marché, Titre, Données et Sensibilité | Acceptée (point 6 modifié par 0022) |
| [0021](0021-passe-b-chemins-des-trades.md) | Passe B, partie 2 : les chemins des trades | Acceptée |
| [0022](0022-deux-echelles-de-prix-d-un-titre.md) | Deux échelles de prix pour les barres d'un titre | Acceptée |
| [0023](0023-contrat-du-diagnostic-d-un-run.md) | Contrat de l'API du diagnostic d'un run | Acceptée |
| [0024](0024-passe-c-portefeuille.md) | Passe C : le portefeuille | Acceptée (commissions et paliers complétés par 0025) |
| [0025](0025-commissions-ibkr-et-trades-a-blanc.md) | Commissions IBKR Fixed, trades à blanc et résultat nul | Acceptée |
| [0026](0026-profil-de-reference-risque-constant.md) | Profil de référence en risque constant, profil défensif à côté | Acceptée |
| [0027](0027-mode-de-reference-et-equivalence.md) | Mode de référence minute par minute et équivalence avec les passes B + C | Acceptée |
| [0028](0028-backtest-metriques-et-registre.md) | `noam backtest`, métriques du run et contrôle de version | Acceptée (stress des coûts ajouté par 0029) |
| [0029](0029-verdict-stress-des-couts-et-entree-au-hasard.md) | Verdict : stress des coûts, entrée au hasard et lecture des dix critères | Acceptée |
| [0030](0030-version-fidele-au-plan-de-noam.md) | Version fidèle au plan de Noam (0.7.0) : critères obligatoires, stop suiveur MM10, stops fusionnés | Acceptée (questions tranchées par D81, voir 0031) |
| [0031](0031-deux-phases-impulsion-puis-base.md) | Deux phases, impulsion puis base (0.7.1) ; note de séance sur la watchlist des scans | Acceptée (deux lectures à confirmer) |
| [0032](0032-jeu-de-donnees-du-laboratoire.md) | Jeu de données du laboratoire breakout | Acceptée |
| [0033](0033-droite-de-resistance-sur-les-corps.md) | Droite de résistance sur les corps, traits du propriétaire (D84) | Acceptée, v0 provisoire (D85) |
| [0034](0034-donnees-et-reglages-portables-windows-linux.md) | Données et réglages portables entre Windows et Linux (DEP-01) | Acceptée |
| [0035](0035-exploration-des-mesures-phase-2.md) | Exploration des mesures, phase 2 du plan v2 : déciles, bonnes mesures contre le hasard (D65, D83) | Proposée |
| [0036](0036-deploiement-vps-linux-et-stockage-objet.md) | Déploiement sur un VPS Linux et stockage objet ; une seule commande lourde à la fois | Acceptée (D89) |
| [0100](0100-affichage-des-paliers-et-des-trades-a-blanc.md) | Affichage des paliers, des trades à blanc et du résultat nul | Acceptée |
| [0101](0101-deux-profils-par-run-dans-l-api-et-les-ecrans.md) | Deux profils par run dans l'API et les écrans | Acceptée |
| [0102](0102-ecran-du-verdict.md) | Écran du verdict | Acceptée |
| [0103](0103-rejeu-d-un-trade-et-regime-dans-le-temps.md) | Rejeu d'un trade en bougies et régime dans le temps | Proposée |
| [0104](0104-laboratoire-dans-l-application.md) | Le laboratoire dans l'application | Acceptée |
| [0105](0105-revue-des-setups-enrichie.md) | Revue des setups : trait, étiquettes rapides, commentaire, jours voisins, aveugle prouvé par le serveur (D84, D85) | Acceptée |
| [0106](0106-revue-en-rejeu-a-deux-niveaux.md) | Revue en rejeu à deux niveaux : l'écran, et le contrat suivi en attendant celui du moteur (D88) | Proposée |
| [0107](0107-rejeu-contrat-du-moteur.md) | Revue en rejeu : le contrat du moteur (tirage, révélations, marques, décisions) ; traits typés avec historique (D88, D90) | Proposée |
| [0108](0108-inventaire-des-cassures.md) | Inventaire des cassures de consolidation (trois définitions en ADR, contre-exemples) et confirmation à l'aveugle (D90, D91) | Proposée |
| [0109](0109-plan-d-analyse-des-cassures.md) | Plan d'analyse après les revues : accord sur la cassure, cibles, mesures stables, hypothèse du SA, essais (D88, D90, D91) | Proposée |

## Modèle

```markdown
# NNNN — Titre

- Statut : Proposée | Acceptée | Remplacée par NNNN
- Date : AAAA-MM-JJ

## Contexte
## Décision
## Conséquences
## Alternatives écartées
```
