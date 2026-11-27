// Icarus Pango addition — Apache-2.0
//
// Voice profiles live under %LOCALAPPDATA%\IcarusPango\voices. Forget voices
// deletes that folder. Nothing is uploaded.

import 'dart:io';

import 'package:path/path.dart' as p;

String voicesDir({Map<String, String>? environment}) {
  final env = environment ?? Platform.environment;
  final base = env['LOCALAPPDATA'] ??
      p.join(env['HOME'] ?? env['USERPROFILE'] ?? '.', '.local', 'share');
  return p.join(base, 'IcarusPango', 'voices');
}

Future<void> forgetVoices({Map<String, String>? environment}) async {
  final dir = Directory(voicesDir(environment: environment));
  if (await dir.exists()) await dir.delete(recursive: true);
}
