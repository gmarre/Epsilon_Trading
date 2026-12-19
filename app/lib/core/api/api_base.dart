/// Where the application finds the backend (DEP-01 point 10).
///
/// `--dart-define=API_BASE_URL=...` gives the address: absolute
/// (`http://127.0.0.1:8000`, the default, for `noam serve` on the same PC) or relative to
/// the page (`/api` on the VPS, where Caddy serves the page and the API on the same
/// origin and strips `/api`).
library;

const apiBaseUrlSetting = String.fromEnvironment(
  'API_BASE_URL',
  defaultValue: 'http://127.0.0.1:8000',
);

/// The absolute address of the API: [setting] as is when it names a scheme, else
/// resolved against [page] (the address of the page, `Uri.base` on the web).
Uri resolveApiBase(String setting, Uri page) {
  final given = Uri.parse(setting.trim());
  final b = given.hasScheme ? given : page.resolveUri(given);
  return Uri(
    scheme: b.scheme,
    userInfo: b.userInfo,
    host: b.host,
    port: b.hasPort ? b.port : null,
    path: b.path.replaceAll(RegExp(r'/+$'), ''),
  );
}

/// The WebSocket address of [path] under [base]: `wss` when the API is reached over
/// `https`, `ws` otherwise, with the same host, port and prefix.
Uri socketUri(Uri base, String path) => base.replace(
  scheme: base.scheme == 'https' ? 'wss' : 'ws',
  path: '${base.path.replaceAll(RegExp(r'/+$'), '')}$path',
);

/// Whether [base] is this machine: the messages then say `noam serve`.
bool isLoopback(Uri base) =>
    base.host == '127.0.0.1' ||
    base.host == 'localhost' ||
    base.host == '::1' ||
    base.host == '[::1]';
