// Icarus Pango addition — Apache-2.0
//
// Counts position calls, ability names and play calls in a transcript.
// A word scan, not a model score. The same rules live in
// sidecar/src/pango_sidecar/pipeline/comms_focus.py.

import 'dart:io';

import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/sidecar/sidecar_client.dart';
import 'package:path/path.dart' as p;

enum FocusKind { position, ability, play, agent }

class FocusHit {
  const FocusHit({
    required this.kind,
    required this.label,
    required this.round,
    required this.quote,
    required this.speaker,
    required this.vodStartMs,
    required this.segmentId,
  });

  final FocusKind kind;
  final String label;
  final int? round;
  final String quote;
  final String? speaker;
  final int vodStartMs;
  final String segmentId;
}

class FocusLineIn {
  const FocusLineIn({
    required this.id,
    required this.text,
    this.round,
    this.speaker,
    this.vodStartMs = 0,
  });

  factory FocusLineIn.fromSegment(TranscriptSegment segment) => FocusLineIn(
        id: segment.id,
        text: segment.text,
        round: segment.round,
        speaker: segment.speaker,
        vodStartMs: segment.vodStartMs,
      );

  final String id;
  final String text;
  final int? round;
  final String? speaker;
  final int vodStartMs;
}

class CommsFocus {
  const CommsFocus(this.hits);

  final List<FocusHit> hits;

  int count(FocusKind kind) => hits.where((h) => h.kind == kind).length;

  /// The names said most, "Heaven 4, A Long 3".
  String top(FocusKind kind, {int n = 3}) {
    final counts = <String, int>{};
    for (final hit in hits) {
      if (hit.kind == kind) {
        counts[hit.label] = (counts[hit.label] ?? 0) + 1;
      }
    }
    final ranked = counts.entries.toList()
      ..sort((a, b) {
        final byCount = b.value.compareTo(a.value);
        return byCount != 0 ? byCount : a.key.compareTo(b.key);
      });
    return ranked.take(n).map((e) => '${e.key} ${e.value}').join(', ');
  }

  /// One entry per transcript line, in the order the lines were said.
  List<List<FocusHit>> lines() {
    final order = <String>[];
    final grouped = <String, List<FocusHit>>{};
    for (final hit in hits) {
      grouped.putIfAbsent(hit.segmentId, () {
        order.add(hit.segmentId);
        return [];
      }).add(hit);
    }
    return [for (final id in order) grouped[id]!];
  }
}

/// Out of 100: where to play 40, positions 30, an agent on a place 15, abilities 15.
class RoundCallScore {
  const RoundCallScore({
    required this.score,
    required this.plan,
    required this.places,
    required this.agents,
    required this.abilities,
  });

  final int score;
  final int plan;
  final int places;
  final int agents;
  final int abilities;

  static const planMax = 40;
  static const placesMax = 30;
  static const agentsMax = 15;
  static const abilitiesMax = 15;

  String get parts =>
      'Where to play $plan/$planMax, positions $places/$placesMax, '
      'agent and place $agents/$agentsMax, abilities $abilities/$abilitiesMax';
}

class CallRating {
  const CallRating(this.byRound);

  final Map<int, RoundCallScore> byRound;

  int? scoreOf(int index) => byRound[index]?.score;

  /// Mean of the rounds that have transcript lines, rounded.
  int? get averageRound {
    if (byRound.isEmpty) return null;
    final sum = byRound.values.fold<int>(0, (sum, round) => sum + round.score);
    return (sum / byRound.length).round();
  }
}

/// The grade to show. A round with lines uses the call score, including 0.
/// With no transcript at all, the model score is the fallback.
int? shownRoundScore(
  CallRating rating, {
  required bool hasTranscript,
  required int roundIndex,
  int? modelScore,
}) {
  if (rating.byRound.containsKey(roundIndex)) return rating.scoreOf(roundIndex);
  if (!hasTranscript) return modelScore;
  return null;
}

int? shownAverage(CallRating rating, {required bool hasTranscript, double? modelAverage}) {
  if (rating.byRound.isNotEmpty) return rating.averageRound;
  if (!hasTranscript) return modelAverage?.round();
  return null;
}

int _stepped(int count, List<(int, int)> steps) {
  var points = 0;
  for (final step in steps) {
    if (count >= step.$1) points = step.$2;
  }
  return points;
}

/// A couple of calls fill a part. Further repeats do not raise the score.
RoundCallScore rateCounts({
  required int positions,
  required int abilities,
  required int plays,
  required int agents,
}) {
  final plan = _stepped(plays, const [(1, 28), (2, 40)]);
  final places = _stepped(positions, const [(1, 8), (2, 14), (3, 20), (4, 25), (5, 30)]);
  final who = _stepped(agents, const [(1, 8), (2, 15)]);
  final util = _stepped(abilities, const [(1, 8), (2, 15)]);
  return RoundCallScore(
    score: plan + places + who + util,
    plan: plan,
    places: places,
    agents: who,
    abilities: util,
  );
}

CallRating rateTranscript(List<FocusLineIn> lines, FocusLexicon lexicon) {
  final hits = countFocus(lines, lexicon);
  final counts = <int, List<int>>{};
  for (final line in lines) {
    final round = line.round;
    if (round != null) counts.putIfAbsent(round, () => [0, 0, 0, 0]);
  }
  for (final hit in hits) {
    final round = hit.round;
    final slots = round == null ? null : counts[round];
    if (slots == null) continue;
    final slot = switch (hit.kind) {
      FocusKind.position => 0,
      FocusKind.ability => 1,
      FocusKind.play => 2,
      FocusKind.agent => 3,
    };
    slots[slot] += 1;
  }
  return CallRating({
    for (final entry in counts.entries)
      entry.key: rateCounts(
        positions: entry.value[0],
        abilities: entry.value[1],
        plays: entry.value[2],
        agents: entry.value[3],
      ),
  });
}

class FocusLexicon {
  FocusLexicon({
    required this.agents,
    required this.abilities,
    required this.places,
  });

  /// Phrase to the agent name players mean ("kj" to "Killjoy").
  final Map<String, String> agents;

  /// Phrase to the ability label.
  final Map<String, String> abilities;

  /// Phrase to the callout label.
  final Map<String, String> places;

  static final _byMap = <String, FocusLexicon>{};

  static FocusLexicon forMap(String mapName) =>
      _byMap.putIfAbsent(mapName.toLowerCase(), () => _build(mapName));

  static FocusLexicon _build(String mapName) {
    final vocab = FocusVocab.load();
    final agents = Map<String, String>.from(_builtinAgents);
    final abilities = <String, String>{
      for (final word in _util) normalizeComms(word): prettyComms(word),
    };
    final places = <String, String>{
      for (final word in _placeWords) normalizeComms(word): prettyComms(word),
    };
    for (final entry in vocab.agents.entries) {
      final norm = normalizeComms(entry.key);
      if (norm.isNotEmpty) agents[norm] = entry.key;
      if (norm == 'kay o') agents['kayo'] = entry.key;
      for (final ability in entry.value) {
        final abilityNorm = normalizeComms(ability);
        if (abilityNorm.isNotEmpty) abilities[abilityNorm] = abilityLabel(ability);
      }
      for (final alias in vocab.aliases[entry.key] ?? const <String>[]) {
        final aliasNorm = normalizeComms(alias);
        if (aliasNorm.isNotEmpty) agents[aliasNorm] = entry.key;
      }
    }
    final wanted = vocab.maps.entries
        .where((e) => e.key.toLowerCase() == mapName.toLowerCase());
    for (final map in wanted) {
      for (final callout in map.value) {
        final norm = normalizeComms(callout);
        if (norm.isNotEmpty && !_generic.contains(norm)) {
          places[norm] = callout;
        }
      }
    }
    abilities.remove('');
    places.remove('');
    agents.remove('');
    return FocusLexicon(agents: agents, abilities: abilities, places: places);
  }
}

class FocusVocab {
  FocusVocab({
    required this.agents,
    required this.aliases,
    required this.maps,
  });

  final Map<String, List<String>> agents;
  final Map<String, List<String>> aliases;
  final Map<String, List<String>> maps;

  static FocusVocab? _cached;

  static FocusVocab load() => _cached ??= parse(_read());

  static FocusVocab parse(String yaml) {
    final agents = <String, List<String>>{};
    final aliases = <String, List<String>>{};
    final maps = <String, List<String>>{};
    final path = <String>[];
    final indents = <int>[];
    String? agent;
    String? mapName;
    String? aliasFor;

    for (final raw in yaml.split(RegExp(r'\r?\n'))) {
      final trimmed = raw.trim();
      if (trimmed.isEmpty || trimmed.startsWith('#')) continue;
      final indent = raw.length - raw.trimLeft().length;
      final isItem = trimmed.startsWith('- ');
      if (!isItem) {
        while (indents.isNotEmpty && indent <= indents.last) {
          indents.removeLast();
          final popped = path.removeLast();
          if (popped == agent) agent = null;
          if (popped == mapName) mapName = null;
          if (popped == aliasFor) aliasFor = null;
        }
      }
      if (isItem) {
        final value = trimmed.substring(2).trim();
        final parent = path.isEmpty ? '' : path.last;
        if (parent == 'abilities' && agent != null) {
          agents.putIfAbsent(agent, () => []).add(value);
        } else if (parent == 'callouts' && mapName != null) {
          maps.putIfAbsent(mapName, () => []).add(value);
        } else if (aliasFor != null && path.contains('aliases')) {
          aliases.putIfAbsent(aliasFor, () => []).add(value);
        }
        continue;
      }
      if (trimmed.endsWith(':') && !trimmed.contains(': ')) {
        final key = trimmed.substring(0, trimmed.length - 1).trim();
        indents.add(indent);
        path.add(key);
        if (path.length >= 2 && path[path.length - 2] == 'agents') {
          agent = key;
          agents.putIfAbsent(key, () => []);
        }
        if (path.length >= 2 && path[path.length - 2] == 'maps') {
          mapName = key;
          maps.putIfAbsent(key, () => []);
        }
        if (path.isNotEmpty && path.first == 'aliases' && path.length == 2) {
          aliasFor = key;
          aliases.putIfAbsent(key, () => []);
        }
      }
    }
    return FocusVocab(agents: agents, aliases: aliases, maps: maps);
  }

  static String _read() {
    final dir = SidecarCommand.sidecarDir();
    if (dir == null) return '';
    final file = File(p.join(dir, 'vocab', 'valorant.yaml'));
    if (!file.existsSync()) return '';
    return file.readAsStringSync();
  }
}

const _util = [
  'ult orb',
  'shock dart',
  'owl drone',
  'blast pack',
  'paint shells',
  'recon bolt',
  'smoke',
  'smokes',
  'flash',
  'flashes',
  'molly',
  'mollies',
  'molotov',
  'drone',
  'dart',
  'darts',
  'wall',
  'walls',
  'tp',
  'teleport',
  'dash',
  'updraft',
  'satchel',
  'satchels',
  'nade',
  'nades',
  'stim',
  'orb',
  'orbs',
  'ult',
  'ultimate',
  'util',
  'recon',
  'cam',
  'cams',
  'trip',
  'trips',
  'cage',
  'turret',
  'alarmbot',
  'blind',
  'nearsight',
  'boombot',
  'haunt',
  'prowler',
  'seize',
  'wingman',
  'dizzy',
  'nanoswarm',
];

const _placeWords = [
  'heaven',
  'hell',
  'hookah',
  'garage',
  'showers',
  'lamps',
  'market',
  'pizza',
  'generator',
  'rafters',
  'ct',
  'spawn',
  'elbow',
  'cubby',
  'tube',
  'wine',
  'garden',
  'lobby',
  'long',
  'short',
  'link',
  'window',
  'courtyard',
  'tiles',
  'sewer',
  'sewers',
  'mid',
  'a main',
  'b main',
  'c main',
  'a site',
  'b site',
  'c site',
  'a lobby',
  'b lobby',
  'c lobby',
  'a link',
  'b link',
  'c link',
  'a long',
  'b long',
  'c long',
  'a short',
  'b short',
  'c short',
  'back site',
  'front site',
  'top mid',
  'bottom mid',
];

const _generic = {
  'site',
  'main',
  'link',
  'lobby',
  'long',
  'spawn',
  'back',
  'door',
  'box',
  'wall',
  'top',
  'bottom',
};

const _builtinAgents = {
  'jett': 'Jett',
  'raze': 'Raze',
  'omen': 'Omen',
  'sova': 'Sova',
  'skye': 'Skye',
  'killjoy': 'Killjoy',
  'kj': 'Killjoy',
  'cypher': 'Cypher',
  'brim': 'Brimstone',
  'brimstone': 'Brimstone',
  'sage': 'Sage',
  'phoenix': 'Phoenix',
  'reyna': 'Reyna',
  'yoru': 'Yoru',
  'neon': 'Neon',
  'iso': 'Iso',
  'fade': 'Fade',
  'gekko': 'Gekko',
  'kayo': 'KAY/O',
  'kay o': 'KAY/O',
  'chamber': 'Chamber',
  'deadlock': 'Deadlock',
  'astra': 'Astra',
  'harbor': 'Harbor',
  'clove': 'Clove',
  'vyse': 'Vyse',
  'tejo': 'Tejo',
  'breach': 'Breach',
  'viper': 'Viper',
  'waylay': 'Waylay',
};

const _small = {'to', 'for', 'on', 'the'};

final _playRe = RegExp(
  r'\b(?:lets)\s+(?:go|play|hit|rush|default|execute|split)\s+(?:on\s+)?(a|b|c|mid)\b'
  r'|\b(?:play|playing|hold|holding|retake|retaking|stack|stacking|split|splitting|execute|executing|rush|rushing|fake|faking|lurk|lurking)\s+(?:for\s+|on\s+|the\s+)?(a|b|c|mid|default|retake|site)\b'
  r'|\b(?:go|going)\s+(a|b|c|mid)\b'
  r'|\b(?:hit|rush)\s+(a|b|c|mid)\b(?!\s+(?:shot|him|her|me|us|them))'
  r'|\b(a|b|c|mid)\s+to\s+(a|b|c|mid)\b'
  r'|\b(default|execute|retake)\b',
);

final _siteRe = RegExp(
  r'\b(?:one|two|three|four|five|six|all|none|someone|somebody|\d+)\s+(?:on\s+|at\s+|in\s+)?(a|b|c|mid)\b'
  r'|\b(?:on|at)\s+(a|b|c|mid)\b',
);

String normalizeComms(String text) => text
    .toLowerCase()
    .replaceAll("'", '')
    .replaceAll(RegExp(r'[^a-z0-9]+'), ' ')
    .replaceAll(RegExp(r' +'), ' ')
    .trim();

/// The API writes a few ability names in capitals ("TURRET").
String abilityLabel(String name) {
  if (name.length > 3 && name == name.toUpperCase() && RegExp(r'^[A-Z]+$').hasMatch(name)) {
    return name[0] + name.substring(1).toLowerCase();
  }
  return name;
}

String prettyComms(String phrase) {
  final parts = <String>[];
  final words = phrase.split(' ');
  for (var i = 0; i < words.length; i++) {
    final word = words[i];
    if (word == 'a' || word == 'b' || word == 'c' || word == 'ct') {
      parts.add(word.toUpperCase());
    } else if (i > 0 && _small.contains(word)) {
      parts.add(word);
    } else if (word.isEmpty) {
      continue;
    } else {
      parts.add(word[0].toUpperCase() + word.substring(1));
    }
  }
  final label = parts.join(' ');
  return label.startsWith('Lets ') ? "Let's ${label.substring(5)}" : label;
}

List<FocusHit> countFocus(List<FocusLineIn> lines, FocusLexicon lexicon) {
  final hits = <FocusHit>[];
  for (final line in lines) {
    hits.addAll(_countLine(line, lexicon));
  }
  return hits;
}

List<FocusHit> _countLine(FocusLineIn line, FocusLexicon lexicon) {
  final norm = normalizeComms(line.text);
  if (norm.isEmpty) return const [];
  final plays = _playRe.allMatches(norm).toList();
  final playSpans = [for (final m in plays) (m.start, m.end)];
  final playAnchors = [for (final m in plays) ..._sitesOf(m)];
  final placeHits = [
    for (final hit in _find(norm, lexicon.places))
      if (!_inside(hit.$1, hit.$2, playSpans)) hit,
  ];
  final placeSpans = [for (final hit in placeHits) (hit.$1, hit.$2)];
  final siteHits = <(int, int, String)>[];
  for (final match in _siteRe.allMatches(norm)) {
    for (final site in _sitesOf(match)) {
      if (_inside(site.$1, site.$2, placeSpans) ||
          _inside(site.$1, site.$2, playSpans)) {
        continue;
      }
      siteHits.add(site);
    }
  }
  final positions = [...placeHits, ...siteHits]..sort((a, b) {
      final byStart = a.$1.compareTo(b.$1);
      if (byStart != 0) return byStart;
      final byEnd = a.$2.compareTo(b.$2);
      return byEnd != 0 ? byEnd : a.$3.compareTo(b.$3);
    });
  final abilityHits = [
    for (final hit in _find(norm, lexicon.abilities))
      if (!_inside(hit.$1, hit.$2, placeSpans)) hit,
  ];
  final anchors = [...positions, ...playAnchors];
  final agentHits = <(int, int, String)>[];
  if (anchors.isNotEmpty) {
    for (final hit in _find(norm, lexicon.agents)) {
      final center = (hit.$1 + hit.$2) / 2;
      var best = anchors.first;
      var bestD = _distance(best, center);
      for (final anchor in anchors.skip(1)) {
        final d = _distance(anchor, center);
        if (d < bestD) {
          best = anchor;
          bestD = d;
        }
      }
      agentHits.add((hit.$1, hit.$2, '${hit.$3} at ${best.$3}'));
    }
  }

  FocusHit make(FocusKind kind, String label) => FocusHit(
        kind: kind,
        label: label,
        round: line.round,
        quote: line.text,
        speaker: line.speaker,
        vodStartMs: line.vodStartMs,
        segmentId: line.id,
      );

  return [
    for (final hit in positions) make(FocusKind.position, hit.$3),
    for (final hit in abilityHits) make(FocusKind.ability, hit.$3),
    for (final match in plays) make(FocusKind.play, prettyComms(match.group(0)!)),
    for (final hit in agentHits) make(FocusKind.agent, hit.$3),
  ];
}

double _distance((int, int, String) anchor, double center) =>
    ((anchor.$1 + anchor.$2) / 2 - center).abs();

bool _inside(int start, int end, List<(int, int)> spans) =>
    spans.any((s) => s.$1 <= start && end <= s.$2);

/// Site words inside a match. Dart's [Match] only exposes the full span,
/// so the site word is found again inside that span.
List<(int, int, String)> _sitesOf(RegExpMatch match) {
  final full = match.group(0)!;
  final out = <(int, int, String)>[];
  for (final inner in RegExp(r'\b(a|b|c|mid)\b').allMatches(full)) {
    final word = inner.group(1)!;
    out.add((
      match.start + inner.start,
      match.start + inner.end,
      prettyComms(word),
    ));
  }
  return out;
}

List<(int, int, String)> _find(String text, Map<String, String> phrases) {
  final padded = ' $text ';
  final used = List<bool>.filled(padded.length, false);
  final found = <(int, int, String)>[];
  final keys = phrases.keys.where((phrase) => phrase.isNotEmpty).toList()
    ..sort((a, b) => b.length.compareTo(a.length));
  for (final phrase in keys) {
    final needle = ' $phrase ';
    var start = 0;
    while (true) {
      final i = padded.indexOf(needle, start);
      if (i < 0) break;
      final spanS = i + 1;
      final spanE = spanS + phrase.length;
      var overlap = false;
      for (var j = spanS; j < spanE; j++) {
        if (used[j]) {
          overlap = true;
          break;
        }
      }
      if (!overlap) {
        for (var j = spanS; j < spanE; j++) {
          used[j] = true;
        }
        found.add((i, i + phrase.length, phrases[phrase]!));
      }
      start = i + 1;
    }
  }
  found.sort((a, b) => a.$1.compareTo(b.$1));
  return found;
}
