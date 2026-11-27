// Icarus Pango addition — Apache-2.0
//
// A snapshot page stores plain agents. The replay frame draws a view cone
// when it thinks it knows the aim, and these positions do not.

import 'package:icarus/const/placed_classes.dart';
import 'package:icarus/replay/replay_document.dart';
import 'package:icarus/replay/replay_frame.dart';

const staleTrackMs = 1500;

const _agentPrefix = 'replay-player-';

String subjectOfAgent(String agentId) => agentId.startsWith(_agentPrefix)
    ? agentId.substring(_agentPrefix.length)
    : agentId;

PlacedAgent plainAgent(PlacedAgentNode node) {
  if (node is PlacedAgent) return node;
  return PlacedAgent(
    id: node.id,
    type: node.type,
    position: node.position,
    isAlly: node.isAlly,
    state: node.state,
    weapon: node.weapon,
  );
}

/// Agents on [frame], cones turned into plain icons, tracks with no sample
/// inside [staleMs] left out.
List<PlacedAgent> freshAgents(
  ReplayDocument document,
  ReplayFrame frame, {
  int staleMs = staleTrackMs,
}) {
  final kept = <PlacedAgent>[];
  for (final node in frame.agents) {
    final lag = sampleLagMs(document, node.id, frame.timeMs);
    if (lag == null || lag > staleMs) continue;
    kept.add(plainAgent(node));
  }
  return kept;
}

/// How old the latest sample is at [timeMs]. Null when the track has not started.
int? sampleLagMs(ReplayDocument document, String agentId, int timeMs) {
  final track = document.movement[subjectOfAgent(agentId)];
  if (track == null || track.length == 0) return null;
  final index = track.indexAtOrBefore(timeMs);
  if (index < 0) return null;
  return timeMs - track.timeAt(index);
}
