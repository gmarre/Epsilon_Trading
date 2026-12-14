import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'file_saver_stub.dart' if (dart.library.js_interop) 'file_saver_web.dart' as platform;

/// Saves a text file on the user's machine (a browser download on the web).
abstract interface class FileSaver {
  /// Returns a short French sentence saying what happened.
  Future<String> saveText(String fileName, String text, {String mimeType = 'text/plain'});
}

final fileSaverProvider = Provider<FileSaver>((ref) => platform.platformFileSaver());
