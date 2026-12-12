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
