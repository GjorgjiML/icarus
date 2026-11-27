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
    expect(a.comms, isNull);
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

  test('reads the shared v2 fixture, including a failed and a silent round', () {
    const path = 'sidecar/tests/fixtures/analysis_v2.json';
    final json =
        jsonDecode(File(path).readAsStringSync()) as Map<String, dynamic>;
    final a = Analysis.fromJson(json);
    expect(a.schemaVersion, 2);
    final comms = a.comms!;
    expect(comms.status, 'partial');
    expect(comms.promptVersion, 'comms-2');
    expect(comms.family, 'qwen');
    final scored = comms.rounds[0];
    expect(scored.score, 45);
    expect(scored.subScores!['callAccuracy'], isNull);
    expect(scored.issues.single.quote, "they're there");
    expect(scored.issues.single.betterCall, 'two A Long');
    expect(scored.goodMoments.single.type, 'good_plan');
    expect(comms.rounds[1].status, 'failed');
    expect(comms.rounds[1].score, isNull);
    expect(comms.rounds[2].summary, 'Nobody spoke this round.');
    final rollup = comms.match!;
    expect(rollup.averageScore, 45);
    expect(rollup.worstRounds, [0]);
    expect(rollup.lost.rounds, 1);
    expect(rollup.won.rounds, 0);
    expect(rollup.attack.averageScore, 45);
    expect(rollup.speakers.first.speaker, 'Speaker 1');
    expect(rollup.coach.first.type, 'vague_call');
    expect(rollup.issueCounts['vague_call'], 1);
  });

  test('a newer major schema is refused with a plain message', () {
    final json = fixture()..['schemaVersion'] = 3;
    expect(
        () => Analysis.fromJson(json),
        throwsA(isA<UnsupportedAnalysisVersion>()
            .having((e) => e.version, 'version', 3)
            .having((e) => e.userMessage, 'userMessage', contains('newer version'))));
  });
}
