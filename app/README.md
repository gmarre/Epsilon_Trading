# Application Epsilon Trading (Flutter)

Application web (P1) puis mobile (P3) de NOAM. Installation, version figée de Flutter et
commandes : [`docs/SETUP_FLUTTER.md`](../docs/SETUP_FLUTTER.md).

```powershell
flutter pub get
flutter run -d chrome                                 # sur l'API locale (lancer `noam serve`)
flutter run -d chrome --dart-define=NOAM_API=fixtures # sur l'API factice (illustration)
flutter test ; flutter analyze
```

Par défaut, l'application lit l'API locale `http://127.0.0.1:8000` (`cd backend ; uv run noam
serve`). Après un changement de l'API (ADR 0019) :

```powershell
cd backend ; uv run noam openapi            # app/openapi.json
cd ../app ; dart run tool/generate_api_client.dart ; dart format lib/core/api/generated
```

- `lib/core/` : API (`NoamApi`, `HttpNoamApi` et son client généré, l'API factice), thème (`NoamColors`), routage, coque
  responsive, graphiques (Syncfusion, ADR 0018), widgets communs.
- `lib/features/<écran>/{data,presentation}` : un dossier par écran (`runs`, `lab`).
- `assets/fixtures/` : JSON de l'API factice et leur contrat provisoire (README).
- `tool/generate_fixtures.dart` : régénère ces fixtures (données d'illustration).

## Design system et maquettes

Référence : [`docs/design/DESIGN_SYSTEM.md`](../docs/design/DESIGN_SYSTEM.md). Les couleurs passent
toutes par `NoamColors` (gain bleu, perte orange, toujours avec un signe), les nombres et dates
par `Fr` (virgule décimale, `JJ/MM/AAAA`, heures de marché suivies de `NY`), les chiffres des
tableaux et des KPI en JetBrains Mono à chasse fixe. Menu latéral de 210 px à partir de 900 px,
tiroir en dessous ; cibles de 44 px pour les actions principales. Le thème choisi est mémorisé
(`SettingsStore`, stockage local du navigateur).

| Écran | Route | Maquette | État |
|---|---|---|---|
| Liste des runs | `/runs` | — (règles des tableaux) | P1-15 |
| Résultats d'un backtest | `/runs/:id` | `Main.dc.html`, `Clair.dc.html` | P1-15, complété en P1-16 |
| Marché et entonnoir | `/market` | `Entonnoir.dc.html` | P1-16, sur fixtures |
| Stratégie, réglages sans YAML | `/strategies/:id` | `Strategie.dc.html` | P1-16 ; enregistrement par l'API en P1-14 |
| Lancer un backtest, progression | `/runs/new` | `Lancement.dc.html` | P1-16 ; sur l'API en P1-14 |
| Comparaison de runs | `/compare` | `Comparaison.dc.html` | P1-16, sur fixtures |
| Données | `/data` | `Donnees.dc.html` | P1-16, sur fixtures |
| Diagnostic | `/runs/:id/diagnostic` | `Diagnostic.dc.html` | P1-18 |
| Mobile | — | `Mobile.dc.html` | P2+ |
