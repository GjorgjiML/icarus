// Icarus Pango addition — Apache-2.0

import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/pango/match_review/vod_history_strip.dart';
import 'package:icarus/pango/model/vod_history.dart';
import 'package:icarus/pango/pango_strings.dart';
import 'package:path/path.dart' as p;

void main() {
  late Directory dir;

  setUp(() => dir = Directory.systemTemp.createTempSync('pango_vod_history'));
  tearDown(() => dir.deleteSync(recursive: true));

  test('lists analyzed videos newest first and skips a cache it cannot read',
      () async {
    final video = File(p.join(dir.path, 'haven.mp4'))..writeAsStringSync('x');
    final older = Directory(p.join(dir.path, 'analyses', 'old'))
      ..createSync(recursive: true);
    final newer = Directory(p.join(dir.path, 'analyses', 'new'))
      ..createSync(recursive: true);
    final broken = Directory(p.join(dir.path, 'analyses', 'bad'))
      ..createSync(recursive: true);
    Directory(p.join(dir.path, 'analyses', 'empty')).createSync();
    File(p.join(older.path, 'analysis.json'))
      ..writeAsStringSync(_analysis(video.path, lines: 2))
      ..setLastModifiedSync(DateTime(2026, 1, 1));
    File(p.join(newer.path, 'analysis.json'))
      ..writeAsStringSync(_analysis(r'D:\gone.mp4', lines: 0, map: 'sunset'))
      ..setLastModifiedSync(DateTime(2026, 6, 1));
    File(p.join(broken.path, 'analysis.json')).writeAsStringSync('{');

    final entries = await listVodHistory(root: p.join(dir.path, 'analyses'));

    expect(entries, hasLength(2));
    expect(entries.first.fileName, 'gone.mp4');
    expect(entries.first.map, 'sunset');
    expect(entries.first.transcribed, isFalse);
    expect(entries.first.videoExists, isFalse);
    expect(entries.first.rounds, 1);
    expect(entries.last.fileName, 'haven.mp4');
    expect(entries.last.lines, 2);
    expect(entries.last.videoExists, isTrue);
    expect(formatVodDuration(2617000), '43:37');
  });

  testWidgets('the Replays row shows a transcribed video', (tester) async {
    final entry = VodHistoryEntry(
      videoPath: r'C:\vods\scrim haven.mp4',
      map: 'haven',
      durationMs: 90000,
      rounds: 24,
      lines: 12,
      analyzedAt: DateTime(2026, 6, 1),
      videoExists: true,
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          vodHistoryProvider.overrideWith((ref) async => [entry]),
        ],
        child: const MaterialApp(home: Scaffold(body: VodHistoryStrip())),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text(PangoStrings.videos), findsOneWidget);
    expect(find.text('scrim haven.mp4'), findsOneWidget);
    expect(find.textContaining('12 lines'), findsOneWidget);
    expect(find.textContaining('Haven'), findsOneWidget);
  });
}

String _analysis(String path, {required int lines, String map = 'haven'}) {
  final segments = [
    for (var i = 0; i < lines; i++)
      '{"id":"s$i","round":0,"vodStartMs":1,"vodEndMs":2,"text":"hi","rawText":"hi","confidence":0.8,"source":"asr"}',
  ].join(',');
  return '''
{
  "schemaVersion": 1,
  "vod": {"path": ${jsonString(path)}, "id": "sha256:abc", "durationMs": 2617000},
  "map": "$map",
  "rounds": [
    {"index": 0, "number": 1, "half": 1, "vodStartMs": 0, "vodEndMs": 1000,
     "scoreBefore": {"ally": 0, "enemy": 0}, "source": "cv", "confidence": 1}
  ],
  "transcript": {"asrModel": "large-v3", "segments": [$segments]}
}
''';
}

String jsonString(String value) => '"${value.replaceAll(r'\', r'\\')}"';
