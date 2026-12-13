# 0012 — Dates de résultats des émetteurs étrangers (6-K)

- Statut : Acceptée
- Date : 2026-12-13
- Exigences : hard rules D25 (4) et (5) ; décisions D52, D56, D58 et décision du propriétaire du 2026-12-13 (décalage d'une séance, pièces 99.1)

## Contexte

Les émetteurs étrangers (la plupart des ADR, mais aussi des sociétés canadiennes, israéliennes, argentines… typées CS) ne déposent pas de 8-K : leurs résultats arrivent dans des 6-K sans items. Après le repli 10-Q/10-K (ADR 0010), 13 à 22 % des titres qui passent les filtres techniques de NOAM restaient sans date de résultats connue, pour moitié des ADR. D58 retient la lecture du document principal des 6-K (page de garde et liste des pièces jointes) sur EDGAR, pour les émetteurs dont un titre passe au moins une fois les filtres (C > MM20 > MM50 > MM200, ADR20 > 4) entre 2017 et 2026, restreinte aux 6-K déposés à 100 jours ou moins d'une séance où il les passe.

## Décision

1. **Téléchargement** (`noam data download --source sec-6k`, ADR 0009 pour `raw/`) : 51 221 documents principaux sur 147 704 6-K de 1 108 émetteurs, dans `raw/sec/6k/<cik>/<accession>.gz` (0,32 Go). Une requête à la fois, au plus 5 par seconde, User-Agent déclaré ; 7 h 10 au rythme obtenu (environ 2 requêtes par seconde), 13 erreurs 502/504 reprises en relançant la commande.
2. **Classement** (`events/sixk.py`, `RULES_VERSION`) : texte du document sans balises ; la page de garde (jusqu'à la dernière case « Form 40-F », « 101(b)(7) », « 12g3-2(b) », « 82- » ou « filing on EDGAR »), le bloc de signature et les listes de formulaires S-8 sont retirés ; les 1 500 premiers caractères restants sont cherchés pour une annonce de résultats (« Announces December Quarter 2023 Results », « Earnings Release », « Financial report for the period », « Q3 2024 Revenue », « Quarterly Financial Statements », « Management's Discussion and Analysis for the three months »…). Une correspondance est écartée si les 100 caractères qui la précèdent parlent d'autre chose (assemblée, vote, offre, essai clinique, déclarations prospectives, dividende, prévision, approbation par le conseil, annonce future : « to announce », « invitation », « notification », « date of »…) ou si les 40 qui la suivent parlent d'assemblée, de vote ou d'essai.
3. **Suites** : un 6-K classé « résultats » à 14 jours ou moins du précédent 6-K classé du même CIK est une suite (états financiers, transcription, fiche) et n'est pas une nouvelle annonce. Seul le passé est utilisé.
4. **Date exacte avancée d'une séance** (décision du 2026-12-13) : `source = 6k_exhibit`, `proxy = false` ; `earnings.parquet` garde la séance du 6-K telle qu'observée. Le 6-K arrive souvent après le communiqué : sur les 40 annonces 2024 des ADR de test, 28 tombent sur la bonne séance de réaction et 12 une séance plus tard (BABA et PDD publient avant l'ouverture et déposent vers 16 h ; SAP publie le soir et dépose le lendemain matin). Les garde-fous lisent les dates par `guard_dates` (`events/earnings.py`) : la séance de réaction du 6-K est avancée de `sixk_shift_sessions` séances (1, paramètre de HR-04 et HR-05 dans `config/hard_rules.yaml`) et l'annonce est supposée avant l'ouverture de cette séance. Règles normales ensuite : HR-04 bloque les 3 jours qui précèdent, HR-05 fait sortir à la clôture de la veille. La fenêtre de 7 jours reste réservée aux 10-Q/10-K (D56). À la même séance, un 8-K 2.02 l'emporte sur un 6-K, un 6-K sur une date approchée.
5. **Cache** : le classement de chaque document est gardé dans `events/sixk_flags.parquet` (régénérable) avec la version des règles ; `build-earnings` ne relit que les documents nouveaux, ou tous si les règles changent. Environ 2 min avec le cache, 8 à 9 min sans.
6. **Pièces 99.1** (`noam data download --source sec-6k-exhibits`) : pour un 6-K dont la page de garde ne titre pas son communiqué (« Exhibit 99.1 — Press Release », « issued a press release, a copy of which is attached »), la page d'index EDGAR du dépôt (`<accession>-index.htm`) donne le document de type EX-99.1 (à défaut le premier EX-99), téléchargé s'il est en HTML ou en texte. Les deux sont gardés dans `raw/sec/6k_ex99/<cik>/` (`<accession>.index.gz`, `<accession>.gz`) : une reprise ne redemande rien. Le début de la pièce est lu avec les mêmes règles (règles v4).

## Conséquences

- **Pilote** (6-K de 2024 des 10 ADR de test : TSM, BABA, ASML, NVO, SHOP, SAP, SONY, TM, INFY, PDD ; 358 documents) : 40 dates connues retrouvées sur 40, aucun faux positif. Les règles ont été mises au point sur ce même jeu : ce score est optimiste.
- **Contrôle hors échantillon** (40 annonces tirées au hasard hors ADR de test, graine 2027, jamais utilisées pour régler les règles) : 34 justes sur 40, environ 85 %. Erreurs : avis de date future formulés autrement (« will discuss », « will issue a press release… on »), retard de publication annoncé, avertissement sur résultats, données d'exploitation préliminaires, cession d'un navire « for a Substantial Profit ».
- **Volume du jour de réaction** (max de la séance de réaction et de la veille, rapporté à la moyenne des 20 séances d'avant ; part au-dessus de 1,5) : 6-K de résultats 59 %, 6-K non retenus 36 %, 8-K 2.02 69 %, 10-Q/10-K approchés 39 %.
- **Base** : 6 228 annonces 6-K par instrument (857 CIK), couverture de l'univers 82 à 86 % par année (77 à 82 % avant). Titres qui passent les filtres sans date connue : 4,1 à 7,8 % des paires (séance, titre) selon l'année (13,2 à 22,1 % avant) ; univers entier : 12,9 à 17,1 % (16,6 à 21,8 % avant), les émetteurs qui ne passent jamais les filtres n'étant pas lus.
- **Pages de garde sans titre** (avant les pièces 99.1) : 5 175 des 6-K non retenus (376 émetteurs, dont PDD en 2019–2020 et HIMX), qui portaient environ la moitié des paires encore sans date ; d'où le point 6.
- Les ADR de test n'ont de dates qu'autour des périodes où ils passent les filtres (périmètre restreint) : c'est voulu, une date ne sert qu'au moment d'une entrée possible.

## Alternatives écartées

- **Descriptions des dépôts dans l'archive `submissions`** (sans téléchargement) : précision 69 à 76 %, rappel 28 à 40 % sur les 10 ADR de test (`primaryDocDescription` vaut presque toujours « 6-K »).
- **Tous les 6-K des émetteurs** (147 704 documents, environ trois fois plus long) : extension possible plus tard (`--sixk-window 0`).
- **Classement sur le texte entier** : les déclarations prospectives, les annonces de rachat et les rapports annuels mentionnent tous des « results » ; le début du corps suffit (correspondance la plus lointaine du pilote : 786 caractères).
