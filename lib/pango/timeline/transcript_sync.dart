// Icarus Pango addition — Apache-2.0
//
// The arithmetic behind Match Review, kept free of widgets so it can be
// tested on its own: which round and which transcript line are playing at a
// time, where a time sits on the scrubber, and which words of a line were
// changed by vocabulary correction.

import 'package:icarus/pango/model/analysis.dart';

/// Position in [rounds] (sorted by start) of the round playing at [ms]: the
/// last one that has started. A round owns the time up to the next round's
/// start, as the sidecar does when it gives comms to rounds, so the talk
/// after a round ends still belongs to it. Null before the first round.
int? roundAt(List<AnalysisRound> rounds, int ms) {
  int? found;
  for (var i = 0; i < rounds.length; i++) {
    if (rounds[i].vodStartMs > ms) break;
    found = i;
  }
  return found;
}

/// Where round [i] of [rounds] starts and stops owning time.
({int start, int end}) roundSpan(
    List<AnalysisRound> rounds, int i, int durationMs) {
  final start = rounds[i].vodStartMs;
  final end = i + 1 < rounds.length ? rounds[i + 1].vodStartMs : durationMs;
  return (start: start, end: end);
}

/// Position in [lines] (sorted by start) of the last line that started at or
/// before [ms], or null if none has.
int? lastStartedLine(List<TranscriptSegment> lines, int ms) {
  var lo = 0;
  var hi = lines.length;
  while (lo < hi) {
    final mid = (lo + hi) >> 1;
    if (lines[mid].vodStartMs <= ms) {
      lo = mid + 1;
    } else {
      hi = mid;
    }
  }
  return lo == 0 ? null : lo - 1;
}

/// How long a line stays lit after its last word, so short calls don't
/// flash past.
const speakingHoldMs = 1000;

/// Position in [lines] of the line being spoken at [ms]: the last one
/// started, while it lasts and [speakingHoldMs] after.
int? speakingLine(List<TranscriptSegment> lines, int ms) {
  final i = lastStartedLine(lines, ms);
  if (i == null) return null;
  return ms <= lines[i].vodEndMs + speakingHoldMs ? i : null;
}

/// [ms] as a fraction of [durationMs], clamped to 0..1.
double timeFraction(int ms, int durationMs) =>
    durationMs <= 0 ? 0 : (ms / durationMs).clamp(0.0, 1.0);

/// The time under [dx] on a scrubber [width] wide.
int timeAtOffset(double dx, double width, int durationMs) =>
    width <= 0 ? 0 : (dx / width * durationMs).round().clamp(0, durationMs);

/// "4:07", or "1:02:03" past an hour.
String clockLabel(int ms) {
  final total = (ms < 0 ? 0 : ms) ~/ 1000;
  final h = total ~/ 3600;
  final m = (total ~/ 60) % 60;
  final s = (total % 60).toString().padLeft(2, '0');
  return h > 0 ? '$h:${m.toString().padLeft(2, '0')}:$s' : '$m:$s';
}

/// A run of a transcript line: plain text, or the words one correction
/// produced.
class TextPiece {
  const TextPiece(this.text, [this.correction]);

  final String text;
  final TranscriptCorrection? correction;
}

/// [text] cut into pieces so each correction's output can be marked. The
/// sidecar records corrections pass by pass, not left to right, so each one
/// is found on its own: the first whole-word match of its output that no
/// earlier correction claimed. A correction that can't be found (its output
/// was changed again by a later pass) is left unmarked rather than guessed.
List<TextPiece> correctedPieces(
    String text, List<TranscriptCorrection> corrections) {
  final claimed = <({int start, int end, TranscriptCorrection c})>[];
  for (final c in corrections) {
    if (c.to.isEmpty) continue;
    var from = 0;
    while (true) {
      final at = text.indexOf(c.to, from);
      if (at < 0) break;
      final end = at + c.to.length;
      final free = claimed.every((r) => end <= r.start || at >= r.end);
      if (free && _wordEdge(text, at - 1) && _wordEdge(text, end)) {
        claimed.add((start: at, end: end, c: c));
        break;
      }
      from = at + 1;
    }
  }
  claimed.sort((a, b) => a.start.compareTo(b.start));
  final pieces = <TextPiece>[];
  var cursor = 0;
  for (final r in claimed) {
    if (r.start > cursor) pieces.add(TextPiece(text.substring(cursor, r.start)));
    pieces.add(TextPiece(text.substring(r.start, r.end), r.c));
    cursor = r.end;
  }
  if (cursor < text.length) pieces.add(TextPiece(text.substring(cursor)));
  return pieces;
}

bool _wordEdge(String text, int i) {
  if (i < 0 || i >= text.length) return true;
  return !RegExp(r'[A-Za-z0-9]').hasMatch(text[i]);
}
