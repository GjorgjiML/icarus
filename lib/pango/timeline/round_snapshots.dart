// Icarus Pango addition — Apache-2.0
//
// The 2.5 s grid for one round, from barrier drop to the round end, plus a
// last step on the end frame. Page names are m:ss.s from the barrier.

import 'dart:async';

import 'package:flutter/foundation.dart';

const snapshotIntervalMs = 2500;

/// Buy phase when the HUD never showed a barrier drop. The caller should warn.
const assumedBuyMs = 30000;

class SnapshotStep {
  const SnapshotStep(
      {required this.vodMs, required this.roundMs, required this.name});

  final int vodMs;

  /// Milliseconds after the barrier. Negative when the round ended during the buy.
  final int roundMs;
  final String name;
}

String snapshotName(int roundMs) {
  final sign = roundMs < 0 ? '-' : '';
  final ms = roundMs.abs();
  final minutes = ms ~/ 60000;
  final seconds = ((ms % 60000) / 1000).toStringAsFixed(1).padLeft(4, '0');
  return '$sign$minutes:$seconds';
}

int barrierMs({int? buyEndMs, required int startMs}) =>
    buyEndMs ?? startMs + assumedBuyMs;

List<SnapshotStep> snapshotSteps({
  required int barrierMs,
  required int endMs,
  int intervalMs = snapshotIntervalMs,
}) {
  if (endMs <= barrierMs) {
    final roundMs = endMs - barrierMs;
    return [
      SnapshotStep(vodMs: endMs, roundMs: roundMs, name: snapshotName(roundMs))
    ];
  }
  final steps = <SnapshotStep>[];
  for (var t = barrierMs; t < endMs; t += intervalMs) {
    final roundMs = t - barrierMs;
    steps.add(
        SnapshotStep(vodMs: t, roundMs: roundMs, name: snapshotName(roundMs)));
  }
  if (steps.last.vodMs != endMs) {
    final roundMs = endMs - barrierMs;
    steps.add(SnapshotStep(
        vodMs: endMs, roundMs: roundMs, name: snapshotName(roundMs)));
  }
  return steps;
}

/// Index of the step closest to [vodMs]. Ties go to the earlier step.
int nearestSnapshot(List<SnapshotStep> steps, int vodMs) {
  var best = 0;
  var bestGap = (steps.first.vodMs - vodMs).abs();
  for (var i = 1; i < steps.length; i++) {
    final gap = (steps[i].vodMs - vodMs).abs();
    if (gap < bestGap) {
      best = i;
      bestGap = gap;
    }
  }
  return best;
}

/// Steps the 2.5 s grid. At 1x a tick is one step per 2.5 s of wall time.
class SnapshotClock extends ChangeNotifier {
  SnapshotClock(this.steps);

  final List<SnapshotStep> steps;
  int index = 0;
  double speed = 1;
  bool playing = false;
  Timer? _timer;

  int get vodMs => steps[index].vodMs;

  void jump(int next) {
    final clamped = next.clamp(0, steps.length - 1);
    if (clamped == index) return;
    index = clamped;
    notifyListeners();
  }

  void stepBy(int delta) => jump(index + delta);

  void setSpeed(double value) {
    if (speed == value) return;
    speed = value;
    if (playing) _arm();
    notifyListeners();
  }

  void toggle() => playing ? pause() : play();

  void play() {
    if (playing || steps.length < 2) return;
    if (index >= steps.length - 1) index = 0;
    playing = true;
    _arm();
    notifyListeners();
  }

  void pause() {
    if (!playing) return;
    playing = false;
    _timer?.cancel();
    _timer = null;
    notifyListeners();
  }

  void _arm() {
    _timer?.cancel();
    final ms = (snapshotIntervalMs / speed).round();
    _timer = Timer.periodic(Duration(milliseconds: ms), (_) {
      if (index >= steps.length - 1) {
        pause();
        return;
      }
      index += 1;
      notifyListeners();
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }
}
