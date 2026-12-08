// Icarus Pango addition — Apache-2.0
//
// The comms report, written beside the analysis cache as Markdown, JSON or
// PDF. The PDF sticks to Latin-1 because the built-in font has nothing else.

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:icarus/pango/comms/comms_focus.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/pango_strings.dart';
import 'package:path/path.dart' as p;
import 'package:pdf/widgets.dart' as pw;

AnalysisRound? _roundNumbered(List<AnalysisRound> rounds, int index) {
  for (final round in rounds) {
    if (round.index == index) return round;
  }
  return null;
}

CommsFocus? _focusFor(String mapName, List<TranscriptSegment> segments) {
  if (segments.isEmpty) return null;
  final focus = CommsFocus(countFocus(
    [for (final segment in segments) FocusLineIn.fromSegment(segment)],
    FocusLexicon.forMap(mapName),
  ));
  return focus.hits.isEmpty ? null : focus;
}

void _writeFocus(
  StringBuffer out,
  String mapName,
  List<AnalysisRound> rounds,
  List<TranscriptSegment> segments,
) {
  final focus = _focusFor(mapName, segments);
  if (focus == null) return;
  String row(String label, FocusKind kind) {
    final top = focus.top(kind);
    final count = focus.count(kind);
    return top.isEmpty ? '$label $count.' : '$label $count. $top.';
  }

  final lines = [for (final segment in segments) FocusLineIn.fromSegment(segment)];
  final rating = rateTranscript(lines, FocusLexicon.forMap(mapName));
  out.writeln('## ${PangoStrings.whatWeSaid}');
  if (rating.averageRound != null) {
    out.writeln('Call score ${rating.averageRound} of 100. ${PangoStrings.callScoreNote}');
  }
  out.writeln(row(PangoStrings.positions, FocusKind.position));
  out.writeln(row(PangoStrings.abilities, FocusKind.ability));
  out.writeln(row(PangoStrings.whereToPlay, FocusKind.play));
  out.writeln(row(PangoStrings.agentAndPlace, FocusKind.agent));
  int? previousRound;
  var firstLine = true;
  for (final line in focus.lines()) {
    final hit = line.first;
    if (firstLine || hit.round != previousRound) {
      firstLine = false;
      previousRound = hit.round;
      final rated = hit.round == null ? null : rating.byRound[hit.round!];
      if (rated != null) {
        final number = _roundNumbered(rounds, hit.round!)?.number ?? hit.round! + 1;
        out.writeln(
            '${PangoStrings.round(number)} score ${rated.score}. ${rated.parts}.');
      }
    }
    final number = hit.round == null
        ? null
        : _roundNumbered(rounds, hit.round!)?.number ?? hit.round! + 1;
    final where =
        number == null ? PangoStrings.betweenRounds : PangoStrings.round(number);
    final labels = line.map((item) => item.label).join(', ');
    out.writeln('- $where: "${hit.quote}" ($labels)');
  }
  out.writeln();
}

String commsMarkdown({
  required String mapName,
  required List<AnalysisRound> rounds,
  required Comms? comms,
  List<TranscriptSegment> segments = const [],
}) {
  final b = StringBuffer()..writeln('# Comms · $mapName')..writeln();
  _writeFocus(b, mapName, rounds, segments);
  final rating = segments.isEmpty
      ? null
      : rateTranscript(
          [for (final segment in segments) FocusLineIn.fromSegment(segment)],
          FocusLexicon.forMap(mapName),
        );
  final rollup = comms?.match;
  if (comms == null) {
    b.writeln(PangoStrings.commsNotScored);
    return b.toString();
  }
  b.writeln('Status: ${comms.status}.');
  if (rating?.averageRound != null) {
    b.writeln('Average ${rating!.averageRound}.');
  }
  if (rollup?.averageScore != null) {
    final label = rating?.averageRound != null ? 'Model average' : 'Average';
    b.writeln(
        '$label ${rollup!.averageScore}. ${rollup.roundsScored} rounds scored, ${rollup.roundsFailed} failed.');
  }
  if (rollup != null && rollup.coach.isNotEmpty) {
    b.writeln();
    b.writeln('## ${PangoStrings.coach}');
    for (final item in rollup.coach) {
      final times = item.count == 0 ? '' : ' (${item.count})';
      b.writeln('- ${PangoStrings.issueType(item.type)}$times: ${item.practice}');
      final quote = item.example?['quote'];
      final better = item.example?['betterCall'];
      if (quote is String) {
        b.writeln('  "$quote"${better is String ? ' Better: $better' : ''}');
      }
    }
  }
  for (final scored in comms.rounds) {
    final number = _roundNumbered(rounds, scored.round)?.number ?? scored.round + 1;
    b.writeln();
    b.writeln('## ${PangoStrings.round(number)}');
    final rated = rating?.byRound[scored.round];
    if (rated != null) {
      b.writeln('Score ${rated.score}. ${rated.parts}.');
      if (scored.score != null) b.writeln('Model score ${scored.score}.');
    } else if (scored.score != null) {
      b.writeln('Score ${scored.score}.');
    }
    if (scored.summary != null) b.writeln(scored.summary);
    if (scored.takeaway != null) b.writeln('Takeaway: ${scored.takeaway}');
    for (final issue in scored.issues) {
      b.writeln(
          '- ${PangoStrings.issueType(issue.type)}: "${issue.quote}"');
      if (issue.whyBad != null) b.writeln('  ${issue.whyBad}');
      if (issue.betterCall != null) {
        b.writeln('  ${PangoStrings.betterCall(issue.betterCall!)}');
      }
    }
    for (final good in scored.goodMoments) {
      b.writeln('- ${PangoStrings.issueType(good.type)}: "${good.quote}"');
      if (good.whyGood != null) b.writeln('  ${good.whyGood}');
    }
  }
  return b.toString();
}

Map<String, dynamic> commsJson({
  required String mapName,
  required List<AnalysisRound> rounds,
  required Comms? comms,
  List<TranscriptSegment> segments = const [],
}) {
  final focus = _focusFor(mapName, segments);
  return {
      'map': mapName,
      if (focus != null)
        'calls': {
          'positions': focus.count(FocusKind.position),
          'abilities': focus.count(FocusKind.ability),
          'whereToPlay': focus.count(FocusKind.play),
          'agentAndPlace': focus.count(FocusKind.agent),
          'topPositions': focus.top(FocusKind.position),
          'topAbilities': focus.top(FocusKind.ability),
          'topPlays': focus.top(FocusKind.play),
          'topAgents': focus.top(FocusKind.agent),
          'callScore': rateTranscript(
            [for (final segment in segments) FocusLineIn.fromSegment(segment)],
            FocusLexicon.forMap(mapName),
          ).averageRound,
        },
      'status': comms?.status,
      'promptVersion': comms?.promptVersion,
      'averageScore': comms?.match?.averageScore,
      'rounds': [
        for (final scored in comms?.rounds ?? const <CommsRound>[])
          {
            'round': scored.round,
            'number': _roundNumbered(rounds, scored.round)?.number,
            'status': scored.status,
            'score': scored.score,
            'summary': scored.summary,
            'takeaway': scored.takeaway,
            'issues': [
              for (final issue in scored.issues)
                {
                  'type': issue.type,
                  'vodMs': issue.vodMs,
                  'speaker': issue.speaker,
                  'quote': issue.quote,
                  'whyBad': issue.whyBad,
                  'betterCall': issue.betterCall,
                  'confidence': issue.confidence,
                  'source': issue.source,
                }
            ],
            'goodMoments': [
              for (final good in scored.goodMoments)
                {
                  'type': good.type,
                  'vodMs': good.vodMs,
                  'speaker': good.speaker,
                  'quote': good.quote,
                  'whyGood': good.whyGood,
                  'confidence': good.confidence,
                  'source': good.source,
                }
            ],
          }
      ],
    };
}

String _latin1(String text) =>
    text.replaceAll(RegExp(r'[^\x00-\xFF]'), '?');

Future<Uint8List> commsPdf({
  required String mapName,
  required List<AnalysisRound> rounds,
  required Comms? comms,
  List<TranscriptSegment> segments = const [],
}) async {
  final doc = pw.Document();
  final text = commsMarkdown(
      mapName: mapName, rounds: rounds, comms: comms, segments: segments);
  doc.addPage(pw.MultiPage(
    build: (context) => [
      for (final line in text.split('\n'))
        pw.Padding(
          padding: const pw.EdgeInsets.only(bottom: 2),
          child: pw.Text(_latin1(line.replaceFirst(RegExp(r'^#+ '), ''))),
        ),
    ],
  ));
  return doc.save();
}

/// Writes `comms-report.md`, `.json` or `.pdf` into [dir]. Returns the file name.
Future<String> writeCommsReport({
  required String dir,
  required String kind,
  required String mapName,
  required List<AnalysisRound> rounds,
  required Comms? comms,
  List<TranscriptSegment> segments = const [],
}) async {
  await Directory(dir).create(recursive: true);
  final name = 'comms-report.$kind';
  final file = File(p.join(dir, name));
  switch (kind) {
    case 'md':
      await file.writeAsString(commsMarkdown(
          mapName: mapName, rounds: rounds, comms: comms, segments: segments));
    case 'json':
      await file.writeAsString(const JsonEncoder.withIndent('  ').convert(
          commsJson(
              mapName: mapName,
              rounds: rounds,
              comms: comms,
              segments: segments)));
    case 'pdf':
      await file.writeAsBytes(await commsPdf(
          mapName: mapName,
          rounds: rounds,
          comms: comms,
          segments: segments));
    default:
      throw ArgumentError(kind);
  }
  return name;
}

/// Opens [path] with the program this computer uses for that file.
Future<void> openReportFile(String path) async {
  if (Platform.isWindows) {
    await Process.run('powershell', [
      '-NoProfile',
      '-Command',
      'Start-Process -FilePath ${_psQuote(path)}',
    ]);
    return;
  }
  if (Platform.isMacOS) {
    await Process.run('open', [path]);
    return;
  }
  await Process.run('xdg-open', [path]);
}

String _psQuote(String value) => "'${value.replaceAll("'", "''")}'";

/// Opens the folder that holds [path] and selects the file.
Future<void> showReportFolder(String path) async {
  if (Platform.isWindows) {
    await Process.run('explorer.exe', ['/select,$path']);
    return;
  }
  if (Platform.isMacOS) {
    await Process.run('open', ['-R', path]);
    return;
  }
  await Process.run('xdg-open', [p.dirname(path)]);
}
