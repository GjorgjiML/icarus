// Icarus Pango addition — Apache-2.0
//
// The Replays tab lists videos that already have an analysis cache. The cache
// stays outside the Icarus library. Opening one loads that cache, so the
// video and its transcript line up without running the sidecar again.

import 'dart:io';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/model/vod_id.dart';
import 'package:path/path.dart' as p;

class VodHistoryEntry {
  const VodHistoryEntry({
    required this.videoPath,
    required this.map,
    required this.durationMs,
    required this.rounds,
    required this.lines,
    required this.analyzedAt,
    required this.videoExists,
  });

  final String videoPath;
  final String map;
  final int durationMs;
  final int rounds;
  final int lines;
  final DateTime analyzedAt;
  final bool videoExists;

  String get fileName => p.basename(videoPath);

  bool get transcribed => lines > 0;
}

/// Newest analysis first. A folder with no analysis.json, or one this app
/// cannot read, is left out.
Future<List<VodHistoryEntry>> listVodHistory({String? root}) async {
  final dir = Directory(root ?? analysesRoot());
  if (!await dir.exists()) return const [];
  final entries = <VodHistoryEntry>[];
  await for (final entity in dir.list(followLinks: false)) {
    if (entity is! Directory) continue;
    final file = File(p.join(entity.path, 'analysis.json'));
    if (!await file.exists()) continue;
    final Analysis analysis;
    try {
      analysis = Analysis.parse(await file.readAsString());
    } catch (_) {
      continue;
    }
    final stat = await file.stat();
    entries.add(VodHistoryEntry(
      videoPath: analysis.vod.path,
      map: analysis.map,
      durationMs: analysis.vod.durationMs,
      rounds: analysis.rounds.length,
      lines: analysis.segments.length,
      analyzedAt: stat.modified,
      videoExists: await File(analysis.vod.path).exists(),
    ));
  }
  entries.sort((a, b) => b.analyzedAt.compareTo(a.analyzedAt));
  return entries;
}

final vodHistoryProvider = FutureProvider<List<VodHistoryEntry>>(
  (ref) => listVodHistory(),
);

String formatVodDuration(int durationMs) {
  final total = durationMs ~/ 1000;
  final hours = total ~/ 3600;
  final minutes = (total % 3600) ~/ 60;
  final seconds = total % 60;
  final clock =
      '${minutes.toString().padLeft(2, '0')}:${seconds.toString().padLeft(2, '0')}';
  if (hours == 0) return clock;
  return '$hours:$clock';
}
