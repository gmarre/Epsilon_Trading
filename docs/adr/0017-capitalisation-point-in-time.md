# 0017 — Capitalisation point-in-time et motifs de refus des filtres d'entrée

- Statut : Acceptée
- Date : 2026-12-14
- Exigences : SPEC v1.1 ENT-001, ENT-002, cas V05 et V28 ; décisions D66 et D69 ; STRATEGY_TEMPLATE §2.4 et §4 ; complète les ADR 0015 et 0016

## Contexte

ENT-002 n'applique le filtre RVOL que sous 10 Md$ de capitalisation. Jusqu'ici `MKT_CAP` était toujours inconnue (fondamentaux prévus en P2) : le filtre valait INCONNU dès que le RVOL était insuffisant, et il était appliqué à tous les titres.

D69 demande trois choses :

- une capitalisation point-in-time dès P1 : nombre d'actions du dernier dépôt EDGAR connu à D−1 (dei:EntityCommonStockSharesOutstanding, 10-Q, 10-K, 20-F) × clôture de D−1, à l'échelle du jour ;
- le filtre appliqué faute de donnée ;
- un RVOL sous le seuil FAUX, avec un motif « capitalisation inconnue » distinct, jamais INCONNU.

## Décision

1. **Source locale.** L'archive `companyfacts.zip` téléchargée par S1 (`raw/sec/`) contient le fait `dei:EntityCommonStockSharesOutstanding`. Aucun téléchargement n'est donc nécessaire.
   - `noam data build-shares` écrit `base/fundamentals/shares_outstanding.parquet`, une ligne par instrument et date de dépôt, rattachée par CIK (`instrument_ciks`).
   - Pour un dépôt qui porte plusieurs dates, on retient la plus récente (date de la page de garde).
   - Formes : celles de D69 seulement, en paramètre `SHARES_FORMS`. Les amendements (10-Q/A, 10-K/A) et les 40-F en sont exclus.
2. **Point-in-time.** À la séance t, on retient le dernier dépôt dont la date de dépôt est ≤ t.
   - La passe B lit la valeur de D−1 : un dépôt du jour D lui-même n'est donc jamais vu par les décisions de D.
   - La date de dépôt n'a pas d'heure : un dépôt du soir de D−1 est vu à D−1. Il est connu avant l'ouverture de D, donc il n'y a pas de fuite.
3. **Splits.** Le nombre d'actions est daté de sa page de garde (`end`). Le magasin le ramène dans l'espace ajusté comme un volume, nombre / F(`end`), et `MKT_CAP = C × shares_out`.
   - Les exposants de split s'annulent (−1 pour le prix, +1 pour le nombre d'actions). La capitalisation de t est donc juste même si un split a lieu entre la page de garde et t.
   - Elle ne demande aucune conversion entre D−1 et D.
   - Un nombre d'actions plus ancien que l'historique du titre prend le F de sa première séance.
4. **Dans le magasin de features.** Le fichier entre dans la clé du magasin seulement quand un programme lit `MKT_CAP`, comme le VIX : les autres magasins restent valides.
   - Fichier absent : `MKT_CAP` est inconnue, avec un message dans le journal du calcul.
   - Sur une série de référence (`SPY.MKT_CAP`), le nom est refusé.
5. **Règle appliquée faute de donnée, sans INCONNU.** La nouvelle fonction `known(x)` vaut VRAI ou FAUX, jamais INCONNU.
   - La fiche de Noam écrit `(known(MKT_CAP) AND MKT_CAP >= 10000000000) OR (… RVOL …)`.
   - Avec une capitalisation inconnue et un RVOL insuffisant, le filtre est FAUX. Il reste INCONNU si le RVOL lui-même est inconnu (pas de moyenne de volume).
   - La logique à trois valeurs n'est pas changée : la décision est écrite dans le YAML, pas dans le moteur.
6. **Motifs de refus.** Un filtre d'entrée peut porter des `notes` (`id`, `when`, `label`).
   - Quand le filtre est FAUX, l'id de la première note VRAIE est journalisé dans `r:<id du filtre>`. Pour ENT-002 : `cap_unknown` quand `NOT known(MKT_CAP)`.
   - Une note ne change jamais le statut du filtre. Le mécanisme est générique, sans règle de Noam dans `engine/`.
7. **Variantes de base (D66).** Les fiches V1 à V3 sont dans `strategies/_drafts/noam_breakout_long_v1` à `_v3`. Ce sont des copies de la V0 qui ne changent que les réglages de la variante.

## Conséquences

- La capitalisation est approchée pour les sociétés à plusieurs catégories d'actions : le fait est publié sans dimension de catégorie, et le nombre d'actions peut être le total ou une catégorie seule. C'est acceptable pour un seuil de 10 Md$.
- Un émetteur sans dépôt XBRL du fait (une partie des 20-F, les 40-F, les titres radiés anciens) garde une capitalisation inconnue. Le filtre lui est alors appliqué, comme le veut D69.
- Aucune limite d'âge n'est imposée au dernier dépôt. Un nombre d'actions ancien reste utilisé (point ouvert si besoin).
- Le magasin de features de chaque stratégie qui lit `MKT_CAP` est recalculé une fois (environ 16 min).

## Alternatives écartées

- **Télécharger les dépôts un par un (API `companyconcept` ou documents XBRL)** : inutile, l'archive en bloc déjà présente contient le fait.
- **Traiter INCONNU comme FAUX dans le moteur pour ENT-002** : règle propre à une stratégie dans `engine/`, contraire au principe stratégie ≠ moteur ; un RVOL inconnu doit rester INCONNU.
- **Colonne de motif calculée après coup** (statut FAUX et `D1.MKT_CAP` absente) : possible à la lecture, mais D69 demande un motif distinct dans le journal ; les `notes` le rendent explicite et réutilisable.
- **Nombre d'actions × prix brut sans correction de split** : faux d'un facteur de split quand le split tombe entre la page de garde et D−1.
