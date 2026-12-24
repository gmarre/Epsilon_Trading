# 0107 — Revue en rejeu à deux niveaux : le contrat du moteur

- Statut : Proposée (23/12/2026, session moteur)
- Date : 2026-12-23
- Révision : 24/12/2026, **protocole des alertes** (retour du propriétaire avant ses séances : le moment d'entrée se perdait dans la bougie journalière) ; § 1 bis, 2 à 5
- Décision du propriétaire : D88 (revue en rejeu), D90 (anticipation, raison de « pas d'entrée », trois questions tranchées le 21/12), choix du 22/12 sur l'anticipation, supports du 23/12, D91 (l'analyse automatique d'abord, les marques en complément) ; s'appuie sur D62 (entraînement seulement), l'ADR 0105 (révélations horodatées par le serveur, trait aimanté ou libre) et l'ADR 0106 (l'écran, côté application), dont ce contrat remplace la section « Contrat suivi en attendant »

## Contexte

L'ADR 0106 décrit l'écran du rejeu et le contrat que l'application attendait. Ce document fixe ce que le serveur garde, ce qu'il révèle et ce qu'il refuse. Le principe est celui de l'ADR 0105 : **le serveur seul sait ce qui a été montré, et quand**. L'application ne reçoit jamais une bougie que le serveur n'a pas révélée, et aucune route du rejeu ne rend un résultat de trade (D88, étape 1).

## Décision

### 1. Les rejeux : un tirage sur l'entonnoir élargi

`noam lab replays` tire les rejeux dans `candidates_v3` (entonnoir élargi, D87), sur l'**entraînement seulement** :

- **Ancre** : une séance où le titre entre dans l'entonnoir élargi après au moins 20 séances sans y être. Le titre vient d'y entrer, l'impulsion qui l'y a mené est juste avant.
- **Fenêtre** : 40 séances, à partir de 15 séances avant l'ancre, pour commencer **avant l'impulsion** ; **contexte** : les 60 séances qui la précèdent, montrées dès l'ouverture. Contexte et fenêtre entiers dans 2017-2022 (2017 est l'échauffement des indicateurs, D62), jamais dans le test.
- **Répartition** : 60 rejeux, 12 par année de 2018 à 2022 ; dans chaque année, moitié avec un SA connu à D−1 favorable (1 ou 1,5) à l'ancre, moitié défavorable (0,25 ou 0,5), selon les ancres disponibles. Un titre une seule fois. Graine fixe : le tirage se refait à l'identique.
- **Sans split** dans le contexte ni la fenêtre : les prix d'un rejeu restent à une seule échelle (celle de la séance la plus récente révélée, qui est donc la même tout du long), et les prix des marques n'ont jamais à être convertis.

**Essais remplacés (24/12).** Le seul rejeu ouvert avant le protocole des alertes (DK, 2018, SA favorable : 24 séances et une séance en 5 minutes révélées, soit 102 révélations) est mis de côté comme **essai** : `retired` = `trial`, rien n'en est effacé, il ne figure plus dans la liste et se lit seulement ; il est exclu de l'analyse. Il est remplacé par un tirage dans les mêmes conditions : même année, même moitié de SA à l'ancre, un titre jamais tiré (essai compris), sans split, sur l'entraînement, et aucun graphique de la confirmation des cassures (ADR 0108) dont la séance D tombe entre le début du contexte et 60 séances après la fenêtre (la règle de l'échantillon, prise dans l'autre sens). Graine **20261225** ; `noam lab replays --trial <id>`. Les 60 rejeux de la liste se jouent ainsi tous avec le même protocole.

Le tirage est écrit dans la base (`replays`), avec sa graine et le jeu dont il vient. L'identifiant d'un rejeu est opaque (`r` et 10 caractères d'une empreinte du titre et de l'ancre) et la liste est triée par année puis par identifiant : ni l'un ni l'autre ne dit où tombe l'ancre. Fait le 24/12 : 60 rejeux, 12 par an, 30 en SA favorable à l'ancre. Il ne dépend d'aucun résultat : seules l'appartenance à l'entonnoir, la date et le SA connu à D−1 servent.

### 1 bis. Le protocole des alertes (24/12)

1. **Une résistance tracée arme une alerte** (marque `resistance`, une seule en vue : la retracer remplace la précédente et son alerte). L'alerte reste active de séance en séance jusqu'à ce qu'elle se déclenche ou que le propriétaire la désarme. Une droite oblique est surveillée à sa valeur du jour.
2. **Chaque séance où une résistance est armée s'ouvre en 5 minutes, vide, à 09:30** (et plus seulement le lendemain d'un « setup prêt »). Une séance où seule l'alerte du bas de la consolidation est armée ne s'ouvre pas en 5 minutes : sa bougie journalière est révélée, et la cassure est signalée si son plus bas atteint la ligne − 1 tick (choix du propriétaire, 24/12).
3. **« Avancer jusqu'à l'alerte »** : le serveur révèle les bougies de 5 minutes une par une (chacune horodatée) et s'arrête sur la première dont le plus haut atteint le **seuil** (la ligne + 1 tick, arrondi au tick supérieur), **jamais sur la bougie de 09:30** (D68 : rien avant 09:35). Sans franchissement, la séance se termine, sa bougie journalière apparaît et l'alerte reste armée. La route répond de la même façon dans les deux cas : l'application ne sait jamais d'avance si la journée franchit.
4. **Au franchissement**, plus rien n'avance avant la décision : E (« j'entre ici » : bougie du franchissement, prix au seuil, ou à l'ouverture si elle est au-dessus ; stop par défaut au plus bas du jour connu jusqu'à cette bougie) ou N (pas d'entrée, avec sa raison). Puis, comme avant, rien n'est montré en 5 minutes après la décision.
5. **Le support « bas de la consolidation » arme une alerte inverse** : sa cassure (un plus bas à la ligne − 1 tick ou dessous, dès 09:30 en 5 minutes, sur le plus bas du jour sinon) est signalée, setup invalidé ; elle ne demande pas de décision. Le propriétaire désarme la résistance, avance, ou retrace après la clôture. Le support large n'arme rien.
6. **« Setup prêt » (S) reste une marque de jugement**, sans trait ; il n'ouvre plus rien seul.

Tick : un cent, un centième de cent sous un dollar. Les prix des bougies de 5 minutes et ceux du trait sont à la même échelle (fenêtres sans split, § 1).

### 2. Ce que le serveur garde (`DATA_ROOT/db/noam.sqlite`)

| Table | Contenu |
|---|---|
| `replays` | id, titre, première et dernière séance du contexte et de la fenêtre, ancre, SA de l'ancre, tirage (graine, jeu) ; `retired` (`trial`), `retired_at`, `replaces` (l'essai remplacé) |
| `replay_reveals` | une ligne par bougie révélée : journalière (séance, position dans la fenêtre) ou de 5 minutes (séance, rang de la bougie) ; `revealed_at` donné par l'horloge du serveur |
| `replay_marks` | chaque marque, jamais effacée : type, séance, position (bougies de la fenêtre révélées à sa pose), contenu (trait, stop, entrée, commentaire), `created_at` ; sa fin, s'il y a lieu : `ended_at` et `ended` (`replaced` : remplacée à la même séance ; `deleted` : effacée) |
| `replay_intraday` | chaque séance de 5 minutes ouverte : séance, trait qui l'a ouverte (`setup_mark_id`), alerte (`alert_id` ; nul pour l'essai ouvert par un « setup prêt »), `opened_at`, `closed_at` |
| `replay_alerts` | chaque alerte, jamais effacée : trait (`mark_id`), sens (`up` : résistance, `down` : bas de la consolidation), `armed_at`, position ; sa fin : `ended_at` et `ended` (`triggered`, `disarmed`, `replaced`, `deleted`) ; déclenchée : séance, bougie (`time`), niveau du trait et seuil |
| `replay_decisions` | chaque décision d'une séance de 5 minutes, jamais effacée : type, heure et prix d'entrée, stop, raison, bougies de 5 minutes révélées à la décision, `created_at` ; la plus récente vaut |

**Un jour passé sans marque se reconstruit comme « pas encore »** : chaque séance révélée a sa ligne dans `replay_reveals`, chaque marque sa séance et sa position ; une séance révélée sans marque active posée pendant qu'elle était la dernière est un « pas encore » (exemple négatif, D88). L'historique des marques effacées et des décisions remplacées reste lisible.

### 3. Les routes

| Route | Rôle |
|---|---|
| `GET /lab/replays` | `{"items": [{id, instrument_id, ticker, year, sessions, revealed, status}]}`, `status` ∈ `new`, `started`, `done` |
| `GET /lab/replays/{id}` | L'état du rejeu (§ 4) ; ne révèle rien |
| `POST /lab/replays/{id}/next` | Fait avancer d'un pas (§ 5) ; corps facultatif `{"revealed": n, "intraday_revealed": m}` : si l'état n'est plus celui-là, 409 et rien n'avance (un double clic ne révèle pas deux bougies). Rend l'état |
| `POST /lab/replays/{id}/advance` | « Avancer jusqu'à l'alerte » dans la séance de 5 minutes ouverte (§ 1 bis, point 3) ; même corps facultatif. 409 sans séance ouverte ou si une décision est attendue. Rend l'état |
| `POST /lab/replays/{id}/alerts/{alert_id}/disarm` | Désarme une alerte armée (gardée, avec sa fin) ; le trait reste en vue. Permis pendant une séance de 5 minutes. Rend l'état |
| `POST /lab/replays/{id}/marks` | `{kind, line?, comment?, stop?, entry?}` sur la **dernière séance révélée** (la séance est celle du serveur, pas celle de l'application). Rend l'état |
| `DELETE /lab/replays/{id}/marks/{mark_id}` | Note l'effacement (`ended` = `deleted`, la marque reste). 409 si une séance de 5 minutes en dépend. Rend l'état |
| `PUT /lab/replays/{id}/decision` | `{kind: "entry", time, price, stop?}` ou `{kind: "no_entry", reason?}` sur la séance de 5 minutes ouverte. Rend l'état |

Marques (`kind`) :

- `consolidation_start` : sur une séance déjà révélée, choisie par `session` (la dernière par défaut) ;
- `setup_ready` : sur la dernière séance, **sans trait** (jugement, § 1 bis) ; une seule par séance ;
- `resistance` : sur la dernière séance, avec `line` (`kind: "resistance"`), deux points sur des séances révélées ; arme une alerte ; une seule en vue, la nouvelle remplace l'ancienne et son alerte, à quelque séance que ce soit ;
- `missed` : sur la dernière séance ;
- `anticipation` (stratégie A, D90) : sur la dernière séance, `stop` obligatoire et **strictement sous la clôture de cette séance**, `entry` vaut `next_open` (seule valeur) ; une seule par séance, la seconde remplace la première ; elle n'ouvre pas de séance de 5 minutes (choix du 22/12) ;
- `support` : sur la dernière séance, avec `line` (`kind: "support"`, `role` ∈ `consolidation_low`, `wider`) ; à la même séance et au même rôle, il remplace ; à une séance plus tardive, il s'ajoute et l'ancien reste ; le dernier `consolidation_low` tracé arme l'alerte inverse (celle du précédent passe en `replaced`) ;
- `note` : commentaire libre, sur la dernière séance.

Chaque point d'un trait porte `snapped` (aimanté ou libre, ADR 0105), facultatif, gardé tel quel.

Refus (422) : rejeu d'essai, séance non révélée, marque de la dernière séance posée sur une autre, `resistance` sans trait ou avec un trait de support, `setup_ready` avec un trait, `support` sans rôle ou avec un rôle inconnu, point d'un trait sur une séance non révélée ou après la dernière, anticipation sans stop ou avec un stop au niveau de la clôture ou au-dessus, marque posée pendant qu'une séance de 5 minutes est ouverte (sauf `note`), rejeu fini.

Décision (422) : aucune séance de 5 minutes ouverte, entrée sans heure ni prix hors d'un franchissement (au franchissement, `{kind: "entry"}` seul vaut « j'entre ici », § 1 bis, point 4), heure d'une bougie non révélée, prix hors de la bougie (arrondi au cent), stop au niveau du prix ou au-dessus, raison inconnue. Sans `stop`, le serveur prend le **plus bas du jour connu jusqu'à la bougie d'entrée** (ADR 0106, point 5). `reason` ∈ `false_breakout`, `low_rvol`, `gap_too_large`, `weak_market`, `other`.

### 4. L'état d'un rejeu

Celui de l'ADR 0106, avec :

- `daily` : les 60 bougies du contexte (`revealed_at` nul), puis les `revealed` bougies de la fenêtre, **rien après** ; OHLCV et MM10, MM20, MM50 de chaque séance, calculées jusqu'à elle ; prix à l'échelle de la dernière séance révélée.
- `marks` : les marques actives, chacune avec `id`, `kind`, `session`, `position`, `created_at` et son contenu ; `line` porte `kind` et, pour un support, `role`.
- `intraday` : la séance de 5 minutes ouverte (ou `null`) : `session`, `setup_mark_id`, `alert_id`, `slots` (78, ou 42 une demi-séance), `bars` révélées (heure UTC, OHLCV, `revealed_at`), `decision` (ou `null`) ; le niveau du trait à cette séance (`line_level`), la clôture et le plus haut de la veille, le plus bas du jour connu jusqu'à la dernière bougie révélée ; `crossings` (alertes déclenchées dans la séance : sens, bougie, niveau, seuil) et `awaiting_decision` (résistance franchie, pas encore de décision).
- `alerts` : les alertes armées, chacune avec son trait, son sens, `armed_at`, sa position, son niveau et son seuil à la séance surveillée (celle de 5 minutes ouverte, sinon « demain »).
- `crossings` : hors séance en 5 minutes, les alertes déclenchées à la dernière séance montrée (le bas de la consolidation vu sur la bougie journalière, `time` nul).
- `trial` : vrai pour un rejeu d'essai mis de côté.
- `next_session` : la séance qui suit la dernière révélée (« demain »), où le trait est prolongé ; `null` en fin de fenêtre.
- `done` : la fenêtre est entièrement révélée et aucune séance de 5 minutes n'est ouverte.

### 5. Un pas (`POST …/next`) et l'avance (`POST …/advance`)

`next` :

1. Une décision est attendue (résistance franchie) : 409, rien n'avance.
2. Une séance de 5 minutes est ouverte et **décidée** : elle est fermée, sans rien montrer de plus en 5 minutes (D90, a), et sa bougie journalière est révélée.
3. Une séance de 5 minutes est ouverte, non décidée : la bougie suivante est révélée et comparée aux alertes armées (§ 1 bis) ; toutes révélées, le pas suivant ferme la séance et révèle sa bougie journalière.
4. Aucune séance ouverte, une résistance est armée et la séance suivante est dans la fenêtre : la séance suivante s'ouvre en 5 minutes, **vide** ; la première bougie, 09:30, vient au pas suivant.
5. Sinon, la bougie journalière suivante est révélée (et le bas de la consolidation armé, s'il y en a un, comparé à son plus bas) ; 409 en fin de fenêtre.

`advance` : dans une séance ouverte non décidée, le point 3 répété jusqu'à la première bougie qui déclenche une alerte, ou jusqu'à la fin de la séance, alors fermée avec sa bougie journalière ; dans une séance décidée, le point 2.

Les bougies de 5 minutes viennent de la base minute (séance normale, bougies corrigées de D63), regroupées par 5 minutes depuis 09:30, aux prix du jour.

### 6. Les traits de la revue classique : trois par graphique, avec leur historique

Demande du propriétaire du 23/12/2026 (ADR 0106, « Supports ») : `/lab/drawn-lines` garde **plusieurs traits par graphique**, un par emplacement : la résistance, le bas de la consolidation, un support large.

- Nouvelle table `drawn_lines` : une ligne par trait tracé, avec `kind` (`resistance`, `support`), `role` (`consolidation_low`, `wider`, nul pour une résistance), les deux points avec `snapped`, `drawn_at`, et, quand il n'est plus en vue, `ended_at` et `ended` (`replaced` : retracé ; `deleted` : effacé). Aucune ligne n'est jamais effacée ni modifiée, sauf pour noter sa fin.
- **Migration additive** : à l'ouverture, les traits de `setup_lines` (un par graphique, d'avant le 23/12) sont recopiés dans `drawn_lines` comme résistances, avec leur instant, une seule fois. `setup_lines` reste telle quelle, ni écrite ni effacée.
- `PUT /lab/drawn-lines/{session}/{instrument_id}` : `kind` (`resistance` par défaut) et `role` dans le corps ; le trait en vue du même emplacement passe en `replaced`. 422 pour un support sans rôle ou avec un rôle inconnu, une résistance avec un rôle, un type inconnu.
- `GET /lab/drawn-lines` : les traits en vue, chacun avec `kind`, `role`, `id` ; avec `?history=true`, aussi ceux qui ne le sont plus, dans l'ordre, avec `ended_at` et `ended`. `shown_at` et `blind` valent pour chacun (ADR 0105).
- `DELETE /lab/drawn-lines/{session}/{instrument_id}?kind=…&role=…` (la résistance sans eux) : le trait passe en `deleted`.

Dans le rejeu, l'historique est celui des marques (§ 2) : un `support` ou un `setup_ready` retracé à la même séance passe en `replaced`, un effacement en `deleted`, chaque marque avec sa position ; on sait quel trait de chaque rôle était en vue à chaque pas et à chaque décision.

## Conséquences

- Code : `noam.lab.replay` (tirage, bougies, règles d'un pas, sans I/O de base), `noam.api.replays` (tables et routes) ; la commande `noam lab replays` écrit le tirage.
- Les tests vérifient, à chaque pas, qu'aucune bougie postérieure à la dernière révélée n'est rendue, que les horodatages viennent de l'horloge du serveur et que les refus ci-dessus sont rendus.
- L'analyse (D88, étape 1 ; D91) lit les tables du § 2 ; aucune route ne rend un résultat de trade.

## Alternatives écartées

- **Un tirage aléatoire de séances isolées** : sans fenêtre continue, pas de « pas encore » ni de moment ; le constat de D86 (le bon jour était 1 à 5 séances avant) ne se mesure pas.
- **Garder les marques dans l'application** : l'heure et l'ordre des révélations ne seraient pas prouvés (ADR 0105).
- **Fenêtres avec split, prix convertis à chaque séance** : plus d'échantillons, mais des prix de marques à convertir et un risque d'erreur pour quelques rejeux ; écarté tant que 60 rejeux sans split se trouvent.
