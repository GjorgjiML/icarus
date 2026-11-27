// Icarus Pango addition — Apache-2.0
//
// Stand-ins for the sidecar process and the video player, so Pango's Dart
// tests never start Python or load libmpv.

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:icarus/pango/match_review/vod_player.dart';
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
  late final IOSink _stdin = IOSink(_stdinController, encoding: systemEncoding);
  final requests = <Map<String, dynamic>>[];

  void send(Map<String, dynamic> message) =>
      _stdoutController.add(utf8.encode('${jsonEncode(message)}\n'));

  void sendRaw(String line) => _stdoutController.add(utf8.encode('$line\n'));

  void log(String line) => _stderrController.add(utf8.encode('$line\n'));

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

const fakeCommand = SidecarCommand('uv', ['run', 'pango-sidecar']);

/// A client whose every process start lands in [started].
SidecarClient fakeClient(List<FakeProcess> started) =>
    SidecarClient(fakeCommand, start: (exe, args, {workingDirectory}) async {
      final process = FakeProcess();
      started.add(process);
      return process;
    });

class FakeVodPlayer implements VodPlayer {
  FakeVodPlayer({int durationMs = 0}) : _duration = ValueNotifier(durationMs);

  final _position = ValueNotifier(0);
  final ValueNotifier<int> _duration;
  final _playing = ValueNotifier(false);
  String? opened;
  final seeks = <int>[];
  bool disposed = false;

  @override
  ValueListenable<int> get positionMs => _position;
  @override
  ValueListenable<int> get durationMs => _duration;
  @override
  ValueListenable<bool> get playing => _playing;

  /// Playback reaching [ms] on its own.
  void advanceTo(int ms) => _position.value = ms;

  set isPlaying(bool value) => _playing.value = value;

  /// Like media_kit's `open(play: false)`: a new file starts paused.
  @override
  Future<void> open(String path) async {
    opened = path;
    _playing.value = false;
  }

  @override
  Future<void> seek(int ms) async {
    seeks.add(ms);
    _position.value = ms;
  }

  @override
  Future<void> playOrPause() async => _playing.value = !_playing.value;

  @override
  Widget view() => const SizedBox.expand(key: ValueKey('fake-video'));

  @override
  Future<void> dispose() async => disposed = true;
}
