# Design system — application Epsilon Trading (Flutter)

Version 0.1 du 13/12/2026. Référence visuelle pour P1-15 et P1-16. Les maquettes (`docs/design/*.dc.html`) montrent les écrans ; elles servent de **référence de mise en page**, pas de code à copier (format interne de l'outil de maquette, valeurs fictives).

## 1. Principes

- Outil de travail sobre : la donnée d'abord, peu de décoration, aucune animation gratuite.
- **Deux thèmes, sombre (défaut) et clair**, choisis dans les réglages du compte et mémorisés. Toutes les couleurs passent par le thème : aucune couleur en dur dans les widgets.
- **Gain en bleu, perte en orange**, jamais vert/rouge : lisible par les daltoniens. Un signe (+ / −) accompagne toujours la couleur.
- Chiffres en police à chasse fixe et alignés à droite dans les tableaux.
- Langue de l'interface : français. Nombres au format français (virgule décimale, espace fine pour les milliers), dates JJ/MM/AAAA, heures de marché en heure de New York avec le fuseau indiqué.

## 2. Couleurs (`ThemeExtension` dédiée, en plus du `ColorScheme`)

| Jeton | Sombre | Clair | Usage |
|---|---|---|---|
| `bg` | #0D1117 | #F6F8FA | Fond de page |
| `panel` | #161B22 | #FFFFFF | Cartes, panneaux |
| `line` | #30363D | #D0D7DE | Bordures, séparateurs de tableau |
| `chip` | #21262D | #EEF1F4 | Puces, fonds secondaires |
| `text` | #E6EDF3 | #1F2328 | Texte principal |
| `muted` | #9DA7B3 | #59636E | Texte secondaire, en-têtes de tableau |
| `accent` | #58A6FF | #0969DA | Action principale, sélection, liens |
| `onAccent` | #0D1117 | #FFFFFF | Texte sur fond `accent` |
| `gain` | #58A6FF | #0969DA | Valeurs positives, bougies haussières |
| `loss` | #F0883E | #BC4C00 | Valeurs négatives, bougies baissières, alertes |

Le contraste texte/fond respecte WCAG AA dans les deux thèmes ; le vérifier pour toute nouvelle combinaison.

## 3. Typographie

- Texte : **Inter** (400, 500, 600, 700). Chiffres, YAML, journaux : **JetBrains Mono** (400, 600). Polices embarquées dans `app/assets/fonts/` (pas de chargement réseau).
- Échelle : 11 (légendes de graphique), 12 (secondaire, en-têtes), 13 (tableaux), 14 (texte courant), 16 (titres de panneau), 18 (logo), 20 (valeurs de carte), 28 (titre d'écran).
- Valeurs KPI : JetBrains Mono 20–26, `FontFeature.tabularFigures()`.

## 4. Espacements, formes, cibles

- Grille de 4 px ; marges de page 24–32 px (desktop), 16 px (mobile) ; écart entre panneaux 16 px ; padding de panneau 16 × 18 px.
- Rayon 6 px (cartes, boutons, champs), 999 px (puces), 12 px (cartes mobiles).
- Cibles tactiles ≥ 44 px pour les actions principales, ≥ 36 px pour les boutons secondaires.
- Mise en page : menu latéral de 210 px au-delà de 900 px de large ; en dessous, menu en tiroir. Les panneaux passent en colonne sous 900 px ; les tableaux larges défilent horizontalement dans leur panneau.

## 5. Composants

| Composant | Règles |
|---|---|
| Menu latéral | Entrées : Marché et entonnoir, Stratégies, Backtests, Verdict, Diagnostic, Régime, Comparaison de runs, Données ; section « Laboratoire » : Mesures, Titre × jour, Revue des setups, Régime par mois (ADR 0104). Entrée active sur fond `panel`, texte 600. |
| Carte KPI | Libellé 12 `muted`, valeur mono 20, sous-ligne 12 `muted`. Grille auto, largeur mini 170–240 px. |
| Tableau | `line` en séparateur horizontal seulement, en-têtes 12 `muted` poids 500, chiffres à droite en mono, dernière ligne sans bordure. Pas de couleur de fond alternée. |
| Bouton principal | Fond `accent`, texte `onAccent` 600, hauteur 44. Un seul par zone. |
| Bouton secondaire | Bordure `line` ou `accent`, fond transparent, hauteur 36–44. |
| Puce (scan, statut) | Fond `chip`, rayon 999, texte 12. |
| Bandeau d'avertissement | Bordure `loss`, texte normal ; jamais de modale bloquante pour une info. |
| Champ modifié (éditeur de stratégie) | Bordure `accent` + ancienne valeur affichée en `muted` (« était : 20 »). |
| Barre de progression | Hauteur 8, fond `chip`, remplissage `accent` ; texte du pourcentage et du temps restant à côté. |

## 6. Graphiques

- Bougies : `gain` / `loss`, volume en barres `line` sous le prix.
- Equity : stratégie en `accent` trait 2 px, SPY en `muted` pointillé ; drawdown en aire `loss` à faible opacité sous l'equity.
- Marqueurs : split (ligne verticale pointillée `muted`), earnings (puce « E »), correction de données (texte `loss`), entrée/sortie de trade (triangles `gain` / `loss`).
- Toujours une légende ou des étiquettes directes ; axes en 11–12 `muted`.

## 7. Écrans et maquettes

| Écran (route) | Maquette | Tâche |
|---|---|---|
| Résultats d'un backtest (`/runs/:id`) | `Main.dc.html` (sombre), `Clair.dc.html` (clair) | P1-16 |
| Marché et entonnoir (`/market`) | `Entonnoir.dc.html` | P1-16 |
| Stratégie, réglages sans YAML (`/strategies/:id`) | `Strategie.dc.html` | P1-16 |
| Lancer un backtest et suivre sa progression (`/runs/new`) | `Lancement.dc.html` | P1-16 |
| Comparaison de runs (`/compare`) | `Comparaison.dc.html` | P1-16 |
| Données (`/data`) | `Donnees.dc.html` | P1-16 |
| Verdict (`/verdict`, `/runs/:id/verdict`) | aucune (ADR 0102) | P1-17 |
| Diagnostic (`/runs/:id/diagnostic`) | `Diagnostic.dc.html` | P1-18 |
| Rejeu d'un trade (`/runs/:id/trades/:tradeId`) | aucune (ADR 0103) | après P1-17 |
| Régime dans le temps (`/regime`, `/runs/:id/regime`) | aucune (ADR 0103) | après P1-17 |
| Laboratoire : mesures (`/labo/mesures`) | aucune (ADR 0104) | plan v2, phase 2 |
| Laboratoire : titre × jour (`/labo/titre`) | aucune (ADR 0104) | plan v2, phase 2 |
| Laboratoire : revue des setups (`/labo/revue`) | aucune (ADR 0104) | plan v2, phase 2 |
| Laboratoire : régime par mois (`/labo/regime`) | aucune (ADR 0104) | plan v2, phase 2 |
| Mobile : positions, alertes, kill switch | `Mobile.dc.html` | P2+ |

Dans les maquettes, `{{...}}` et `<sc-for>` sont des gabarits de l'outil de maquette ; seuls la structure, les libellés et les styles comptent. Les chiffres sont fictifs.
