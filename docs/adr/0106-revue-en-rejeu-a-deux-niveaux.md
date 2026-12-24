# 0106 — Revue en rejeu à deux niveaux : l'écran

- Statut : Proposée (côté application). Le **contrat d'API** est celui de l'ADR du moteur, qui prime ; la section « Contrat suivi en attendant » n'est que ce que l'application attend, pour travailler sur des données fabriquées d'ici là.
- Date : 2026-12-21
- Amendement du 23/12/2026 : le contrat du moteur est l'**ADR 0107** ; l'application le suit (`HttpReplayApi`), et `/lab/drawn-lines` garde les supports (`LabApi.keepsSupports` vrai pour l'API réelle). La section « Contrat suivi en attendant » et le paragraphe « En attendant » des supports ne décrivent plus que l'API factice. Écarts de l'ADR 0107 que l'application prend en compte : identifiants de marque entiers (lus en texte), heure d'entrée lue comme un instant.
- Décision du propriétaire : D88, complétée par D90 (21/12 : anticipation, tracé à main levée, raison de « pas d'entrée », trois questions tranchées), puis la demande des supports (23/12) ; s'appuie sur D62 (entraînement seulement), D84 et D86 (trait sur les corps), ADR 0105 (révélations horodatées par le serveur)


> **Révision du 24/12 (protocole des alertes, ADR 0107 § 1 bis).** Le trait de la résistance se trace à part (T) et **arme une alerte** ; « Setup prêt » (S) devient une marque de jugement, sans trait, qui n'ouvre plus rien seule. Chaque séance où une alerte est armée s'ouvre en 5 minutes, vide ; « Avancer jusqu'à l'alerte » (V) s'arrête sur la première bougie qui franchit la résistance d'un tick (jamais avant 09:35), où E (« j'entre ici ») ou N (pas d'entrée) est demandé ; sans franchissement, la séance se termine et l'alerte reste armée. Le bas de la consolidation (B) arme une alerte inverse, signalée sans décision ; une alerte se désarme d'un bouton. Ce qui suit décrit l'écran d'avant cette révision là où il en diffère.
## Contexte

D88 remplace les séances supplémentaires de la revue par un rejeu : le propriétaire voit un titre avancer séance par séance, sans jamais voir le futur, marque le moment où il achèterait, puis, le lendemain d'un « setup prêt », rejoue la séance en bougies de 5 minutes et dit où il entre. Ses marques servent d'abord à régler un détecteur, sans aucun résultat de trade.

## Décision

1. **Un écran, deux niveaux** : `/labo/rejeu` liste les rejeux (titre, année, avancement) ; `/labo/rejeu?id=…` ouvre l'un d'eux. Le menu du laboratoire gagne l'entrée « Revue en rejeu ».
2. **Niveau 1, journalier.** Les bougies du contexte (avant la fenêtre) puis celles déjà révélées, avec MM10, MM20, MM50 et le volume ; à droite, une place vide pour la séance suivante, « demain », jusqu'où le trait est prolongé. **→** (ou le bouton « Séance suivante ») demande la bougie suivante au serveur.
3. **Marques du niveau 1** :
   - « Début de consolidation » (C) : sur une bougie déjà révélée, choisie d'un clic (la dernière par défaut) ;
   - « Setup prêt : j'achète demain si ma ligne casse » (S) : sur la dernière bougie, **avec le trait** tracé en deux clics, aimant sur le haut des corps ou à main levée au prix exact du curseur, chaque bout gardant « aimanté / libre » (ADR 0105, point 2 et amendement du 21/12) ;
   - « Raté / trop tard » (R) : sur la dernière bougie ;
   - « Anticipation » (A, D90) : « j'achète ici, pendant la consolidation », sur la dernière bougie. Entrée par défaut **à l'ouverture suivante** ; stop **sous le bas de la consolidation**, posé d'un clic au prix exact du curseur sur le graphique, puis modifiable dans un champ ; Entrée valide. Le bas depuis le dernier « début de consolidation » est tracé comme repère. Le stop est sous la clôture de la séance. Une seule par séance : une seconde remplace la première. C'est la **stratégie A**, comparée à la cassure de Noam (**B**, le « setup prêt ») ; elle n'ouvre pas de séance en 5 minutes ;
   - « Support » (B) et « Support large » (L) : un trait chacun, voir « Supports » ;
   - commentaire libre, enregistré à la dernière bougie.
   Le trait ne se pose qu'en mode tracé, ouvert par « Setup prêt (tracer la ligne) » (S) ; un clic sur le graphique hors de ce mode affiche comment tracer (retour du propriétaire du 22/12 : ses clics ne faisaient rien, sans rien dire). Un jour sans marque vaut « pas encore » : rien n'est enregistré. Une marque s'efface tant qu'aucune séance en 5 minutes n'en dépend.
4. **Niveau 2, intraday.** Après un « setup prêt », **→** ouvre la séance suivante en bougies de 5 minutes à partir de 09:30, révélées une par une. L'axe des heures montre toute la séance (09:30–16:00), vide après la dernière bougie révélée. Sont tracés : le niveau du trait à cette séance, la clôture et le plus haut de la veille, le plus bas du jour connu jusqu'à la dernière bougie.
5. **Marques du niveau 2** : « J'entre ici » (E puis un clic sur une bougie révélée : la bougie et le niveau, arrondi au cent et ramené dans la bougie ; aimant facultatif sur le niveau du trait), stop au **plus bas du jour connu jusqu'à cette bougie** par défaut, modifiable ; ou « Pas d'entrée » (N), avec une **raison facultative en un clic** (D90) : fausse cassure, RVOL faible, gap trop grand, marché faible, autre. Un clic sur une raison vaut « pas d'entrée » avec elle. La décision se change tant que la séance est ouverte. Une fois décidée, **→** ferme la séance : sa bougie journalière est révélée et le niveau 1 reprend. Les bougies de 5 minutes qui suivent la décision ne sont pas montrées (aucun résultat de trade, D88, étape 1).
6. **Jamais de futur.** L'application ne reçoit que ce que le serveur a révélé, et le vérifie : une bougie postérieure à la dernière révélée est écartée à la lecture, comme dans la revue (ADR 0104, point 9). Ni zoom ni défilement ne vont au-delà de la séance ou de la bougie courante : le zoom (Z) ne garde que les 30 dernières séances **jusqu'à la courante** ; il n'y a pas de défilement horizontal. L'échelle des prix est calculée sur les bougies montrées seulement.
7. **Le serveur garde l'état et l'heure** : position courante, instant de chaque révélation, instant et position de chaque marque. L'application n'avance jamais seule et n'a pas de « retour en arrière » : revoir le passé se fait sur le graphique, qui le montre déjà.
8. **Clavier** : → avancer, C, S, R, A, B, L, E, N, T (retracer le trait), Z (zoom), Entrée (valider une anticipation ou une entrée), Échap (annuler le geste en cours).

## Supports (demande du propriétaire, 23/12/2026)

Un support est une **donnée enregistrée**, utile à l'analyse (bas de la consolidation, repère du stop de l'anticipation), pas une ligne de lecture. Il vaut dans la revue classique (ADR 0105) comme dans le rejeu.

- **Deux au plus par graphique**, un par rôle : le **bas de la consolidation** (`consolidation_low`, touche B) et un **support plus large**, si besoin (`wider`, touche L). L'un ne demande pas l'autre.
- **Même geste que la résistance** : deux clics, trait droit par séance prolongé jusqu'à D (« demain » dans le rejeu), chaque bout déplaçable. Le même réglage d'aimant sert aux trois traits : aimanté, un support se pose sur le **bas du corps**, min(Open, Close) ; libre, au prix exact du curseur. Chaque bout garde `snapped`.
- **Chaque trait porte son type** : `kind` vaut `resistance` ou `support`, `role` précise lequel des deux supports.
- **Rejeu** : un support est une marque (`kind: "support"`) de la dernière séance révélée. Retracé à la même séance, il remplace celui du même rôle ; à une séance plus tardive, il s'ajoute, et l'ancien reste enregistré : on sait quel support était en vue à chaque décision. Le graphique montre le dernier tracé de chaque rôle ; effacer sa marque fait revenir le précédent. Déplacer un bout vaut retracer.
- **Anticipation** : pendant la pose du stop, les supports restent affichés et l'écran donne la valeur du support à la séance suivante. Le stop n'est **pas** rempli d'après lui : aucune règle ne le dit.
- **Affichage** : une couleur à part, le support large en tirets.

Contrat demandé au moteur :

| Route | Ajout |
|---|---|
| `POST /lab/replays/{id}/marks` | `kind: "support"` avec `line` ; `line` porte `kind` (`resistance` par défaut, `support`) et, pour un support, `role` (`consolidation_low` ou `wider`). 422 si le type du trait ne va pas avec la marque, si le rôle manque ou est inconnu, si un point n'est pas révélé |
| `PUT /lab/drawn-lines/{session}/{instrument_id}` | `kind` et `role` facultatifs dans le corps, `resistance` par défaut ; un trait ne remplace que celui du même type et du même rôle |
| `GET /lab/drawn-lines` | `kind` et `role` (`null` pour une résistance) sur chaque trait ; les traits déjà enregistrés sont des résistances |
| `DELETE /lab/drawn-lines/{session}/{instrument_id}` | `?kind=support&role=…` ; sans eux, la résistance |

`shown_at` et `blind` valent pour un support comme pour la résistance.

**En attendant**, seule l'API factice garde les supports. L'API réelle n'a qu'un trait par graphique et refuse un champ inconnu : `LabApi.keepsSupports` y est faux, l'écran de la revue le dit et ne propose pas de les tracer, et rien n'est envoyé (un effacement sans type viserait la résistance).

## Contrat suivi en attendant (à remplacer par celui du moteur)

| Route | Rôle |
|---|---|
| `GET /lab/replays` | `{"items": [{id, instrument_id, ticker, year, sessions, revealed, status}]}`, `status` ∈ `new`, `started`, `done` |
| `GET /lab/replays/{id}` | L'état du rejeu (ci-dessous) |
| `POST /lab/replays/{id}/next` | Révèle une bougie : journalière, ou de 5 minutes si une séance intraday est ouverte. Rend l'état. 409 en fin de fenêtre, ou en fin de séance intraday sans décision |
| `POST /lab/replays/{id}/marks` | `{kind, session, line?, comment?, stop?, entry?}`, `kind` ∈ `consolidation_start`, `setup_ready`, `missed`, `anticipation`, `support`, `note`. Rend l'état. 422 pour une séance non révélée, un `setup_ready` sans trait ou hors de la dernière séance, un point du trait non révélé, une `anticipation` hors de la dernière séance, sans `stop` ou avec un stop au niveau de la clôture de la séance ou au-dessus |
| `DELETE /lab/replays/{id}/marks/{mark_id}` | Rend l'état. 409 si une séance intraday en dépend |
| `PUT /lab/replays/{id}/decision` | `{kind: "entry", time, price, stop}` ou `{kind: "no_entry", reason?}` sur la séance intraday ouverte, `reason` ∈ `false_breakout`, `low_rvol`, `gap_too_large`, `weak_market`, `other`. Rend l'état. 422 pour une bougie non révélée, un prix hors de la bougie, un stop au-dessus du prix, une raison inconnue |

État d'un rejeu :

```json
{
  "id": "…", "instrument_id": "…", "ticker": "CROX",
  "sessions": 40, "revealed": 12, "next_session": "2019-02-06", "done": false,
  "daily": [{"time": "2019-01-02", "open": 0, "high": 0, "low": 0, "close": 0, "volume": 0,
             "ma10": 0, "ma20": 0, "ma50": 0, "revealed_at": null}],
  "marks": [{"id": "…", "kind": "setup_ready", "session": "2019-02-05", "position": 12,
             "created_at": "…Z", "line": {"kind": "resistance", "start": {"date": "…", "price": 0, "snapped": true},
                                          "end": {"date": "…", "price": 0, "snapped": false}},
             "comment": ""},
            {"id": "…", "kind": "anticipation", "session": "2019-02-01", "position": 9,
             "created_at": "…Z", "stop": 0, "entry": "next_open", "comment": ""}],
  "intraday": {"session": "2019-02-06", "setup_mark_id": "…", "slots": 78,
               "bars": [{"time": "2019-02-06T14:30:00Z", "open": 0, "high": 0, "low": 0, "close": 0,
                         "volume": 0, "revealed_at": "…Z"}],
               "decision": {"kind": "entry", "time": "…Z", "price": 0, "stop": 0,
                            "revealed": 3, "created_at": "…Z"}}
}
```

- `daily` : le contexte (`revealed_at` nul), puis les `revealed` bougies de la fenêtre. Rien après.
- `snapped` d'un point du trait : vrai s'il a été aimanté sur le haut d'un corps, faux s'il a été posé librement au prix du curseur (amendement du 21/12 de l'ADR 0105). Facultatif à l'envoi, gardé tel quel.
- `position` d'une marque : nombre de bougies de la fenêtre révélées quand elle a été posée.
- `stop` et `entry` d'une anticipation : le stop posé par le propriétaire ; `entry` vaut `next_open` (seule valeur pour l'instant, prévue pour d'autres entrées de la stratégie A), `next_open` par défaut à l'envoi.
- `reason` d'un « pas d'entrée » : facultatif ; une nouvelle décision remplace la précédente, le serveur garde l'historique.
- `revealed` d'une décision : nombre de bougies de 5 minutes révélées quand elle a été prise.
- `slots` : 78 bougies une séance pleine, 42 une demi-séance.
- Prix à l'échelle de la séance courante, comme les graphiques de revue.

Questions tranchées par le propriétaire (D90, 21/12) : (a) rien n'est montré en 5 minutes après l'entrée ; (b) la séance en 5 minutes s'ouvre vide, 09:30 vient au premier → ; (c) plusieurs « setup prêt » par fenêtre, un par séance.

Validés par le propriétaire le 22/12 (proposés par l'application) : une seule anticipation par séance (la seconde remplace la première) ; stop d'une anticipation strictement sous la clôture de la séance marquée ; pas de séance en 5 minutes après une anticipation.

## Données fabriquées

`lib/core/api/lab/fabricated_replay_api.dart` joue le serveur : il tient les séries entières, ne rend que ce qui est révélé, horodate avec une horloge injectée et passe par le JSON du contrat, lu par les mêmes modèles que l'API réelle. Les bougies sont tirées d'une graine fixe (impulsion, consolidation, cassure), les bougies de 5 minutes tirées de la bougie journalière (ouverture, plus haut, plus bas, clôture respectés). Elles ne servent qu'à l'API factice (`--dart-define=NOAM_API=fixtures`) ; `HttpNoamApi` répond « pas encore servi » jusqu'à la route du moteur.

## Conséquences

- Écran : `lib/features/blind_replay/` ; modèles `lib/core/api/lab/replay_models.dart`.
- Le graphique journalier est celui de la revue (`SetupChartView`, `ResistanceChart`), avec des marques sous les bougies ; le graphique de 5 minutes est nouveau.
- Les tests vérifient qu'aucune bougie future n'est lue ni montrée, à chaque pas.

## Alternatives écartées

- **Envoyer la fenêtre entière et la cacher dans l'application** : rien ne prouverait au serveur ce qui a été vu, et un outil de développement du navigateur la montrerait.
- **Défilement libre dans le passé avec un curseur** : le graphique montre déjà tout le passé ; un curseur ajouterait un état sans rien apprendre de plus.
