# Application Epsilon Trading (Flutter)

Application web (P1) puis mobile (P3) de NOAM. Installation, version figée de Flutter et
commandes : [`docs/SETUP_FLUTTER.md`](../docs/SETUP_FLUTTER.md).

```powershell
flutter pub get
flutter run -d chrome
flutter test ; flutter analyze
```

- `lib/core/` : API (`NoamApi` et l'API factice), thème (`NoamColors`), routage, coque
  responsive, graphiques (Syncfusion, ADR 0018), widgets communs.
- `lib/features/<écran>/{data,presentation}` : un dossier par écran (`runs`, `lab`).
- `assets/fixtures/` : JSON de l'API factice et leur contrat provisoire (README).
- `tool/generate_fixtures.dart` : régénère ces fixtures (données d'illustration).
