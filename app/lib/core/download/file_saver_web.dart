import 'dart:js_interop';

import 'package:web/web.dart' as web;

import 'file_saver.dart';

FileSaver platformFileSaver() => _BrowserSaver();

/// A download through a temporary link to a Blob.
class _BrowserSaver implements FileSaver {
  @override
  Future<String> saveText(String fileName, String text, {String mimeType = 'text/plain'}) async {
    final blob = web.Blob([text.toJS].toJS, web.BlobPropertyBag(type: '$mimeType;charset=utf-8'));
    final url = web.URL.createObjectURL(blob);
    final link = web.HTMLAnchorElement()
      ..href = url
      ..download = fileName;
    web.document.body!.append(link);
    link.click();
    link.remove();
    web.URL.revokeObjectURL(url);
    return '$fileName téléchargé.';
  }
}
