// Icarus Pango addition — Apache-2.0

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/replay/replay_document.dart';

/// Written by icrp_writer.py. The Python test checks the bytes; this checks the Icarus reader accepts them.
const fixturePath = 'sidecar/tests/fixtures/pango_minimap.icrp';

void main() {
  test('ReplayDocument reads a pango minimap fixture', () {
    final doc = ReplayDocument.fromBytes(File(fixturePath).readAsBytesSync());
    expect(doc.match.mapPath, contains('Triad'));
    expect(doc.players.single.subject, 'pango:0');
    expect(doc.players.single.team, ReplayTeam.blue);
    expect(doc.rounds.single.combatStartMs, 200);
    final pose = doc.movement['pango:0']!.poseAt(300);
    expect(pose, isNotNull);
    expect(pose!.position.x, closeTo(120, 0.1));
    expect(pose.position.y, closeTo(-35, 0.1));
  });
}
