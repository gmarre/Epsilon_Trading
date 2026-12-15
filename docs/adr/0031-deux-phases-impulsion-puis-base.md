# 0031 — Deux phases, impulsion puis base (0.7.1)

- Statut : Acceptée (deux lectures à confirmer par le propriétaire, marquées TODO(RULE?))
- Date : 2026-12-15
- Exigences : SPEC v1.1 TEC-001, TEC-006, TEC-007, CON-001 à CON-003, TG-002, section 14 ; décision D81 ; complète l'ADR 0030

## Contexte

La 0.7.0 ne donne que 2 trades en 5 ans : les critères de tendance et de consolidation étaient jugés sur les mêmes séances. D81 sépare deux phases : l'impulsion (les 20 séances avant la base), puis la base.

## Décision

### Langage d'expressions

- `base_before(x, min, max, amplitude[, …])` : valeur de `x` à la dernière séance avant la base. `x` n'est donc calculé que sur les séances antérieures à la base.
- `base_mean(x, min, max, amplitude[, …])` : moyenne de `x` sur toutes les séances de la base.
- Les deux utilisent la même base que `base_len` (la plus longue admissible) et sont inconnues sans base. Un titre sans base est déjà refusé par CON-001.

### Entonnoir

- **Impulsion** : TEC-006 (au moins une bougie haussière sur les 20 séances), TEC-007 (inchangé) et TEC-001 (`rising_pivots(2, 2, 60)` lu à la veille de la base : les pivots sont confirmés avant elle).
- **Base** : CON-001 de V0 ; CON-002 et CON-003 comparent la moyenne de toute la base à celle des 20 séances d'impulsion.
- SC-W01 à W03 sans la condition MOM top 10 %.

### Gestion

- La règle « 2R → tous les stops au BE » n'a plus de limite à J3. Un trade déjà free n'est pas modifié. La règle 1R garde sa limite.

### Note de séance

- `regime.note_watchlist: scans` : la watchlist est formée des candidats des scans de la séance (Weekly, maintien compris, et Power), sans Gap ni `live_rvol`. Le défaut `actionable` garde le comportement de la V2.
- `regime.empty_watchlist: neutral` : sans aucun membre, la part de la watchlist et celle du Top10 valent 0,5. Une watchlist dont aucun membre n'a de prix reste inconnue et bloque l'entrée : c'est une panne de données (D75).
- Les barres minute des membres ne sont lues que pour les séances qui ont au moins un ACTIONNABLE.

## Conséquences

- Les passes B et C et le mode de référence lisent la même watchlist (`pass_b.NoteWatchlist`).
- La 0.7.0 reste dans l'historique git. Elle n'a pas de brouillon.

## Questions ouvertes (TODO(RULE?))

1. **TEC-001** : les pivots sont cherchés sur les 60 séances avant la base (`structure_window` de la SPEC). Faut-il les limiter aux 20 séances de l'impulsion ?
2. **CON-002 et CON-003** : la moyenne porte sur toute la base. La SPEC disait « les cinq dernières séances ».

## Alternatives écartées

- Fenêtres fixes décalées (`ref(x, 20)`) : la base dure de 5 à 20 séances, un décalage fixe mélangerait les deux phases.
