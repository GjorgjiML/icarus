// Icarus Pango addition — Apache-2.0

import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/pango/match_review/match_review_setup.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/timeline/transcript_sync.dart';

AnalysisRound round(int index, int start, int end) => AnalysisRound(
      index: index,
      number: index + 1,
      half: 1,
      vodStartMs: start,
      vodEndMs: end,
      scoreBefore: const Score(ally: 0, enemy: 0),
      source: 'cv',
      confidence: 1,
    );

TranscriptSegment line(String id, int start, int end,
        {String text = 'x',
        List<TranscriptCorrection> corrections = const []}) =>
    TranscriptSegment(
      id: id,
      round: 0,
      vodStartMs: start,
      vodEndMs: end,
      text: text,
      rawText: text,
      confidence: 0.9,
      corrections: corrections,
    );

void main() {
  group('roundAt', () {
    final rounds = [round(0, 10000, 90000), round(1, 100000, 190000)];

    test('is null before the first round starts', () {
      expect(roundAt(rounds, 9999), isNull);
      expect(roundAt(const [], 5000), isNull);
    });

    test('keeps the talk after a round ends in that round', () {
      expect(roundAt(rounds, 10000), 0);
      expect(roundAt(rounds, 95000), 0);
      expect(roundAt(rounds, 100000), 1);
      expect(roundAt(rounds, 999999), 1);
    });

    test('a round spans to the next start, the last to the end', () {
      expect(roundSpan(rounds, 0, 200000), (start: 10000, end: 100000));
      expect(roundSpan(rounds, 1, 200000), (start: 100000, end: 200000));
    });
  });

  group('lines', () {
    final lines = [line('a', 1000, 2000), line('b', 5000, 6000), line('c', 5000, 9000)];

    test('lastStartedLine finds the last line at or before a time', () {
      expect(lastStartedLine(lines, 999), isNull);
      expect(lastStartedLine(lines, 1000), 0);
      expect(lastStartedLine(lines, 4999), 0);
      expect(lastStartedLine(lines, 5000), 2);
      expect(lastStartedLine(const [], 5000), isNull);
    });

    test('speakingLine holds a line a beat past its end, then lets go', () {
      expect(speakingLine(lines, 1500), 0);
      expect(speakingLine(lines, 2000 + speakingHoldMs), 0);
      expect(speakingLine(lines, 2001 + speakingHoldMs), isNull);
      expect(speakingLine(lines, 8000), 2);
    });
  });

  test('scrubber maths clamps to the video', () {
    expect(timeFraction(500, 1000), 0.5);
    expect(timeFraction(-5, 1000), 0);
    expect(timeFraction(2000, 1000), 1);
    expect(timeFraction(10, 0), 0);
    expect(timeAtOffset(50, 200, 1000), 250);
    expect(timeAtOffset(-10, 200, 1000), 0);
    expect(timeAtOffset(500, 200, 1000), 1000);
  });

  test('clockLabel', () {
    expect(clockLabel(0), '0:00');
    expect(clockLabel(247900), '4:07');
    expect(clockLabel(3723000), '1:02:03');
    expect(clockLabel(-1), '0:00');
  });

  group('correctedPieces', () {
    String marked(List<TextPiece> pieces) => pieces
        .map((p) => p.correction == null ? p.text : '[${p.text}]')
        .join();

    test('marks each correction once, left to right', () {
      const c1 = TranscriptCorrection(from: 'Two', to: '2', rule: 'numbers');
      const c2 = TranscriptCorrection(from: 'two', to: '2', rule: 'numbers');
      final pieces = correctedPieces('2 A, 2 A.', [c1, c2]);
      expect(marked(pieces), '[2] A, [2] A.');
      expect(pieces[0].correction, same(c1));
      expect(pieces[2].correction, same(c2));
    });

    test('corrections recorded out of order still land in place', () {
      final pieces = correctedPieces('Phoenix CT 2 C', const [
        TranscriptCorrection(from: 'two', to: '2', rule: 'numbers'),
        TranscriptCorrection(from: 'Fenix', to: 'Phoenix', rule: 'misheard'),
      ]);
      expect(marked(pieces), '[Phoenix] CT [2] C');
    });

    test('only whole words match', () {
      final pieces = correctedPieces('B2 is 2', const [
        TranscriptCorrection(from: 'two', to: '2', rule: 'numbers'),
      ]);
      expect(marked(pieces), 'B2 is [2]');
    });

    test('a correction that is not in the text is left unmarked', () {
      final pieces = correctedPieces('Heaven main', const [
        TranscriptCorrection(from: 'heaven', to: 'Haven', rule: 'term'),
      ]);
      expect(marked(pieces), 'Heaven main');
    });

    test('no corrections is one plain piece', () {
      expect(marked(correctedPieces('rotate B', const [])), 'rotate B');
      expect(correctedPieces('', const []), isEmpty);
    });
  });

  test('guessMap reads the map from the file name', () {
    expect(guessMap(r'D:\vods\Scrim Haven 2026-11-20.mp4')?.name, 'haven');
    expect(guessMap('/v/aether_sunset.mkv')?.name, 'sunset');
    expect(guessMap('/v/match.mp4'), isNull);
  });

  test('formatBytes', () {
    expect(formatBytes(3087284237), '3.1 GB');
    expect(formatBytes(483546902), '484 MB');
  });
}
