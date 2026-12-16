# breakout_lab — laboratoire breakout

Famille `breakout_lab`, ouverte par la décision D83 (plan : [docs/PLAN_V2.md](../../docs/PLAN_V2.md), définitions : [ADR 0032](../../docs/adr/0032-jeu-de-donnees-du-laboratoire.md)).

## Hypothèse

Après une impulsion, un titre en forte tendance et en tête du momentum dont le cours se resserre dans un canal étroit (à plat, en drapeau ou en triangle), pendant que le volume baisse, prolonge sa hausse quand il casse la résistance récente en séance avec du volume.

**Pourquoi cela peut marcher** : pendant le resserrement, les vendeurs s'épuisent sans faire baisser le cours. La cassure avec du volume signale le retour des acheteurs, et le plus bas du jour donne un stop proche de l'entrée, donc un risque petit face à la hausse visée.

**Ce qui la réfuterait** : sur l'entraînement, aucune mesure de la consolidation ne sépare les bons trades des mauvais de façon stable d'une année à l'autre et d'un régime à l'autre, ou l'entrée ne fait pas mieux qu'une entrée au hasard sur les mêmes titres (D64, D67).

## Ce qui vient de Noam, ce qui change

| Gardé | Revu |
|---|---|
| Univers, tendance et momentum de la V2 | Détection de la consolidation : apprise sur l'entraînement |
| Entrée : RVOL (ENT-002), cassure de l'opening range de 5 min au-dessus du pivot, distance au stop (ENT-003), stop au plus bas du jour, 3 stops | Pivot : plus haut des 3 ou 5 dernières séances (mèches ou corps), de la base, ou droite de résistance sur les corps (D84, ADR 0033) |
| Gestion (D71 à D81), coûts IBKR Fixed, hard rules | |

## État

- **0.2.0** : pivots sur les corps (`pivot_body3`, `pivot_body5`, D84). L'entonnoir, l'entrée et la gestion ne changent pas.
- **0.1.0** : pas encore une stratégie à juger. Aucun critère de consolidation n'est écrit, et le pivot du YAML (`pivot5`) est provisoire. Le fichier sert à construire le jeu de données (`noam lab dataset`).

## Essais

- Au plus **10 essais** (D83), comptés à part de `noam_breakout_long`.
- Périodes D62 : entraînement 2018–2022 (libre), test 2023–2024 (joué une seule fois, sur la version retenue), validation 2025–2026 (verrouillée).
- Essais utilisés : 0.
