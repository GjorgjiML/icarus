// Icarus Pango addition — Apache-2.0

import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/const/settings.dart';
import 'package:icarus/pango/comms/comms_report.dart';
import 'package:icarus/pango/match_review/match_review_screen.dart';
import 'package:icarus/pango/match_review/match_review_session.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/pango_strings.dart';
import 'package:shadcn_ui/shadcn_ui.dart';

import 'fakes.dart';

Analysis v2() => Analysis.parse(
    File('sidecar/tests/fixtures/analysis_v2.json').readAsStringSync());

void main() {
  test('the markdown report quotes the issue and the score', () {
    final a = v2();
    final text = commsMarkdown(
        mapName: a.map, rounds: a.rounds, comms: a.comms);
    expect(text, contains('Score 45'));
    expect(text, contains("they're there"));
    expect(text, contains('Better: two A Long'));
    expect(text, contains('Nobody spoke this round.'));
  });

  test('json and pdf exports keep the score', () async {
    final a = v2();
    final json = commsJson(mapName: a.map, rounds: a.rounds, comms: a.comms);
    expect(json['averageScore'], 45);
    final pdf = await commsPdf(mapName: a.map, rounds: a.rounds, comms: a.comms);
    expect(String.fromCharCodes(pdf.take(5)), '%PDF-');
  });

  testWidgets('the comms view shows the average and a weak round in red',
      (tester) async {
    tester.view.physicalSize = const Size(1600, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final session = MatchReviewSession.fromAnalysis('C:/v/scrim.mp4', v2());
    await tester.pumpWidget(ProviderScope(
      child: ShadApp(
        themeMode: ThemeMode.dark,
        darkTheme: ShadThemeData(
          brightness: Brightness.dark,
          colorScheme: Settings.tacticalVioletTheme,
        ),
        home: MatchReviewScreen(session: session, playerFactory: FakeVodPlayer.new),
      ),
    ));
    await tester.pump();

    final row = tester.widget<Text>(find.descendant(
      of: find.byType(RoundRow).first,
      matching: find.text('45'),
    ));
    expect(row.style?.color, Settings.enemyInk);

    await tester.tap(find.byKey(const ValueKey('pango-show-comms')));
    await tester.pump();
    expect(find.text('45'), findsWidgets);
    expect(find.text(PangoStrings.coach), findsOneWidget);
    expect(find.textContaining('Vague call'), findsWidgets);
    expect(find.text('Speaker 1 · 2.9s · 2 lines · 0 issues'), findsOneWidget);

    await tester.tap(find.text(PangoStrings.round(1)).last);
    await tester.pump();
    expect(find.text("they're there"), findsOneWidget);
  });
}
