# 0025 — Commissions IBKR Fixed, trades à blanc et résultat nul

- Statut : Acceptée
- Date : 2026-12-15
- Exigences : SPEC v1.1 r9 MM-001, MM-004, MM-007, MM-008, EXE-004, cas V20 et V32 ; décision D76 (remplace la commission de D21) ; complète l'ADR 0024

## Contexte

La première passe C sur l'entraînement 2018–2022 a pris 5 trades à 10 000 $ et 15 à 50 000 $. Deux causes, mesurées sans regarder aucun gain :

- Avec 1,5 $ par ordre, le contrôle des coûts EXE-004 refusait presque tous les signaux des petits budgets.
- Les paliers défensifs descendaient vite, car une sortie au BE comptait comme une perte à cause des coûts. Ils ne remontaient plus jamais : au palier profond, le budget ne passait plus le contrôle des coûts, aucun trade n'était pris, et sans trade MM-004 ne permet pas de remonter.

Le propriétaire a tranché dans D76 et la SPEC r9.

## Décision

1. **Capital de référence** : 28 000 USD (≈ 25 000 €) par défaut dans `research.initial_capital_usd`. 10 000 et 50 000 USD sont rapportés pour information.
2. **Commission IBKR Fixed** (`execution.commission.model: ibkr_fixed`, `config/costs.yaml`).
   - Par ordre exécuté : max(1,00 ; 0,005 × actions), plafonné à 1 % de la valeur de l'ordre.
   - Une vente ajoute les frais SEC (0,0000206 × valeur) et FINRA TAF (0,000195 × actions).
   - Le modèle `per_order` (D21, 1,5 USD) reste disponible.
   - Le bloc `strategy/blocks/sizing.py` porte la fonction pure `Commission.order(actions, prix, sell)`.
   - Les actions et la valeur sont réelles : quantité à l'échelle de J1 × `scale`, et prix d'exécution / `scale`.
   - Lecture retenue : aucun arrondi au cent, et aucun plafond pour la FINRA TAF. D76 n'en donne pas.
3. **Contrôle des 20 %** (EXE-004). Il porte sur la commission prévue de chaque ordre : l'entrée au prix limite, et une vente par stop non vide au prix de son stop, frais SEC et FINRA compris. Le slippage reste hors du ratio (D75).
4. **Trades à blanc** (MM-004, `drawdown_ladder.shadow_trades`). Un signal est suivi à blanc quand :
   - il a passé tous les contrôles (titre, HR-01 à HR-04, régime) ;
   - la passe C le refuse pour `budget` ou `cost_gate` ;
   - une action sur le stop final respecterait la participation, les espèces, les plafonds d'exposition et le risque agrégé (`sizing.exposure_ok`).

   Le trade à blanc suit son chemin à trois stops avec une quantité notionnelle de 3 000 actions, pour que l'arrondi des ventes partielles soit négligeable. Il paie le slippage de sortie, sans commission. Son résultat vaut r = (produit des ventes − Q × E) / Σ q × (E − stop).

   Son r alimente les compteurs des paliers. Il ne touche jamais :
   - aux espèces ni à l'equity ;
   - à HR-01 ni à HR-02 ;
   - à l'exposition ;
   - à MM-009.

   Un seul trade à blanc par titre à la fois. Les refus par hard rule, faute de place ou par exposition ne sont pas suivis. La sortie est `shadows.parquet`, et la décision porte `shadow = true`.
5. **Résultat nul** (MM-008, `drawdown_ladder.neutral_band_R: 0.1`).
   - Un r entre −0,1 et +0,1 compte comme résultat nul : il remet à zéro les pertes consécutives, n'est pas un gain au palier et casse la série gagnante de MM-009.
   - La dette de pertes et le cumul de récupération utilisent r tel quel.
6. **Profil REPLI_STOP_FINAL** (MM-007, `risk.tranches.cost_fallback: final_stop`).
   - Quand le montage à trois stops échoue au contrôle des coûts, toute la quantité passe sur le stop final, au lieu d'une ou deux actions.
   - Ce profil est distinct et n'est mesuré que pour information. Le YAML de Noam garde la valeur par défaut, `one_or_two_shares`.
7. **Comptes de la passe C.** `stats.md` ajoute les séances passées à chaque palier, les changements de palier (dont ceux qui suivent un trade à blanc) et les trades à blanc par palier et par année.

## Conséquences

- Le YAML de Noam passe en 0.5.0 : son hash change et la passe B doit être relancée.
- Les cas V20 et V32 de la SPEC r9 citent encore 1,5 USD par ordre. Les tests golden donnent les valeurs IBKR et rappellent les anciennes.
- Les paliers profonds ne sont plus des impasses. Un trade à blanc gagnant peut faire remonter un palier sans exposer de capital.
- La passe C ne dépend toujours que des sorties de la passe B : changer le modèle de commission ne demande aucune relecture des barres minute.

## Alternatives écartées

- **Dimensionner le trade à blanc sur le budget du palier START** : le résultat dépendrait du capital, ce que D76 exclut (« aucun capital »).
- **Compter les trades à blanc dans MM-009** : une permission exceptionnelle ne doit naître que de vrais gains, et MM-009 est de toute façon désactivée.
- **Arrondir chaque commission au cent** : ni D76 ni la SPEC ne le demandent. L'écart est inférieur au cent par ordre.
