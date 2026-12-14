# 0023 — Contrat de l'API du diagnostic d'un run

- Statut : Acceptée (D74)
- Date : 2026-12-14
- Exigences : BACKLOG P1-18 ; D62 (périodes, essais), D65 (diagnostic et garde-fous), D70 (règles d'entrée mesurées par les trades fantômes), D72 (famille déclarée), D74 (catalogue des conditions écrit à l'avance) ; ADR 0019 (API et worker)

## Contexte

L'écran Diagnostic (maquette `docs/design/Diagnostic.dc.html`) arrive avant ses calculs : ceux-ci dépendent du premier verdict (P1-17) et des sorties des passes B et C. Le propriétaire a demandé l'écran **sur fixtures seulement**, avec un contrat d'API proposé, sans coder les calculs du backend.

D65 fixe le fond :
- analyse sur l'entraînement seulement ;
- une condition n'est proposée que si elle porte sur au moins 30 trades, garde le même signe au moins 4 années sur 5 et a une explication de trading écrite ;
- une seule condition par proposition ;
- nombre de conditions testées affiché avec le nombre attendu par hasard ;
- toute proposition devient une variante jouée sur le test et comptée comme un essai ;
- les hard rules sont mesurées, jamais assouplies.

## Décision

1. **Deux endpoints**, décrits en détail dans `app/assets/fixtures/README.md` :
   - `GET /runs/{id}/diagnostic` : pertes par type de sortie, MAE et MFE de chaque trade, conditions à l'entrée, trades fantômes, voisinage, propositions, essais de la famille ;
   - `POST /runs/{id}/diagnostic/variants` : lance les propositions choisies.
2. **Entraînement seulement.** Le backend lit la partie entraînement du run. La réponse donne la période analysée ; l'écran l'affiche en tête.
3. **Le backend décide des garde-fous, l'app les explique.**
   - Chaque condition et chaque groupe de fantômes porte `refused[]` (`min_trades`, `same_sign_years`, `explanation`, `hard_rule`) et un `proposal_id` nul dès qu'un garde-fou manque.
   - L'app n'affiche un bouton « Proposer » que si `proposal_id` est donné, et écrit sinon le motif avec les valeurs (« Instable : même signe 3 années sur 5 »).
   - `tested`, `permutations`, `alpha` et `expected_by_chance` sont affichés en tête de la section des conditions.
4. **Explication de trading écrite à l'avance (validé par D74).**
   - Les conditions testées viennent d'un catalogue fermé, chacune avec son explication. Le nombre de conditions testées est ainsi connu avant de regarder les résultats ; une condition sans explication n'est pas proposée.
   - Le catalogue est **versionné**. Y ajouter une condition crée une nouvelle version, qui augmente le nombre de conditions testées (`tested`) des diagnostics faits avec elle.
   - La réponse donne la version utilisée (`conditions.catalog_version`) et l'écran l'affiche avec `tested`.
5. **Une proposition = une seule modification** (`change` : `path`, `from`, `to`).
   - Plusieurs propositions choisies donnent plusieurs variantes, jamais une combinaison.
   - Une même modification peut venir de plusieurs sections (`sources[]`) : elle reste une seule proposition.
6. **Variantes.**
   - Chaque proposition devient une stratégie de la **même famille** (D72) sous un nouvel identifiant, avec un README qui cite le run et la proposition.
   - Elle part en run sur le test, compté comme un essai.
   - Le lancement est refusé en bloc (409) s'il dépasse `max_trials`.
   - L'écran montre les essais avant et après et demande confirmation.
7. **Voisinage.**
   - Une grille par paire de paramètres de `research.tunable`, une grille à un axe s'il n'y en a qu'un, rien s'il n'y en a aucun.
   - Seules les cases à un cran du réglage actuel, sur un seul paramètre, peuvent porter une proposition.
   - L'écran donne l'écart d'espérance et de trades à un cran, sans seuil de « plateau ».
8. **Avant P1-18 côté backend :**
   - `HttpNoamApi` répond « pas encore servi » sans appeler le réseau ;
   - l'API factice sert `runs/125.diagnostic.json`, généré à partir des trades du run 125, et simule les jobs des variantes.

## Conséquences

- L'écran est testable dès maintenant, sans résultat réel ni calcul du backend.
- Le backend devra :
  - écrire les modèles Pydantic de ce contrat ;
  - ajouter la fixture au test de contrat ;
  - régénérer `openapi.json` et le client Dart ;
  - définir les types de perte à partir des motifs de sortie (P1-10) ;
  - écrire la première version du catalogue des conditions.
- Le contrat est accepté (D74). S'il doit changer quand les calculs existeront, le changement passera par une nouvelle ADR.

## Alternatives écartées

- **L'app calcule les garde-fous** à partir des chiffres : deux implémentations du même filtre, avec un risque d'écart. Le backend reste la seule source ; l'app ne fait que formuler.
- **Une variante comme nouvelle version de la même stratégie** : elle remplacerait la stratégie de base au lieu de tourner à côté d'elle, et l'historique des runs de la base se mélangerait à celui des variantes.
- **Combiner plusieurs propositions en une variante** : interdit par D65.
- **Explication saisie dans l'écran au moment de proposer** : elle viendrait après avoir vu les chiffres, ce que le garde-fou cherche justement à éviter (écartée par D74).
