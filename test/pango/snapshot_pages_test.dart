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
import 'package:icarus/replay/replay_map_projection.dart';

import '../replay_test_support.dart';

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

  test('a 100 second round builds inside 2 seconds', () {
    const agents = [
      'add6443a-41bd-e414-f6ad-e58d267f4e95',
      '8e253930-4c05-31dd-1b6c-968525494517',
      '707eab51-4836-f488-046a-cda6bf494859',
      'f94c3b30-42be-e959-889c-5aa313dba261',
      '117ed9e3-49f3-6512-3ccf-0cada7e3823b',
      'a3bfb853-43b2-7238-a4f1-ad90e9e46bcc',
      '0e38b510-41a8-5780-5e8f-568b2a4f2d6c',
      'eb93336a-449b-9c1b-0a54-a891f7921d69',
      '1e58de9c-4950-5125-93e9-a0aee9f98746',
      '320b2a48-4d9b-a075-30f1-1f93a9b638fa',
    ];
    const samples = 1000;
    final records = <List<num>>[];
    final movement = <String, Object?>{};
    for (var i = 0; i < agents.length; i++) {
      movement['p$i'] = {'offset': records.length * 24, 'count': samples};
      for (var k = 0; k < samples; k++) {
        records.add([k * 100, 1500.0 + i * 40, -4000.0, 0, 0, 0]);
      }
    }
    final doc = ReplayDocument.fromBytes(icrp({
      'decoder': {'name': 'pango', 'version': 'test'},
      'match': {
        'id': 'match',
        'mapPath': '/Game/Maps/Triad/Triad',
        'build': 'pango',
        'durationMs': 100000,
      },
      'players': [
        for (var i = 0; i < agents.length; i++)
          {
            'subject': 'p$i',
            'agentId': agents[i],
            'team': i < 5 ? 'Blue' : 'Red',
          },
      ],
      'rounds': [
        {
          'index': 0,
          'startMs': 0,
          'combatStartMs': 0,
          'endMs': 100000,
          'attackingTeam': 'Blue',
        },
      ],
      'movement': movement,
    }, records: records));
    final steps = snapshotSteps(barrierMs: 0, endMs: 100000);
    final frames = ReplayFrameBuilder(
      doc,
      ReplayMapProjection.forMapPath(doc.match.mapPath)!,
    );
    final watch = Stopwatch()..start();
    final placed = [
      for (final step in steps)
        freshAgents(
          doc,
          frames.frameAt(
            step.vodMs,
            perspective: ReplayTeam.blue,
            watching: '',
          ),
        ),
    ];
    final pages = buildRoundPages(
      steps: steps,
      agents: placed,
      comms: [for (final _ in steps) 'A main'],
      isAttack: true,
      settings: StrategySettings(),
    );
    watch.stop();
    expect(pages.length, greaterThanOrEqualTo(40));
    expect(pages.first.agentData, isNotEmpty);
    expect(watch.elapsedMilliseconds, lessThan(2000));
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
