import 'package:flutter/services.dart';

import 'file_saver.dart';

FileSaver platformFileSaver() => _ClipboardSaver();

/// Outside the browser (tests, desktop before P3): the text goes to the clipboard.
class _ClipboardSaver implements FileSaver {
  @override
  Future<String> saveText(String fileName, String text, {String mimeType = 'text/plain'}) async {
    await Clipboard.setData(ClipboardData(text: text));
    return 'Téléchargement indisponible ici : contenu de $fileName copié dans le presse-papiers.';
  }
}
