// Icarus Pango addition — Apache-2.0

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/pango/match_review/match_review_session.dart';
import 'package:icarus/pango/model/analysis.dart';

import 'analysis_test.dart' show fixturePath;
import 'fakes.dart';

Map<String, dynamic> roundJson(int index, int start) => {
      'index': index, 'number': index + 1, 'half': 1, 'vodStartMs': start,
      'vodEndMs': start + 80000, 'scoreBefore': {'ally': 0, 'enemy': index},
      'source': 'cv', 'confidence': 0.9,
    };

Map<String, dynamic> segmentJson(String id, int round, int start) => {
      'id': id, 'round': round, 'vodStartMs': start, 'vodEndMs': start + 900,
      'text': 'rotate B', 'rawText': 'rotate B', 'confidence': 0.8,
    };

void main() {
  Future<void> settle() => Future<void>.delayed(Duration.zero);

  const request = AnalyzeRequest(
    vodPath: 'a.mp4',
    map: 'haven',
    startingSide: RoundSide.defense,
    allowDownload: true,
  );

  test('the request carries only what was chosen', () {
    expect(request.toParams(), {
      'vodPath': 'a.mp4',
      'map': 'haven',
      'startingSide': 'defense',
      'options': {'asrPreset': 'accurate', 'allowDownload': true},
    });
    expect(const AnalyzeRequest(vodPath: 'b.mp4', map: 'bind').toParams(),
        isNot(contains('startingSide')));
  });

  test('fills in live: rounds, then comms round by round, then the file', () async {
    final started = <FakeProcess>[];
    final session = MatchReviewSession.pending(request, durationMs: 400000);
    var notified = 0;
    session.addListener(() => notified++);
    final done = session.run(fakeClient(started));
    await settle();
    final process = started.single;
    final id = process.requests.single['id'];
    expect(process.requests.single['method'], 'analyze');
    expect(session.running, isTrue);

    process
      ..send({'id': id, 'event': 'progress', 'stage': 'rounds', 'pct': 0.4, 'message': 'Reading'})
      ..send({'id': id, 'event': 'round', 'round': roundJson(1, 160000)})
      ..send({'id': id, 'event': 'round', 'round': roundJson(0, 50000)});
    await settle();
    expect(session.progress!.stage, 'rounds');
    expect(session.rounds.map((r) => r.number), [1, 2]);
    expect(session.hasRounds, isTrue);
    expect(session.transcribedRounds, isEmpty);

    process.send({
      'id': id, 'event': 'segments', 'round': 1,
      'segments': [segmentJson('r1s1', 1, 170000), segmentJson('r1s0', 1, 165000)],
    });
    process.send({
      'id': id, 'event': 'segments', 'round': 0,
      'segments': [segmentJson('r0s0', 0, 60000)],
    });
    await settle();
    expect(session.segments.map((s) => s.id), ['r0s0', 'r1s0', 'r1s1']);
    expect(session.segmentsFor(1).map((s) => s.id), ['r1s0', 'r1s1']);
    expect(session.transcribedRounds, {0, 1});

    // A resumed run re-sends a round's comms; they replace, not duplicate.
    process.send({
      'id': id, 'event': 'segments', 'round': 0,
      'segments': [segmentJson('r0s0', 0, 60000)],
    });
    await settle();
    expect(session.segments, hasLength(3));

    process.send({'id': id, 'result': {'path': File(fixturePath).absolute.path}});
    await done;
    expect(session.running, isFalse);
    expect(session.finished, isTrue);
    // The saved analysis is the final word.
    expect(session.rounds, hasLength(3));
    expect(session.segments, hasLength(3));
    expect(session.warnings, ['round 3: barrier drop not seen']);
    expect(notified, greaterThan(4));
  });

  test('a failure is kept for the screen, and retry runs again', () async {
    final started = <FakeProcess>[];
    final session = MatchReviewSession.pending(request, durationMs: 1000);
    final first = session.run(fakeClient(started));
    await settle();
    final process = started.single;
    process.log('Traceback: something broke');
    process.send({
      'id': process.requests.single['id'],
      'error': {'code': 'FFMPEG_MISSING', 'message': 'not found', 'userMessage': 'ffmpeg is missing.'},
    });
    await first;
    expect(session.failure!.userMessage, 'ffmpeg is missing.');
    expect(session.running, isFalse);
    expect(session.finished, isFalse);
    expect(session.log.single, contains('Traceback'));

    final second = session.retry();
    await settle();
    expect(session.failure, isNull);
    expect(process.requests, hasLength(2));
    process.send({'id': process.requests.last['id'], 'result': <String, dynamic>{}});
    await second;
    expect(session.finished, isTrue);
  });

  test('cancel asks the sidecar to stop this run', () async {
    final started = <FakeProcess>[];
    final session = MatchReviewSession.pending(request, durationMs: 1000);
    final done = session.run(fakeClient(started));
    await settle();
    await session.cancel();
    await settle();
    final process = started.single;
    final runId = process.requests.first['id'];
    expect(process.requests.last['method'], 'cancel');
    expect(process.requests.last['params'], {'id': runId});
    process.send({
      'id': runId,
      'error': {'code': 'CANCELLED', 'message': 'cancelled', 'userMessage': 'Analysis was cancelled.'},
    });
    await done;
    expect(session.failure!.cancelled, isTrue);
  });

  test('a cached analysis is complete from the start', () {
    final analysis = Analysis.parse(File(fixturePath).readAsStringSync());
    final session = MatchReviewSession.fromAnalysis('x.mp4', analysis);
    expect(session.finished, isTrue);
    expect(session.hasTranscript, isTrue);
    expect(session.transcribedRounds, {0, 1, 2});
    expect(session.durationMs, 2617000);
    expect(session.map, 'haven');
  });
}
