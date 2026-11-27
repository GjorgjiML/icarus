// Icarus Pango addition — Apache-2.0
//
// One strategy page per snapshot step. Agent ids stay the same across pages
// so the editor treats a player as one item that moved.

import 'dart:ui';

import 'package:icarus/const/placed_classes.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/timeline/round_snapshots.dart';
import 'package:icarus/providers/strategy_page.dart';
import 'package:icarus/providers/strategy_settings_provider.dart';
import 'package:uuid/uuid.dart';

const _uuid = Uuid();

List<StrategyPage> buildRoundPages({
  required List<SnapshotStep> steps,
  required List<List<PlacedAgent>> agents,
  required List<String> comms,
  required bool isAttack,
  required StrategySettings settings,
  String Function()? newId,
}) {
  final id = newId ?? _uuid.v4;
  return [
    for (var i = 0; i < steps.length; i++)
      StrategyPage(
        id: id(),
        name: steps[i].name,
        isAutoNamed: false,
        drawingData: const [],
        agentData: agents[i],
        abilityData: const [],
        textData: comms[i].isEmpty
            ? const []
            : [
                PlacedText(
                  position: const Offset(48, 48),
                  id: id(),
                )..text = comms[i],
              ],
        imageData: const [],
        utilityData: const [],
        sortIndex: i,
        isAttack: isAttack,
        settings: settings,
      ),
  ];
}

/// Lines that overlap [startMs, endMs), joined in time order.
String commsBetween(List<TranscriptSegment> lines, int startMs, int endMs) {
  final hits = [
    for (final line in lines)
      if (line.vodStartMs < endMs && line.vodEndMs > startMs) line.text,
  ];
  return hits.join(' ');
}
