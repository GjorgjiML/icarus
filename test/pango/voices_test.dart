// Icarus Pango addition — Apache-2.0

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/pango/voices.dart';
import 'package:path/path.dart' as p;

void main() {
  test('forget voices deletes the local folder', () async {
    final root = await Directory.systemTemp.createTemp('pango_voices');
    addTearDown(() async {
      if (await root.exists()) await root.delete(recursive: true);
    });
    final env = {'LOCALAPPDATA': root.path};
    final dir = Directory(voicesDir(environment: env));
    await dir.create(recursive: true);
    await File(p.join(dir.path, 'speaker.json')).writeAsString('{}');
    await forgetVoices(environment: env);
    expect(await dir.exists(), isFalse);
  });
}
