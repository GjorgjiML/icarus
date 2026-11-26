// Icarus Pango addition — Apache-2.0

import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/pango/model/analysis.dart';

/// Shared with the sidecar's pydantic tests, so both sides read one file.
const fixturePath = 'sidecar/tests/fixtures/analysis_v1.json';

Map<String, dynamic> fixture() =>
    jsonDecode(File(fixturePath).readAsStringSync()) as Map<String, dynamic>;

void main() {
  test('reads the shared v1 fixture', () {
    final a = Analysis.fromJson(fixture());
    expect(a.schemaVersion, 1);
    expect(a.map, 'haven');
    expect(a.vod.durationMs, 2617000);
    expect(a.vod.audioTracks.single.codec, 'aac');
    expect(a.rounds.map((r) => r.number), [1, 2, 3]);
    final first = a.rounds.first;
    expect(first.side, RoundSide.attack);
    expect(first.sideSource, 'user');
    expect(first.winner, RoundWinner.enemy);
    expect(first.vodBuyEndMs, 97500);
    expect(first.scoreBefore.enemy, 0);
    expect(first.confidence, 1.0);
    expect(first.source, 'cv');
    expect(a.segments, hasLength(3));
    final fixed = a.segments[2];
    expect(fixed.text, 'Phoenix CT 2 C');
    expect(fixed.rawText, 'Fenix CT 2 C');
    expect(fixed.corrections.single.from, 'Fenix');
    expect(fixed.corrections.single.rule, 'misheard');
    expect(a.segments.first.words.single.p, 0.81);
    expect(a.quality!.warnings, ['round 3: barrier drop not seen']);
  });

  test('missing optional fields are fine', () {
    final a = Analysis.fromJson(fixture());
    final third = a.rounds[2];
    expect(third.side, isNull);
    expect(third.winner, isNull);
    expect(third.vodBuyEndMs, isNull);

    final bare = fixture()
      ..remove('transcript')
      ..remove('quality');
    final b = Analysis.fromJson(bare);
    expect(b.transcript, isNull);
    expect(b.segments, isEmpty);
  });

  test('unknown fields and values are ignored', () {
    final json = fixture();
    json['futureTopLevel'] = {'x': 1};
    (json['rounds'] as List).first['buyType'] = 'pistol';
    (json['rounds'] as List).first['side'] = 'spectator';
    final a = Analysis.fromJson(json);
    expect(a.rounds.first.side, isNull);
    expect(a.rounds, hasLength(3));
  });

  test('a newer major schema is refused with a plain message', () {
    final json = fixture()..['schemaVersion'] = 2;
    expect(
        () => Analysis.fromJson(json),
        throwsA(isA<UnsupportedAnalysisVersion>()
            .having((e) => e.version, 'version', 2)
            .having((e) => e.userMessage, 'userMessage', contains('newer version'))));
  });
}
