// Icarus Pango addition — Apache-2.0
//
// The video player Match Review drives. The screen only sees this interface,
// so widget tests run against a fake and never load libmpv.

import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:media_kit/media_kit.dart';
import 'package:media_kit_video/media_kit_video.dart';

abstract class VodPlayer {
  ValueListenable<int> get positionMs;
  ValueListenable<int> get durationMs;
  ValueListenable<bool> get playing;

  Future<void> open(String path);
  Future<void> seek(int ms);
  Future<void> playOrPause();

  /// The picture, letterboxed to fit.
  Widget view();

  Future<void> dispose();
}

typedef VodPlayerFactory = VodPlayer Function();

class MediaKitVodPlayer implements VodPlayer {
  MediaKitVodPlayer() {
    _controller = VideoController(_player);
    _subscriptions = [
      _player.stream.position.listen((d) {
        // A seek answers at once, and the decoder's first late tick from
        // the old position would yank the transcript back.
        if (_seekTarget != null) {
          if ((d.inMilliseconds - _seekTarget!).abs() > 1500) return;
          _seekTarget = null;
        }
        _position.value = d.inMilliseconds;
      }),
      _player.stream.duration.listen((d) => _duration.value = d.inMilliseconds),
      _player.stream.playing.listen((p) => _playing.value = p),
    ];
  }

  final _player = Player();
  late final VideoController _controller;
  late final List<StreamSubscription<Object?>> _subscriptions;
  final _position = ValueNotifier(0);
  final _duration = ValueNotifier(0);
  final _playing = ValueNotifier(false);
  int? _seekTarget;

  @override
  ValueListenable<int> get positionMs => _position;
  @override
  ValueListenable<int> get durationMs => _duration;
  @override
  ValueListenable<bool> get playing => _playing;

  @override
  Future<void> open(String path) => _player.open(Media(path), play: false);

  @override
  Future<void> seek(int ms) {
    final target = ms < 0 ? 0 : ms;
    _seekTarget = target;
    _position.value = target;
    return _player.seek(Duration(milliseconds: target));
  }

  @override
  Future<void> playOrPause() => _player.playOrPause();

  @override
  Widget view() => Video(controller: _controller, controls: NoVideoControls);

  @override
  Future<void> dispose() async {
    for (final s in _subscriptions) {
      await s.cancel();
    }
    await _player.dispose();
    _position.dispose();
    _duration.dispose();
    _playing.dispose();
  }
}
