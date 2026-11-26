// Icarus Pango addition — Apache-2.0

import 'dart:io';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/model/vod_id.dart';
import 'package:path/path.dart' as p;

// The same vectors as sidecar/tests/test_ingest.py: byte i is (i * 7 + 3) % 251.
const smallId =
    'sha256:a68e8c085f4d896a5c301c48bf452eb0ac578781a02eb44b6ea9a11e39a79182';
const bigId =
    'sha256:edb893b51ecf4f50b042a10e597dc0936470208e4313e50700da75e5e9cb4061';

Uint8List pattern(int size) {
  final bytes = Uint8List(size);
  for (var i = 0; i < size; i++) {
    bytes[i] = (i * 7 + 3) % 251;
  }
  return bytes;
}

void main() {
  late Directory dir;

  setUp(() => dir = Directory.systemTemp.createTempSync('pango_vod_id'));
  tearDown(() => dir.deleteSync(recursive: true));

  test('matches the sidecar for a small file', () async {
    final f = File(p.join(dir.path, 'small.bin'))..writeAsBytesSync(pattern(1000));
    expect(await computeVodId(f.path), smallId);
  });

  test('matches the sidecar for a 40 MiB file, hashing only its ends',
      () async {
    final bytes = pattern(40 * 1024 * 1024);
    final f = File(p.join(dir.path, 'big.bin'))..writeAsBytesSync(bytes);
    expect(await computeVodId(f.path), bigId);
    bytes[20 * 1024 * 1024] ^= 0xff;
    f.writeAsBytesSync(bytes);
    expect(await computeVodId(f.path), bigId);
  });

  test('cache dir honours PANGO_ANALYSES_DIR and LOCALAPPDATA', () {
    expect(analysesRoot(environment: {'PANGO_ANALYSES_DIR': r'D:\cache'}),
        r'D:\cache');
    expect(analysesRoot(environment: {'LOCALAPPDATA': r'C:\Users\x\AppData\Local'}),
        p.join(r'C:\Users\x\AppData\Local', 'IcarusPango', 'analyses'));
    expect(analysisDirFor('sha256:abc', root: 'root'), p.join('root', 'abc'));
  });

  test('loads a cached analysis, or null when there is none', () async {
    final vod = File(p.join(dir.path, 'small.mp4'))..writeAsBytesSync(pattern(1000));
    final root = p.join(dir.path, 'analyses');
    expect(await loadCachedAnalysis(vod.path, root: root), isNull);
    final cache = Directory(analysisDirFor(smallId, root: root))
      ..createSync(recursive: true);
    File('sidecar/tests/fixtures/analysis_v1.json')
        .copySync(p.join(cache.path, 'analysis.json'));
    final a = await loadCachedAnalysis(vod.path, root: root);
    expect(a, isA<Analysis>());
    expect(a!.rounds, hasLength(3));
  });
}
