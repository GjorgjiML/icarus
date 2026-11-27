// Icarus Pango addition — Apache-2.0

import 'package:fake_async/fake_async.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/pango/timeline/round_snapshots.dart';

void main() {
  test('a round is a step every 2.5 s plus the end', () {
    final steps = snapshotSteps(barrierMs: 1000, endMs: 6000);
    expect(steps.map((s) => s.vodMs).toList(), [1000, 3500, 6000]);
    expect(steps.map((s) => s.name).toList(), ['0:00.0', '0:02.5', '0:05.0']);
  });

  test('a round that ends during the buy is one page', () {
    final steps = snapshotSteps(barrierMs: 5000, endMs: 4000);
    expect(steps, hasLength(1));
    expect(steps.single.name, '-0:01.0');
    expect(steps.single.vodMs, 4000);
  });

  test('a missing barrier uses 30 s after the round start', () {
    expect(barrierMs(startMs: 10000), 40000);
    expect(barrierMs(buyEndMs: 12000, startMs: 10000), 12000);
  });

  test('the nearest step wins, and a tie stays on the earlier one', () {
    final steps = snapshotSteps(barrierMs: 0, endMs: 5000);
    expect(nearestSnapshot(steps, 1200), 0);
    expect(nearestSnapshot(steps, 1300), 1);
    expect(nearestSnapshot(steps, 1250), 0);
  });

  test('1x waits 2.5 s between steps and stops on the last', () {
    final clock = SnapshotClock(snapshotSteps(barrierMs: 0, endMs: 5000));
    addTearDown(clock.dispose);
    fakeAsync((async) {
      clock.play();
      async.elapse(const Duration(milliseconds: 5000));
      expect(clock.index, 2);
      expect(clock.playing, isTrue);
      async.elapse(const Duration(milliseconds: 2500));
      expect(clock.playing, isFalse);
    });
  });

  test('2x takes half as long per step', () {
    final clock = SnapshotClock(snapshotSteps(barrierMs: 0, endMs: 5000));
    addTearDown(clock.dispose);
    fakeAsync((async) {
      clock.setSpeed(2);
      clock.play();
      async.elapse(const Duration(milliseconds: 1250));
      expect(clock.index, 1);
    });
  });
}
