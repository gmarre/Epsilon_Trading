# 0100 — Affichage des paliers, des trades à blanc et du résultat nul

- Statut : Acceptée
- Date : 2026-12-15
- Exigences : SPEC v1.1 r9 MM-001, MM-004, MM-008, EXE-004 ; décisions D19, D74 (numérotation), D76 ; complète les ADR 0019, 0020, 0024 et 0025

## Contexte

D76 change ce que l'écran Résultats doit montrer après la passe C (ADR 0024) :

- le capital de référence du verdict est de 28 000 USD ;
- les commissions suivent le plan IBKR Fixed ;
- un signal refusé seulement faute de budget au palier courant, ou par le contrôle des coûts, est suivi **à blanc** : sans capital, mais son résultat compte pour les paliers ;
- un résultat entre −0,1 et +0,1 R est **nul** : ni une perte, ni un gain.

Le moteur applique D76 (ADR 0025) : stratégie 0.5.0, `execution.commission.model: ibkr_fixed`, `research.initial_capital_usd: 28000`, trades à blanc dans `shadows.parquet`. L'API des résultats (ADR 0019) ne dit pourtant ni à quel palier est le compte, ni quels trades sont à blanc.

## Décision

1. **Deux champs facultatifs dans l'API**, avec une valeur par défaut. Les runs existants restent donc valides.
   - Trade : `shadow` (booléen, `false` par défaut). Un trade à blanc a `shares` = 0 et `pnl` = 0, et garde son `result_r`.
   - Point d'equity : `level` (`START | DD1 | DD2 | DD3 | DD4`, `null` par défaut), le palier à la clôture de la séance.

   Le registre des runs remplira ces champs à partir des sorties de la passe C : `ladder.parquet` et `shadows.parquet` (P1-12, P1-13). D'ici là, seules les fixtures les portent.
2. **Les trades à blanc ne sont pas des résultats.**
   - Ils sont exclus de `metrics`, `by_year` et `by_regime`.
   - L'écran Résultats les liste dans un panneau à part, chacun marqué « à blanc ».
   - La comparaison de runs les ignore. Un signal pris dans un run et suivi à blanc dans l'autre (coûts ×2, par exemple) apparaît donc comme propre au premier.
3. **Frise des paliers** sous la courbe d'equity :
   - une bande par période passée au même palier, sur le même axe des dates que l'equity et le drawdown ;
   - les trois graphiques ont la même largeur d'étiquettes, pour que les dates s'alignent ;
   - en légende, la part des séances passées à chaque palier.
4. **Résultat nul.** Un `result_r` compris entre −0,1 et +0,1 R s'affiche en couleur neutre, ni couleur de gain ni couleur de perte. Le diagnostic ne le compte pas parmi les pertes.
5. **Lancement.**
   - Le capital proposé est `research.initial_capital_usd`, soit 28 000 USD depuis la version 0.5.0 (D76). Si le fichier ne le donne pas, l'écran propose 28 000 USD.
   - L'équivalent en euros s'affiche au taux EUR/USD saisi (D19, affichage seulement). Le taux est gardé dans les réglages de l'interface.
   - Les coûts sont décrits à partir de `execution.commission` du fichier :
     - `ibkr_fixed` : « IBKR Fixed : 0,005 $/action, min. 1 $, max. 1 % », plus les frais SEC et FINRA sur les ventes ;
     - `per_order` : « 1,5 $/ordre ».

## Conséquences

- Les fixtures sont régénérées : capital de 28 000 USD, paliers simulés selon MM-004 avec D76, trades à blanc, sorties au BE. Ce sont des illustrations des règles, pas des sorties du moteur.
- L'écran décrit toujours les coûts du fichier lancé : une stratégie restée sur `per_order` garde son libellé.

## Alternatives écartées

- **Un endpoint à part pour les paliers** (`GET /runs/{id}/ladder`) : il ferait un appel de plus pour une valeur par séance que la courbe d'equity porte déjà.
- **Garder les trades à blanc dans la liste principale, marqués** : ils fausseraient la lecture des résultats et le compte des trades.
- **Un libellé de coûts fixé dans l'application** : il serait faux pour une stratégie restée sur `per_order` ou qui change un paramètre d'IBKR Fixed.
