// Icarus Pango addition — Apache-2.0
//
// The comms report, written beside the analysis cache as Markdown, JSON or
// PDF. The PDF sticks to Latin-1 because the built-in font has nothing else.

import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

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

String commsMarkdown({
  required String mapName,
  required List<AnalysisRound> rounds,
  required Comms? comms,
}) {
  final b = StringBuffer()..writeln('# Comms · $mapName')..writeln();
  final rollup = comms?.match;
  if (comms == null) {
    b.writeln(PangoStrings.commsNotScored);
    return b.toString();
  }
  b.writeln('Status: ${comms.status}.');
  if (rollup?.averageScore != null) {
    b.writeln(
        'Average ${rollup!.averageScore}. ${rollup.roundsScored} rounds scored, ${rollup.roundsFailed} failed.');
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
    if (scored.score != null) b.writeln('Score ${scored.score}.');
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
}) =>
    {
      'map': mapName,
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

String _latin1(String text) =>
    text.replaceAll(RegExp(r'[^\x00-\xFF]'), '?');

Future<Uint8List> commsPdf({
  required String mapName,
  required List<AnalysisRound> rounds,
  required Comms? comms,
}) async {
  final doc = pw.Document();
  final text = commsMarkdown(mapName: mapName, rounds: rounds, comms: comms);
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
}) async {
  await Directory(dir).create(recursive: true);
  final name = 'comms-report.$kind';
  final file = File(p.join(dir, name));
  switch (kind) {
    case 'md':
      await file.writeAsString(
          commsMarkdown(mapName: mapName, rounds: rounds, comms: comms));
    case 'json':
      await file.writeAsString(const JsonEncoder.withIndent('  ').convert(
          commsJson(mapName: mapName, rounds: rounds, comms: comms)));
    case 'pdf':
      await file.writeAsBytes(await commsPdf(
          mapName: mapName, rounds: rounds, comms: comms));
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
