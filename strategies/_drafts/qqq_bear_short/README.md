# Fiche stratégie — QQQ, short en régime baissier (brouillon)

Statut : **brouillon, non chargé dans l'application** (décision D32). Cette fiche sert plus tard (P2) à valider le support du short dans le moteur, le format et l'interface.

## Idée

Quand le marché se dégrade au point de rendre les longs de NOAM peu intéressants, on ne reste pas forcément les bras croisés. On peut chercher à profiter de la baisse du Nasdaq avec une stratégie simple, mono-ticker et daily, qui ne se déclenche que dans ces phases.

## Hypothèse (à tester, pas un fait)

En régime baissier confirmé (indices sous leur moyenne mobile de court terme, volatilité élevée), le momentum baissier du Nasdaq-100 persiste sur quelques jours à quelques semaines. La cassure du plus bas de la veille, dans ce contexte, a une espérance positive nette de coûts et d'emprunt.

## Règles proposées

| Partie | Règle |
|---|---|
| Univers | QQQ uniquement (mono-ticker) |
| Activation (régime, à D−1) | QQQ clôture sous sa SMA20 **et** SMA20 < SMA50 **et** au moins une condition parmi : VIX > 20, moins de 2 indices sur 3 (SPY, QQQ, IWM) au-dessus de leur SMA20 |
| Entrée | Vente à découvert sur cassure du plus bas de la veille, après les 5 premières minutes et au plus tard 30 min avant la clôture |
| Stop initial | Au-dessus du plus haut des 5 dernières séances (+1 tick). Trade ignoré si la distance dépasse 2,5 ATR14 |
| Taille | 0,5 % de l'equity risqué par trade, sans multiplicateur de régime (logique inverse des longs) |
| Gestion | Vente de 30 % du restant à 2R ; stop à BE ensuite ; trailing à 2 ATR14 au-dessus du plus bas depuis l'entrée |
| Sorties | Clôture QQQ au-dessus de sa SMA20 → rachat à l'ouverture suivante ; sortie temporelle après 20 séances |
| Coûts | 1,5 USD par ordre, slippage du palier > 100 M$ (5 pb), frais d'emprunt 0,5 %/an (paramètre) |

## Interactions avec les hard rules

- HR-01 : un short dont le stop est au-dessus du prix d'entrée est « risky » et occupe un des 2 slots, partagés avec les longs.
- HR-03 : la veille d'un événement macro, pas d'entrée.
- HR-04 et HR-05 : non applicables (ETF, pas d'earnings).

## Limites connues

- **Peu de trades.** Les phases baissières sont rares (fin 2018, début 2020, 2022, quelques épisodes en 2025) : quelques dizaines de trades sur 10 ans au mieux. Le résultat sera statistiquement fragile. L'intérêt premier est de valider la mécanique du short.
- **Rebonds violents.** Les marchés baissiers ont des rallyes de fin de baisse très rapides : risque de gaps contre la position.
- **Exécution réelle.** Comme client particulier européen, IBKR bloque l'ouverture de positions sur les ETF US sans document KID (QQQ inclus, à l'achat comme à la vente). Le backtest se fait sur les données de QQQ ; l'exécution réelle passerait par le CFD QQQ d'IBKR ou le micro-future Nasdaq-100 (MNQ), à vérifier sur le compte.

## Variantes à étudier plus tard

1. Entrée à l'ouverture suivant l'activation plutôt que sur cassure.
2. Short d'actions individuelles faibles (miroir de NOAM : bas de classement RS, sous MM50 et MM200, cassure d'un support) — plus de trades, mais emprunt et squeezes plus difficiles à modéliser.
3. Simple couverture : réduire l'exposition longue plutôt que shorter.
