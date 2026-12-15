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

## Version 0.7.1, fidèle au plan (D79 à D81, ADR 0030 et 0031)

Source primaire : le plan de trading de Noam, document privé hors du dépôt (`DATA_ROOT/docs/`, D81). La V2 (0.6.0, premier verdict, D78) est dans `strategies/_drafts/noam_breakout_long_v2/`.

| Règle | 0.7.1 | V2 |
|---|---|---|
| Scans 1M, 3M, 6M | top 5 %, sans la condition MOM top 10 % | top 10 % |
| Scan momentum TradingView | `tv_momentum` (hebdomadaire) | — |
| Titres repérés en séance hors watchlist | `live_rvol` : tout titre négociable qui passe les critères à D−1 | — |
| Impulsion, 20 séances avant la base : TEC-001, TEC-006, TEC-007 | obligatoires ; pivots confirmés avant la base | bonus ou absents |
| Base : CON-002, CON-003 | obligatoires ; moyenne de la base contre moyenne de l'impulsion | bonus ou absents |
| Pentes des MM, RS > MM50 montante | obligatoires | absents |
| Base CON-001 | 5 à 20 séances, amplitude ≤ 15 % | 5 à 25 séances, ≤ min(4 × ADR20, 35 %) |
| ENT-004 (VWAP) | retiré (facultatif) | filtre |
| TG-004, partiellement stoppé et perdant | stops au plus bas de J4 − 1 tick, jamais abaissés | stops conservés |
| 2R → stops au BE | sans limite de jour | J1 à J3 |
| Note de séance (SA) | watchlist des scans (Weekly et Power), parts neutres à 0,5 si elle est vide | liste ACTIONNABLE, note inconnue si elle est vide |
| TG-006 | remplacée par `opening_range_stop` sur `C < AVGC10` (stop logiciel) | `C < AVGC20`, sortie à l'Open suivant |
| Stops de même prix | un seul ordre (`merge_equal_stops`) | un ordre par tranche |

## Gestion des trades (P1-10, D71, D73)

Les lignes TG-004 et TG-006 décrivent la V2 ; la 0.7.1 les modifie comme ci-dessus.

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

## Portefeuille (P1-11, D75)

Passe C, ADR 0024.

| SPEC | YAML `noam_breakout_long` | Lecture retenue |
|---|---|---|
| MM-001 | `risk.sizing.base_pct: 1`, `research.initial_capital_usd: 28000` | capital de référence 28 000 USD (D76) ; sizing au prix limite ; R_monétaire = Σ q × (E − stop) au fill + coûts estimés du plan, figé au fill |
| Section 14, MM-002, MM-003 | `regime` (partie daily en passe A, note de séance en passe B, Holdings en passe C) | VIX = clôture de D−1 (écart avec le live : ADR 0024) ; un membre de la watchlist sans trade depuis l'ouverture compte « pas en hausse » ; note inconnue (entrées bloquées) si la watchlist est vide ou sans aucun prix (D75) |
| MM-004 | `risk.drawdown_ladder` activé, `shadow_trades: true`, `role: companion` (D77 : verdict en risque constant, profil défensif rapporté à côté) | taux 1 / 0,5 / 0,25 / 0,125 / 0,0625 % ; descente après 2 pertes de suite ou une dette ≥ 4 R ; remontée après 6 R et 3 gains au palier ; refus par budget ou coûts suivis à blanc, leur r compte (D76, ADR 0025) |
| MM-005 | `risk.sizing.cap_pct: 2.5`, `apply_regime_multiplier: true` | budget = equity × min(taux × SA, 2,5 %) ; risque + coûts estimés (commissions et slippage) ≤ budget |
| MM-006 | `risk.tranches` | trois stops si Q ≥ 3, sinon stop unique ; si le contrôle des coûts refuse trois stops : 2 puis 1 action sur stop unique |
| MM-007, EXE-004 | `execution.commission: ibkr_fixed`, `execution.max_cost_to_risk: 0.20` | IBKR Fixed (D76) : max(1 ; 0,005 × actions) par ordre, plafond 1 % de la valeur, ventes + SEC et FINRA TAF ; commissions prévues (entrée + un ordre par stop) ≤ 20 % de Σ q × (limite − stop) ; le slippage n'entre pas dans ce ratio (D75) |
| MM-008 | `risk.drawdown_ladder.neutral_band_R: 0.1` | r = PnL net / R_monétaire, compté à la clôture complète du trade ; r entre −0,1 et +0,1 = résultat nul (D76) |
| MM-009 | `risk.exceptional_permission.enabled: false` | codée avec les paramètres de la SPEC, désactivée (D12) |
| EXP-006 | `risk.portfolio_caps` | contrôlés avant chaque nouvel ordre ; risque agrégé depuis E : Σ q × max(0, E − stop), un trade libre compte 0 (D75) |
| EXE-004 (volume) | `execution.participation_max_pct: 1` | Q plafonnée à 1 % du volume de la minute du fill, reste annulé, tranches et coûts recalculés ; < 1 action : refus ; sorties non plafonnées, dépassements comptés (D75) |
| EXE-005 | `risk.priority: ["-QG_SCORE", "-MOM_RATING", "instrument_id"]` | ordre littéral ; ce n'est pas le rang `BONUS` de la passe A |
| HR-01, HR-02 | `config/hard_rules.yaml` | 2 trades risqués ouverts au plus, 3 nouvelles positions par séance ; un trade libre (tous les stops ≥ E) libère sa place |
| HR-03 | `config/hard_rules.yaml` | `events/macro_calendar.csv`, veille de l'événement (`eve_session`) ; calendrier absent : entrées bloquées |
| HR-04 | `config/hard_rules.yaml` | intervalle de 72 h depuis l'horodatage d'acceptation EDGAR ; une annonce déjà passée le matin ne bloque pas ; titre sans date connue marqué `earnings_unknown` (D52) |
| — | (moteur) | un seul trade par titre à la fois |
