// Icarus Pango addition — Apache-2.0

import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/const/settings.dart';
import 'package:icarus/pango/match_review/match_review_screen.dart';
import 'package:icarus/pango/match_review/match_review_session.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/pango_strings.dart';
import 'package:icarus/pango/sidecar/sidecar_client.dart';
import 'package:shadcn_ui/shadcn_ui.dart';

import 'analysis_test.dart' show fixturePath;
import 'fakes.dart';

Analysis fixtureAnalysis() =>
    Analysis.parse(File(fixturePath).readAsStringSync());

void main() {
  late FakeVodPlayer player;

  Future<void> pumpScreen(WidgetTester tester, MatchReviewSession session) async {
    tester.view.physicalSize = const Size(1600, 900);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    player = FakeVodPlayer(durationMs: session.durationMs);
    await tester.pumpWidget(ProviderScope(
      child: ShadApp(
        themeMode: ThemeMode.dark,
        darkTheme: ShadThemeData(
          brightness: Brightness.dark,
          colorScheme: Settings.tacticalVioletTheme,
        ),
        home: MatchReviewScreen(session: session, playerFactory: () => player),
      ),
    ));
    await tester.pump();
  }

  testWidgets('lists rounds with side, score, result and doubt', (tester) async {
    await pumpScreen(
        tester, MatchReviewSession.fromAnalysis('C:/v/scrim.mp4', fixtureAnalysis()));
    expect(player.opened, 'C:/v/scrim.mp4');
    expect(find.text('Match Review · Haven'), findsOneWidget);
    final rows = find.byType(RoundRow);
    expect(rows, findsNWidgets(3));
    expect(find.descendant(of: rows.at(1), matching: find.text('0–1')),
        findsOneWidget);
    // Sides only where the user said where the team started.
    expect(find.byIcon(LucideIcons.swords), findsNWidgets(2));
    expect(find.text(PangoStrings.lost), findsNWidgets(2));
    // Round 2 was found at 60% confidence: flagged.
    expect(find.descendant(of: rows.at(1), matching: find.byIcon(LucideIcons.triangleAlert)),
        findsOneWidget);
    expect(find.descendant(of: rows.at(0), matching: find.byIcon(LucideIcons.triangleAlert)),
        findsNothing);
    expect(find.text('1 note'), findsOneWidget);
  });

  testWidgets('clicking a round seeks to its start and shows its comms',
      (tester) async {
    await pumpScreen(
        tester, MatchReviewSession.fromAnalysis('v.mp4', fixtureAnalysis()));
    expect(find.text('Comms · Round 1'), findsOneWidget);
    expect(find.text('End goal might be B to A.'), findsOneWidget);

    await tester.tap(find.byType(RoundRow).at(1));
    await tester.pump();
    expect(player.seeks.last, 159000);
    expect(find.text('Comms · Round 2'), findsOneWidget);
    expect(find.byType(TranscriptLine), findsNWidgets(2));
    expect(find.text('End goal might be B to A.'), findsNothing);
  });

  testWidgets('the transcript follows playback and a line click seeks',
      (tester) async {
    await pumpScreen(
        tester, MatchReviewSession.fromAnalysis('v.mp4', fixtureAnalysis()));
    player.advanceTo(202900);
    await tester.pump();
    final lines = find.byType(TranscriptLine);
    expect(tester.widget<TranscriptLine>(lines.at(0)).speaking, isTrue);
    expect(tester.widget<TranscriptLine>(lines.at(1)).speaking, isFalse);

    await tester.tap(lines.at(1));
    await tester.pump();
    expect(player.seeks.last, 240200);
    expect(tester.widget<TranscriptLine>(lines.at(1)).speaking, isTrue);
  });

  testWidgets('a corrected word is underlined and keeps what was heard',
      (tester) async {
    await pumpScreen(
        tester, MatchReviewSession.fromAnalysis('v.mp4', fixtureAnalysis()));
    await tester.tap(find.byType(RoundRow).at(1));
    await tester.pump();
    final phoenix = tester.widget<Text>(find.text('Phoenix'));
    expect(phoenix.style!.decoration, TextDecoration.underline);
    expect(find.byWidgetPredicate((w) => w is ShadTooltip), findsWidgets);
  });

  testWidgets('keys: space plays, arrows seek and step rounds', (tester) async {
    await pumpScreen(
        tester, MatchReviewSession.fromAnalysis('v.mp4', fixtureAnalysis()));
    await tester.sendKeyEvent(LogicalKeyboardKey.space);
    expect(player.playing.value, isTrue);
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
    await tester.pump();
    expect(player.seeks.last, 159000);
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
    expect(player.seeks.last, 164000);
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowUp);
    expect(player.seeks.last, 53500);
  });

  testWidgets('the scrubber seeks where it is clicked', (tester) async {
    await pumpScreen(
        tester, MatchReviewSession.fromAnalysis('v.mp4', fixtureAnalysis()));
    final box = tester.getRect(find.byType(RoundScrubber));
    await tester.tapAt(Offset(box.left + box.width / 2, box.center.dy));
    expect(player.seeks.last, closeTo(2617000 / 2, 2617000 / box.width + 1));
  });

  testWidgets('a live run shows its stage, then comms as they arrive',
      (tester) async {
    final started = <FakeProcess>[];
    final session = MatchReviewSession.pending(
      const AnalyzeRequest(vodPath: 'v.mp4', map: 'haven'),
      durationMs: 400000,
    );
    await tester.runAsync(() async {
      session.run(fakeClient(started));
      await Future<void>.delayed(const Duration(milliseconds: 10));
    });
    await pumpScreen(tester, session);
    final process = started.single;
    final id = process.requests.single['id'];
    await tester.runAsync(() async {
      process
        ..send({'id': id, 'event': 'progress', 'stage': 'asr', 'pct': 0.25, 'message': 'Round 1 of 2'})
        ..send({
          'id': id, 'event': 'round',
          'round': {
            'index': 0, 'number': 1, 'half': 1, 'vodStartMs': 1000, 'vodEndMs': 90000,
            'scoreBefore': {'ally': 0, 'enemy': 0}, 'source': 'cv', 'confidence': 0.9,
          },
        });
      await Future<void>.delayed(const Duration(milliseconds: 10));
    });
    await tester.pump();
    expect(find.byType(RunBanner), findsOneWidget);
    expect(find.textContaining('Transcribe the comms · Round 1 of 2'), findsOneWidget);
    expect(find.text(PangoStrings.commsPending), findsOneWidget);

    await tester.runAsync(() async {
      process.send({
        'id': id, 'event': 'segments', 'round': 0,
        'segments': [
          {'id': 'r0s0', 'round': 0, 'vodStartMs': 2000, 'vodEndMs': 3000,
           'text': 'one on Heaven', 'rawText': 'one on Heaven', 'confidence': 0.3},
        ],
      });
      await Future<void>.delayed(const Duration(milliseconds: 10));
    });
    await tester.pump();
    expect(find.text(PangoStrings.commsPending), findsNothing);
    expect(find.byType(TranscriptLine), findsOneWidget);

    await tester.runAsync(() async {
      process.send({'id': id, 'result': <String, dynamic>{}});
      await Future<void>.delayed(const Duration(milliseconds: 10));
    });
    await tester.pump();
    expect(find.byType(RunBanner), findsNothing);
  });

  testWidgets('the playback copy takes over at the same moment and play state',
      (tester) async {
    final copy = Completer<String?>();
    await pumpScreen(tester, _CopySession(copy.future));
    expect(player.opened, 'v.mp4');
    player.advanceTo(42000);
    player.isPlaying = true;
    copy.complete('C:/cache/proxy.mp4');
    await tester.pump();
    await tester.pump();
    expect(player.opened, 'C:/cache/proxy.mp4');
    expect(player.seeks.last, 42000);
    expect(player.playing.value, isTrue);
  });

  testWidgets('closing the screen releases the player', (tester) async {
    await pumpScreen(
        tester, MatchReviewSession.fromAnalysis('v.mp4', fixtureAnalysis()));
    await tester.pumpWidget(const SizedBox());
    expect(player.disposed, isTrue);
  });
}

class _CopySession extends MatchReviewSession {
  _CopySession(this._copy) : super.fromAnalysis('v.mp4', fixtureAnalysis());

  final Future<String?> _copy;

  @override
  Future<String?> playbackCopy({String? root, SidecarClient? client}) => _copy;
}
