# Installer Flutter (Windows) et lancer l'application

Guide de la tâche P1-15. Il décrit l'installation telle qu'elle est faite sur le poste de
développement : SDK dézippé dans `N:\dev`, cache des paquets sur le même disque.

## Version figée

| Outil | Version |
|---|---|
| Flutter | **3.50.3** (canal stable, révision `493b58a7f9`) |
| Dart | 3.14.3 (fourni avec Flutter) |
| DevTools | 2.61.0 |

La version est figée à deux endroits, à changer ensemble :

1. `app/pubspec.yaml`, `environment.flutter: 3.50.3` : `flutter pub get` refuse une autre
   version de Flutter ;
2. ce document.

La CI GitHub (job « Flutter ») lit la version dans `app/pubspec.yaml`
(`flutter-version-file`) : elle n'a pas de troisième copie.

## 1. Installer le SDK

1. Télécharger l'archive de Flutter 3.50.3 pour Windows (canal stable) depuis la page des
   versions : <https://docs.flutter.dev/install/archive>.
2. La dézipper dans `N:\dev` : le SDK se trouve alors dans `N:\dev\flutter`. Éviter les
   chemins avec espaces ou caractères spéciaux, et les dossiers protégés (`C:\Program Files`).
3. Ajouter `N:\dev\flutter\bin` au `PATH` de l'utilisateur.
4. Mettre le cache des paquets Dart sur le même disque : variable d'utilisateur
   `PUB_CACHE=N:\dev\pub-cache`.

En PowerShell (une fois, puis ouvrir un **nouveau** terminal) :

```powershell
[Environment]::SetEnvironmentVariable('PUB_CACHE', 'N:\dev\pub-cache', 'User')
$path = [Environment]::GetEnvironmentVariable('Path', 'User')
[Environment]::SetEnvironmentVariable('Path', "$path;N:\dev\flutter\bin", 'User')
```

Vérifier :

```powershell
flutter --version   # Flutter 3.50.3 • channel stable … • Dart 3.14.3 • DevTools 2.61.0
$env:PUB_CACHE      # N:\dev\pub-cache
flutter config --no-analytics   # facultatif
```

## 2. `flutter doctor`

```powershell
flutter doctor
```

État attendu pour la P1 (cible web) :

| Élément | État | Utile en P1 ? |
|---|---|---|
| Flutter | OK | oui |
| Chrome | OK | oui : cible `-d chrome` |
| Windows | OK | non |
| Network resources | OK | oui (`pub get`) |
| Android toolchain | incomplet (cmdline-tools, licences) | non : mobile en P3 |
| Visual Studio (Build Tools 2019) | incomplet | non : seulement pour la cible Windows desktop |

Si Chrome n'est pas trouvé : définir `CHROME_EXECUTABLE` vers `chrome.exe`.

## 3. Lancer l'application

```powershell
cd app
flutter pub get
flutter run -d chrome          # ouvre Chrome en mode debug ; r = hot reload, q = quitter
```

L'application s'ouvre sur la liste des backtests. En P1-15 l'API n'existe pas encore : les
données viennent de l'**API factice** (fixtures JSON, `app/assets/fixtures/`), signalée dans le
menu par « API factice » et dans les pages par « données d'illustration ».

Autres commandes :

```powershell
flutter test                                   # tests unitaires et de widgets
flutter analyze                                # doit afficher « No issues found! »
dart format lib test tool                      # largeur 100 (analysis_options.yaml)
dart run tool/generate_fixtures.dart           # régénère les fixtures de l'API factice
flutter build web --release                    # build/web, servable par n'importe quel serveur statique
```

Pages utiles : `#/backtests` (liste des runs), `#/backtests/128` (résultats d'un run),
`#/labo/graphiques` (prototype Syncfusion contre Lightweight Charts, ADR 0018) ;
`#/labo/graphiques?stress=20000` lance le test de charge à l'ouverture.

## 4. Éditeur

VS Code avec l'extension **Flutter** (installe aussi **Dart**). Si l'extension ne trouve pas le
SDK, régler `dart.flutterSdkPath` sur `N:\dev\flutter` dans les réglages **utilisateur** (pas
dans `.vscode/settings.json` du dépôt : le chemin dépend du poste).

## 5. Points d'attention

- **Material hors du framework.** Depuis Flutter 3.47, Material est le paquet `material_ui` :
  importer `package:material_ui/material_ui.dart`, jamais `package:flutter/material.dart`
  (déprécié). Les dépendances actuelles (Riverpod, go_router, Syncfusion) sont déjà migrées ;
  une dépendance qui ne l'est pas demanderait `MaterialUiCompatibilityBridge`.
- **Polices embarquées.** Inter et JetBrains Mono sont dans `app/assets/fonts/` (licence SIL OFL,
  fichiers `OFL.txt` à côté) : aucune requête vers Google Fonts.
- **Changer de version de Flutter** : télécharger la nouvelle archive, remplacer
  `N:\dev\flutter`, puis mettre à jour `environment.flutter` dans `app/pubspec.yaml` et le
  tableau ci-dessus dans le même commit. La CI suit automatiquement.
