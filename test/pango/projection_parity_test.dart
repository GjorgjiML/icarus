// Icarus Pango addition — Apache-2.0

import 'dart:convert';
import 'dart:io';
import 'dart:ui';

import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/const/maps.dart';
import 'package:icarus/replay/replay_map_projection.dart';

/// The sidecar's icarus_projection.py writes this fixture, and test_minimap_calibration.py checks the
/// same numbers. A failure here means the Python port and the Dart projection disagree.
const fixturePath = 'sidecar/tests/fixtures/projection_parity.json';

void main() {
  test('Python world points match ReplayMapProjection and Maps.projectUv', () {
    final data =
        jsonDecode(File(fixturePath).readAsStringSync()) as Map<String, dynamic>;
    for (final raw in data['cases'] as List) {
      final c = raw as Map<String, dynamic>;
      final map = MapValue.values.byName(c['map'] as String);
      final cm = (c['cm'] as List).cast<num>();
      final world = ReplayMapProjection.forMap(map).toWorld(cm[0].toDouble(), cm[1].toDouble());
      final expected = (c['world'] as List).cast<num>();
      expect(world.dx, closeTo(expected[0], 1e-4), reason: '${c['map']} cm');
      expect(world.dy, closeTo(expected[1], 1e-4), reason: '${c['map']} cm');
      final uv = (c['uv'] as List).cast<num>();
      final uvWorld = Maps.projectUv(map, Offset(uv[0].toDouble(), uv[1].toDouble()));
      final expectedUv = (c['uvWorld'] as List).cast<num>();
      expect(uvWorld.dx, closeTo(expectedUv[0], 1e-4), reason: '${c['map']} uv');
      expect(uvWorld.dy, closeTo(expectedUv[1], 1e-4), reason: '${c['map']} uv');
    }
  });
}
