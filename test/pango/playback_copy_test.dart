// Icarus Pango addition — Apache-2.0

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/pango/match_review/match_review_session.dart';
import 'package:icarus/pango/model/vod_id.dart';
import 'package:path/path.dart' as p;

import 'fakes.dart';

void main() {
  late Directory dir;
  late String vod;
  late String root;

  setUp(() {
    dir = Directory.systemTemp.createTempSync('pango-copy-');
    vod = p.join(dir.path, 'scrim.ts');
    File(vod).writeAsBytesSync(List.filled(2048, 3));
    root = p.join(dir.path, 'analyses');
  });
  tearDown(() => dir.deleteSync(recursive: true));

  MatchReviewSession session({String? reason}) => MatchReviewSession.pending(
        AnalyzeRequest(vodPath: vod, map: 'haven'),
        durationMs: 1000,
        playbackCopyReason: reason,
      );

  test('a copy made before is found in the analysis dir', () async {
    final copy = File(p.join(
        analysisDirFor(await computeVodId(vod), root: root), playbackCopyName))
      ..createSync(recursive: true)
      ..writeAsBytesSync([1, 2, 3]);
    expect(await existingPlaybackCopy(vod, root: root), copy.path);
    expect(await session().playbackCopy(root: root), copy.path);
  });

  test('no copy and no reason: the original plays', () async {
    final started = <FakeProcess>[];
    expect(await session().playbackCopy(root: root, client: fakeClient(started)),
        isNull);
    expect(started, isEmpty);
  });

  test('asks the sidecar for a copy when the probe suggested one', () async {
    final started = <FakeProcess>[];
    final pending = session(reason: 'mpeg2video video is decoded on the CPU')
        .playbackCopy(root: root, client: fakeClient(started));
    while (started.isEmpty || started.single.requests.isEmpty) {
      await Future<void>.delayed(const Duration(milliseconds: 5));
    }
    final request = started.single.requests.single;
    expect(request['method'], 'make_proxy');
    expect(request['params'], {'path': vod, 'cacheDir': root});
    started.single.send({
      'id': request['id'],
      'result': {'path': 'C:/cache/proxy.mp4', 'encoder': 'h264_nvenc'},
    });
    expect(await pending, 'C:/cache/proxy.mp4');
  });

  test('a failed copy leaves the original playing', () async {
    final started = <FakeProcess>[];
    final pending = session(reason: 'this container seeks slowly')
        .playbackCopy(root: root, client: fakeClient(started));
    while (started.isEmpty || started.single.requests.isEmpty) {
      await Future<void>.delayed(const Duration(milliseconds: 5));
    }
    started.single.send({
      'id': started.single.requests.single['id'],
      'error': {'code': 'PROXY_FAILED', 'message': 'x', 'userMessage': 'y'},
    });
    expect(await pending, isNull);
  });
}
