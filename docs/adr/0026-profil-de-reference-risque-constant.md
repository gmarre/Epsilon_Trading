# 0026 — Profil de référence en risque constant, profil défensif à côté

- Statut : Acceptée
- Date : 2026-12-15
- Exigences : SPEC v1.1 r9 MM-004, EXE-008 ; décisions D64 et D77 ; complète les ADR 0024 et 0025

## Contexte

Après D76, la passe C sur l'entraînement 2018–2022 prend 8 trades à 28 000 $ avec les paliers défensifs, et 236 en risque constant. Le profil défensif passe 93 % des séances en DD4 : il ne permet pas de juger la stratégie, et la condition de D64 (plus de 100 trades sur l'entraînement) n'y est pas remplie.

D77 tranche : le verdict D64 porte sur le profil en risque constant à 28 000 $. Le profil défensif est calculé à chaque run et rapporté à côté, avec le temps passé à chaque palier (comparaison EXE-008). Les règles de paliers ne changent pas avant le verdict. Leur révision se fera ensuite sur l'entraînement, et chaque variante comptera comme un essai.

## Décision

- Nouvelle clé `risk.drawdown_ladder.role` :
  - `reference` (par défaut, comportement antérieur) : les paliers dimensionnent le portefeuille de référence.
  - `companion` : le portefeuille de référence tourne en risque constant (`sizing.base_pct` × SA, paliers désactivés, donc sans trade à blanc) ; le profil défensif est simulé à côté.
- La passe C construit ses entrées une seule fois, puis simule les deux profils sur les mêmes signaux et les mêmes chemins :
  - le profil de référence est écrit à la racine du dossier de passe C (`trades`, `fills`, `decisions`, `equity`, `ladder`, `shadows`) ;
  - le profil défensif est écrit dans le sous-dossier `defensive/`, avec les mêmes fichiers ;
  - `stats.md` commence par une table de comparaison (trades, trades par mois, trades à blanc, changements de palier, séances en DD4), puis donne les comptes détaillés de chaque profil, dont le temps passé à chaque palier pour le profil défensif ;
  - `manifest.json` nomme les profils (`profiles.reference`, `profiles.companion`) et compte les lignes de chacun.
- Le YAML de Noam passe en 0.6.0 avec `role: companion`. Les paramètres des paliers ne changent pas.
- Les métriques du run et le verdict (P1-13, P1-17) se calculent sur le profil de référence. Le profil défensif n'apparaît qu'en comparaison.

## Conséquences

- Une stratégie sans paliers, ou avec `role: reference`, ne simule qu'un profil, comme avant.
- La passe B n'est pas touchée, mais le hash de contenu change avec la version : la passe B doit être recalculée pour la 0.6.0.
- La révision future des paliers se mesurera sur le profil défensif, sans toucher au profil de référence.

## Alternatives écartées

- **Désactiver les paliers dans le YAML** : le profil défensif n'aurait plus été calculé à chaque run, contrairement à D77.
- **Deux fichiers de stratégie** (constant et défensif) : deux passes B identiques, deux familles d'essais pour une seule stratégie.
