// Icarus Pango addition — Apache-2.0

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/pango/sidecar/sidecar_client.dart';

class FakeProcess implements Process {
  FakeProcess() {
    _stdinController.stream
        .transform(utf8.decoder)
        .transform(const LineSplitter())
        .listen((line) => requests.add(jsonDecode(line) as Map<String, dynamic>));
  }

  final _stdoutController = StreamController<List<int>>();
  final _stderrController = StreamController<List<int>>();
  final _stdinController = StreamController<List<int>>();
  final _exit = Completer<int>();
  late final IOSink _stdin = IOSink(_stdinController);
  final requests = <Map<String, dynamic>>[];

  void send(Map<String, dynamic> message) =>
      _stdoutController.add(utf8.encode('${jsonEncode(message)}\n'));

  void sendRaw(String line) => _stdoutController.add(utf8.encode('$line\n'));

  void crash(int code) => _exit.complete(code);

  @override
  Stream<List<int>> get stdout => _stdoutController.stream;

  @override
  Stream<List<int>> get stderr => _stderrController.stream;

  @override
  IOSink get stdin => _stdin;

  @override
  Future<int> get exitCode => _exit.future;

  @override
  int get pid => 42;

  @override
  bool kill([ProcessSignal signal = ProcessSignal.sigterm]) {
    if (!_exit.isCompleted) _exit.complete(-1);
    return true;
  }
}

const command = SidecarCommand('uv', ['run', 'pango-sidecar']);

const roundJson = {
  'index': 0, 'number': 1, 'half': 1, 'vodStartMs': 1000, 'vodEndMs': 90000,
  'scoreBefore': {'ally': 0, 'enemy': 0}, 'source': 'cv', 'confidence': 0.9,
};

const segmentJson = {
  'id': 'r0s0', 'round': 0, 'vodStartMs': 2000, 'vodEndMs': 3000,
  'text': '2 B', 'rawText': 'two b', 'confidence': 0.8,
  'corrections': [
    {'from': 'two', 'to': '2', 'rule': 'numbers'}
  ],
};

void main() {
  late List<FakeProcess> started;
  late SidecarClient client;

  setUp(() {
    started = [];
    client = SidecarClient(command, start: (exe, args, {workingDirectory}) async {
      expect(exe, 'uv');
      final process = FakeProcess();
      started.add(process);
      return process;
    });
  });

  Future<void> settle() => Future<void>.delayed(Duration.zero);

  test('streams progress, rounds and segments, then the result', () async {
    final req = client.request('analyze', {'vodPath': 'a.mp4', 'map': 'haven'});
    final events = <SidecarEvent>[];
    final done = req.events.forEach(events.add);
    await settle();
    final process = started.single;
    expect(process.requests.single,
        {'id': req.id, 'method': 'analyze', 'params': {'vodPath': 'a.mp4', 'map': 'haven'}});
    process
      ..send({'id': req.id, 'event': 'progress', 'stage': 'rounds', 'pct': 0.5, 'message': 'Reading'})
      ..send({'id': req.id, 'event': 'round', 'round': roundJson})
      ..send({'id': req.id, 'event': 'segments', 'round': 0, 'segments': [segmentJson]})
      ..send({'id': 'other', 'event': 'progress', 'stage': 'x', 'pct': 1})
      ..send({'id': req.id, 'result': {'roundsDetected': 1}});
    await done;
    expect(events, hasLength(4));
    expect((events[0] as SidecarProgress).pct, 0.5);
    expect((events[1] as SidecarRound).round.number, 1);
    final segs = events[2] as SidecarSegments;
    expect(segs.round, 0);
    expect(segs.segments.single.corrections.single.to, '2');
    expect((events[3] as SidecarResult).result, {'roundsDetected': 1});
  });

  test('an error ends the stream with its user message', () async {
    final future = client.call('probe_vod', {'path': 'x'});
    await settle();
    final process = started.single;
    process.send({
      'id': process.requests.single['id'],
      'error': {'code': 'VOD_NOT_FOUND', 'message': 'x does not exist', 'userMessage': "That video file couldn't be found."}
    });
    await expectLater(
        future,
        throwsA(isA<SidecarFailure>()
            .having((f) => f.code, 'code', 'VOD_NOT_FOUND')
            .having((f) => f.userMessage, 'userMessage', "That video file couldn't be found.")));
  });

  test('a crash fails requests in flight, and the next request restarts it', () async {
    final first = client.call('analyze');
    await settle();
    started.single.crash(1);
    await expectLater(
        first,
        throwsA(isA<SidecarFailure>()
            .having((f) => f.code, 'code', 'SIDECAR_CRASHED')
            .having((f) => f.userMessage, 'userMessage', SidecarClient.crashedMessage)));
    final second = client.call('ping');
    await settle();
    expect(started, hasLength(2));
    started.last.send({'id': started.last.requests.single['id'], 'result': {'version': '0.1.0'}});
    expect(await second, {'version': '0.1.0'});
  });

  test('cancel sends a cancel request for the right id', () async {
    final req = client.request('analyze', {});
    final done = req.events.toList();
    await settle();
    await client.cancel(req.id);
    await settle();
    final process = started.single;
    expect(process.requests.last['method'], 'cancel');
    expect(process.requests.last['params'], {'id': req.id});
    process.send({
      'id': req.id,
      'error': {'code': 'CANCELLED', 'message': 'request was cancelled', 'userMessage': 'Analysis was cancelled.'}
    });
    final events = await done;
    expect((events.single as SidecarFailure).cancelled, isTrue);
  });

  test('a stdout line that is not JSON is logged and skipped', () async {
    final future = client.call('ping');
    await settle();
    final process = started.single;
    process
      ..sendRaw('some library printed this')
      ..send({'id': process.requests.single['id'], 'result': {'version': '0.1.0'}});
    expect(await future, {'version': '0.1.0'});
    expect(client.recentLog.single, contains('some library printed this'));
  });

  test('no sidecar folder is a plain failure', () async {
    final missing = SidecarClient(null);
    await expectLater(
        missing.call('ping'),
        throwsA(isA<SidecarFailure>()
            .having((f) => f.code, 'code', 'SIDECAR_UNAVAILABLE')
            .having((f) => f.userMessage, 'userMessage', SidecarClient.missingMessage)));
  });

  test('resolve uses PANGO_SIDECAR_DIR', () {
    final cmd = SidecarCommand.resolve(environment: {'PANGO_SIDECAR_DIR': r'C:\repo\sidecar'})!;
    expect(cmd.executable, 'uv');
    expect(cmd.arguments, ['run', '--directory', r'C:\repo\sidecar', 'pango-sidecar']);
  });
}
