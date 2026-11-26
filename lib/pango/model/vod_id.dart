// Icarus Pango addition — Apache-2.0
//
// The VOD id and analysis cache location, computed exactly as the sidecar
// does (sidecar/src/pango_sidecar/pipeline/ingest.py) so a VOD analysed once
// opens straight from its cache without starting the sidecar.

import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:path/path.dart' as p;

const vodIdChunk = 16 * 1024 * 1024;

/// sha256 over "<size>\n" plus the first and last 16 MiB (the whole file
/// once when it is 32 MiB or smaller), as "sha256:<hex>".
Future<String> computeVodId(String path) async {
  final file = await File(path).open();
  try {
    final size = await file.length();
    final chunks = <List<int>>['$size\n'.codeUnits];
    if (size <= 2 * vodIdChunk) {
      chunks.add(await file.read(size));
    } else {
      chunks.add(await file.read(vodIdChunk));
      await file.setPosition(size - vodIdChunk);
      chunks.add(await file.read(vodIdChunk));
    }
    final sink = _DigestSink();
    final input = sha256.startChunkedConversion(sink);
    for (final chunk in chunks) {
      input.add(chunk);
    }
    input.close();
    return 'sha256:${sink.value}';
  } finally {
    await file.close();
  }
}

class _DigestSink implements Sink<Digest> {
  late Digest value;

  @override
  void add(Digest data) => value = data;

  @override
  void close() {}
}

/// %LOCALAPPDATA%\IcarusPango\analyses, or PANGO_ANALYSES_DIR when set (the
/// sidecar honours the same variable).
String analysesRoot({Map<String, String>? environment}) {
  final env = environment ?? Platform.environment;
  final override = env['PANGO_ANALYSES_DIR'];
  if (override != null && override.isNotEmpty) return override;
  final base = env['LOCALAPPDATA'] ??
      p.join(env['HOME'] ?? env['USERPROFILE'] ?? '.', '.local', 'share');
  return p.join(base, 'IcarusPango', 'analyses');
}

String analysisDirFor(String vodId, {String? root}) =>
    p.join(root ?? analysesRoot(), vodId.replaceFirst('sha256:', ''));

/// The cached analysis for [vodPath], or null when it was never analysed.
/// Throws [UnsupportedAnalysisVersion] for a cache from a newer app.
Future<Analysis?> loadCachedAnalysis(String vodPath, {String? root}) async {
  final file = File(p.join(
      analysisDirFor(await computeVodId(vodPath), root: root), 'analysis.json'));
  if (!await file.exists()) return null;
  return Analysis.parse(await file.readAsString());
}
