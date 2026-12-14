# Règles de Noam — référence métier de la stratégie `noam_breakout_long`

La référence complète des règles de Noam est la **SPEC v1.1** : `reference/Specification_Trading_Automatise_v1_1.md` (83 exigences, cas V01 à V32). Elle intègre toutes les décisions du propriétaire jusqu'au 12/12/2026 (DEC 01 à DEC 06, D07 à D37).

Correspondance avec l'application :

| SPEC v1.1 | Où ça vit dans l'application |
|---|---|
| HR-01 à HR-05 (EXP-001 à EXP-005) | `config/hard_rules.yaml` (global au compte) |
| MAR-001, MAR-002 | `universe` de la stratégie |
| Section 14 (SA), MM-002, MM-003 | `regime: { type: noam_situational_awareness }` |
| SCN-001 à SCN-007, MOM-005, CON-004 | `funnel` (étage `union` des scans, puis filtres) |
| TEC, CON, MOM-001 à MOM-004 | `funnel` (étage `filter`, avec `bonus`) |
| ENT-001 à ENT-008 | `entry` |
| MM-001, MM-004 à MM-009, EXP-006 | `risk` |
| TG-001 à TG-010 | `management` |
| EXE-003, EXE-004 | `execution` |
| EXE-008 | `research` |

Ordre de priorité en cas de conflit : journal des décisions > SPEC v1.1 > tout autre document. Une règle absente ou ambiguë n'est jamais inventée : la coder en paramètre, marquer `# TODO(RULE?)` et la signaler.

La section 20 de la SPEC liste les rares points appliqués par défaut en attente de confirmation.

## Gestion des trades (P1-10, D71, D73)

| SPEC | YAML `noam_breakout_long` | Lecture retenue |
|---|---|---|
| MM-006 | `risk.tranches: { stops: [1/3, 2/3, 1], min_qty_for_tranches: 3 }` | stops E − D/3, E − 2D/3, E − D ; stop final unique sous 3 actions (chemin `single`) |
| TG-001 | (moteur) | E = fill + slippage ×1 ; R_prix = E − stop initial ; BE = E |
| TG-002 | `move_stops_to_be` à 1R (`tranches: [1, 2]`, `by_design`, montage `tranches`) et à 2R, `to_day: 3` | à 1R, les stops encore actifs des tranches 1 et 2 par construction au BE ; le stop final reste jusqu'à 2R (D73) ; stop unique : rien à 1R, BE à 2R ; J1 à J3 seulement (D71) ; 1R ou 2R atteint plus tard : marques `late_1r` / `late_2r` |
| TG-003 | `partial_at_R` 3R, 30 %, `once`, `through_ticks: 1` | limite posée à l'avance, exécutée si le High dépasse 3R d'un tick, à l'Open si la minute ouvre au-dessus (D71) |
| TG-004 | `review_on_day` J4, `at_minute: 5` | décision sur la clôture de 09:34, actions à l'Open de 09:35 ; jamais stoppé et < 3R : 30 % puis stops au BE (au-dessus du prix : sortie de tout, « J4 temps ») ; partiellement stoppé et perdant : rien ; partiellement stoppé et ≥ BE : stops restants au BE (D71) |
| TG-005 | `partial_at_extension` [8, 9, 10, 11], 30 %, `from_day: 4` | EXT50 (DEC 01) sur AVGC50 et ATR14 de D−1, même exécution que 3R ; paliers consommés une fois |
| TG-006 | `exit_on_close_condition: C < AVGC20`, `next_open`, `from_day: 4` | à partir de J4, clôture sous la SMA20 : tout le détenu à l'Open suivant, stops conservés jusque-là (D71) |
| EXP-005 (HR-05) | `config/hard_rules.yaml` | revue à 15:45 (12:45) sur la clôture de 15:44 contre 3 × ADR20 de D−1, sortie au marché à l'Open de 15:45 ; dates approchées : annonce 7 jours avant le dépôt ; 6-K avancées d'une séance (D71) |
