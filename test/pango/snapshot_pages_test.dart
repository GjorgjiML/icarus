// Icarus Pango addition — Apache-2.0

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/const/agents.dart';
import 'package:icarus/const/placed_classes.dart';
import 'package:icarus/const/utilities.dart';
import 'package:icarus/pango/export/round_strategy_builder.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/timeline/cv_frames.dart';
import 'package:icarus/pango/timeline/round_snapshots.dart';
import 'package:icarus/providers/strategy_settings_provider.dart';
import 'package:icarus/replay/replay_document.dart';
import 'package:icarus/replay/replay_frame.dart';

const fixturePath = 'sidecar/tests/fixtures/pango_minimap.icrp';

void main() {
  test('a view cone becomes a plain agent', () {
    final cone = PlacedViewConeAgent(
      id: 'replay-player-pango:0',
      type: AgentType.jett,
      position: const Offset(10, 20),
      presetType: UtilityType.viewCone180,
    );
    final plain = plainAgent(cone);
    expect(plain.position, const Offset(10, 20));
    expect(plain.type, AgentType.jett);
    expect(plain.id, cone.id);
  });

  test('a sample older than 1.5 s is left out', () {
    final doc = ReplayDocument.fromBytes(File(fixturePath).readAsBytesSync());
    final track = doc.movement['pango:0']!;
    final last = track.timeAt(track.length - 1);
    final agent = PlacedAgent(
      id: 'replay-player-pango:0',
      type: AgentType.jett,
      position: Offset.zero,
    );
    ReplayFrame frame(int timeMs) => ReplayFrame(
          timeMs: timeMs,
          round: doc.rounds.single,
          isAttack: true,
          agents: [agent],
          abilities: const [],
          utilities: const [],
        );
    expect(freshAgents(doc, frame(last)), hasLength(1));
    expect(freshAgents(doc, frame(last + staleTrackMs + 1)), isEmpty);
  });

  test('pages keep the agent id and name the comms of that step', () {
    final steps = snapshotSteps(barrierMs: 0, endMs: 5000);
    final agent = PlacedAgent(
      id: 'replay-player-pango:1',
      type: AgentType.jett,
      position: Offset.zero,
    );
    final pages = buildRoundPages(
      steps: steps,
      agents: [
        [agent],
        [agent],
        [agent],
      ],
      comms: ['', 'short A', ''],
      isAttack: true,
      settings: StrategySettings(),
      newId: () => 'page',
    );
    expect(pages.map((page) => page.name).toList(),
        ['0:00.0', '0:02.5', '0:05.0']);
    expect(pages[1].agentData.single.id, agent.id);
    expect(pages[1].textData.single.text, 'short A');
    expect(pages.every((page) => page.isAttack), isTrue);
    expect(pages.map((page) => page.sortIndex).toList(), [0, 1, 2]);
  });

  test('comms are the lines that overlap the step', () {
    const line = TranscriptSegment(
      id: 'a',
      vodStartMs: 1000,
      vodEndMs: 2000,
      text: 'short',
      rawText: 'short',
      confidence: 0.9,
    );
    expect(commsBetween([line], 0, 1500), 'short');
    expect(commsBetween([line], 2000, 4000), '');
  });
}
