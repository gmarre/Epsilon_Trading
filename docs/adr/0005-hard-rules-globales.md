# 0005 — Hard rules globales, durcissables mais jamais assouplissables

- Statut : Acceptée
- Date : 2026-12-12

## Contexte

Plusieurs stratégies pourront tourner sur un même compte. Les limites de risque du compte (décision D25) ne doivent dépendre ni d'une stratégie, ni d'un oubli dans un fichier YAML, et doivent s'appliquer de la même façon en backtest et en live.

## Décision

- Les règles globales du compte vivent dans `config/hard_rules.yaml`, chargé et validé par **toute** exécution.
- Chaque règle est un objet (`id`, `enabled`, paramètres) avec une fonction pure `check(intent, account_state, market_state) -> RuleResult`, dans `guards/`.
- Elles sont vérifiées **avant chaque entrée**, en backtest comme en live.
- Une stratégie peut ajouter des règles plus strictes dans `account_rules` ; le validateur **refuse** toute valeur plus permissive que la règle globale.
- L'état de risque (paliers START/DD1–DD4, dette de pertes, séries) est une machine à états déterministe dans `guards/drawdown.py`.

## Conséquences

- Une stratégie mal écrite ne peut pas dépasser les limites du compte.
- Chaque refus est journalisé avec son motif (journal des décisions).
- Le même code de garde-fous sert au backtest et au live.

## Alternatives écartées

- **Limites de risque dans chaque stratégie** : risque d'oubli ou d'incohérence entre stratégies d'un même compte.
