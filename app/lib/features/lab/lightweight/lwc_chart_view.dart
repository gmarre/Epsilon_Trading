// TradingView Lightweight Charts in Flutter web, behind a platform view.
// Other targets (VM tests, mobile) get a placeholder.
export 'lwc_chart_view_stub.dart' if (dart.library.js_interop) 'lwc_chart_view_web.dart';
export 'lwc_spec.dart';
