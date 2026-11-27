// Icarus Pango addition — Apache-2.0
//
// Match Review: the VOD in the middle with its rounds marked on the
// scrubber, the rounds on the left and the comms of the playing round on
// the right. Clicking a round or a line jumps the video there; the
// transcript follows playback. Every detected value shows how sure it is.

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:icarus/const/maps.dart';
import 'package:icarus/const/settings.dart';
import 'package:icarus/pango/assets/assets_controller.dart';
import 'package:icarus/pango/comms/comms_dashboard.dart';
import 'package:icarus/pango/match_review/match_review_session.dart';
import 'package:icarus/pango/match_review/snapshot_panel.dart';
import 'package:icarus/pango/match_review/vod_player.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/pango_strings.dart';
import 'package:icarus/pango/voices.dart';
import 'package:icarus/pango/timeline/transcript_sync.dart';
import 'package:icarus/widgets/eased_route_transition.dart';
import 'package:icarus/widgets/loading_spinner.dart';
import 'package:icarus/widgets/window_chrome.dart';
import 'package:shadcn_ui/shadcn_ui.dart';

/// Below this a detected round is flagged in the list.
const lowRoundConfidence = 0.8;

/// Below this a transcript line is dimmed.
const lowLineConfidence = 0.5;

const _speakerColors = <Color>[
  Color(0xFF7EB6FF),
  Color(0xFFFFB020),
  Color(0xFF5DCAA5),
  Color(0xFFE37DC3),
  Color(0xFFC4B5FD),
];

Color speakerColor(String name) {
  var n = 0;
  for (final unit in name.codeUnits) {
    n = (n + unit) % _speakerColors.length;
  }
  return _speakerColors[n];
}

class MatchReviewScreen extends StatefulWidget {
  const MatchReviewScreen(
      {super.key, required this.session, this.playerFactory});

  /// Owned by the screen from here on: disposing the screen cancels a run
  /// still going. What finished is in the cache for next time.
  final MatchReviewSession session;
  final VodPlayerFactory? playerFactory;

  static Route<void> route(MatchReviewSession session,
          {VodPlayerFactory? playerFactory}) =>
      PageRouteBuilder<void>(
        pageBuilder: (_, __, ___) =>
            MatchReviewScreen(session: session, playerFactory: playerFactory),
        transitionDuration: const Duration(milliseconds: 200),
        reverseTransitionDuration: const Duration(milliseconds: 150),
        transitionsBuilder: (_, animation, __, child) =>
            EasedRouteTransition(animation: animation, child: child),
      );

  @override
  State<MatchReviewScreen> createState() => _MatchReviewScreenState();
}

class _MatchReviewScreenState extends State<MatchReviewScreen> {
  late final VodPlayer _player;
  int? _round;
  var _center = _Center.video;

  MatchReviewSession get _session => widget.session;

  @override
  void initState() {
    super.initState();
    _player = (widget.playerFactory ?? MediaKitVodPlayer.new)();
    _player.open(_session.vodPath);
    _player.positionMs.addListener(_followPlayback);
    _session.addListener(_onSession);
    _followPlayback();
    unawaited(_usePlaybackCopy());
  }

  /// Swaps the original for the smooth copy once it exists, at the same
  /// moment and play state. Times match because the copy keeps the clock.
  Future<void> _usePlaybackCopy() async {
    final copy = await _session.playbackCopy();
    if (copy == null || !mounted) return;
    final position = _player.positionMs.value;
    final wasPlaying = _player.playing.value;
    await _player.open(copy);
    if (!mounted) return;
    await _player.seek(position);
    if (wasPlaying && mounted) await _player.playOrPause();
    if (mounted && _session.playbackCopyReason != null) {
      Settings.showToast(
        message: PangoStrings.playbackCopyReady,
        backgroundColor: Settings.tacticalVioletTheme.primary,
      );
    }
  }

  @override
  void dispose() {
    _player.positionMs.removeListener(_followPlayback);
    _session.removeListener(_onSession);
    _player.dispose();
    _session.dispose();
    super.dispose();
  }

  void _onSession() {
    setState(() {});
    _followPlayback();
  }

  void _followPlayback() {
    final round = roundAt(_session.rounds, _player.positionMs.value) ??
        (_session.rounds.isEmpty ? null : 0);
    if (round != _round) setState(() => _round = round);
  }

  int get _durationMs {
    final d = _player.durationMs.value;
    return d > 0 ? d : _session.durationMs;
  }

  void _seekRound(int i) {
    if (i < 0 || i >= _session.rounds.length) return;
    _player.seek(_session.rounds[i].vodStartMs);
  }

  KeyEventResult _onKey(FocusNode node, KeyEvent event) {
    if (event is KeyUpEvent) return KeyEventResult.ignored;
    final position = _player.positionMs.value;
    switch (event.logicalKey) {
      case LogicalKeyboardKey.space:
        if (event is KeyRepeatEvent) return KeyEventResult.handled;
        _player.playOrPause();
      case LogicalKeyboardKey.arrowLeft:
        _player.seek(position - 5000);
      case LogicalKeyboardKey.arrowRight:
        _player.seek(position + 5000);
      case LogicalKeyboardKey.arrowUp:
        _seekRound((_round ?? 0) - 1);
      case LogicalKeyboardKey.arrowDown:
        _seekRound(_round == null ? 0 : _round! + 1);
      default:
        return KeyEventResult.ignored;
    }
    return KeyEventResult.handled;
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Focus(
        autofocus: true,
        onKeyEvent: _onKey,
        child: Column(
          children: [
            _ReviewStrip(map: _session.map),
            if (_session.running || _session.failure != null)
              RunBanner(session: _session),
            Expanded(
              child: Padding(
                padding: const EdgeInsets.all(8),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    SizedBox(
                      width: 232,
                      child: _Panel(
                        child: Consumer(
                          builder: (context, ref, _) => _RoundList(
                            session: _session,
                            selected: _round,
                            weakScore: ref.watch(assetsControllerProvider
                                .select((s) => s.settings.weakRoundScore)),
                            onSelect: _seekRound,
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: _Panel(
                        child: Column(
                          children: [
                            _CenterSwitch(
                              center: _center,
                              onVideo: () =>
                                  setState(() => _center = _Center.video),
                              onSnapshots: () =>
                                  setState(() => _center = _Center.snapshots),
                              onComms: () =>
                                  setState(() => _center = _Center.comms),
                            ),
                            Expanded(
                              child: _center == _Center.comms
                                  ? CommsDashboard(
                                      session: _session,
                                      onSelectRound: _seekRound,
                                    )
                                  : ColoredBox(
                                      color: Colors.black,
                                      child: Stack(
                                        fit: StackFit.expand,
                                        children: [
                                          Offstage(
                                            offstage:
                                                _center != _Center.video,
                                            child: _player.view(),
                                          ),
                                          if (_center == _Center.snapshots &&
                                              _round != null)
                                            SnapshotPanel(
                                              key: ValueKey(_session
                                                  .rounds[_round!].index),
                                              session: _session,
                                              player: _player,
                                              round: _session.rounds[_round!],
                                            ),
                                        ],
                                      ),
                                    ),
                            ),
                            ValueListenableBuilder<int>(
                              valueListenable: _player.durationMs,
                              builder: (context, _, __) => _Transport(
                                player: _player,
                                rounds: _session.rounds,
                                selected: _round,
                                durationMs: _durationMs,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    SizedBox(
                      width: 360,
                      child: _Panel(
                        child: _round == null
                            ? const SizedBox.shrink()
                            : TranscriptPanel(
                                key: ValueKey(_round),
                                session: _session,
                                roundIndex: _round!,
                                player: _player,
                              ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _Panel extends StatelessWidget {
  const _Panel({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: theme.card,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: theme.border),
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(11),
        child: child,
      ),
    );
  }
}

class _ReviewStrip extends StatelessWidget {
  const _ReviewStrip({required this.map});

  final String map;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    final mapValue = MapValue.values.where((m) => m.name == map).firstOrNull;
    return AppWindowStrip(
      child: Stack(
        children: [
          Row(
            children: [
              const SizedBox(width: 6),
              ShadTooltip(
                builder: (context) => const Text(PangoStrings.back),
                child: ShadIconButton.ghost(
                  width: 28,
                  height: 28,
                  foregroundColor: theme.mutedForeground,
                  hoverForegroundColor: theme.foreground,
                  onPressed: () => Navigator.pop(context),
                  icon: const Icon(LucideIcons.house300, size: 18),
                ),
              ),
              const IcarusWordmark(),
              const Expanded(child: WindowDragArea(child: SizedBox.expand())),
            ],
          ),
          Center(
            child: IgnorePointer(
              child: Text(
                [
                  PangoStrings.title,
                  if (mapValue != null) Maps.displayName(mapValue),
                ].join(' · '),
                style: TextStyle(
                  fontSize: 14,
                  fontWeight: FontWeight.w400,
                  color: theme.foreground,
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// A run still going (or failed) above the review: what stage it is in, how
/// far, and the way to stop or retry it.
class RunBanner extends StatefulWidget {
  const RunBanner({super.key, required this.session});

  final MatchReviewSession session;

  @override
  State<RunBanner> createState() => _RunBannerState();
}

class _RunBannerState extends State<RunBanner> {
  bool _details = false;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    final session = widget.session;
    final failure = session.failure;
    final progress = session.progress;
    return Container(
      padding: const EdgeInsets.fromLTRB(16, 8, 8, 8),
      decoration: BoxDecoration(
        border: Border(bottom: BorderSide(color: theme.border)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              if (failure == null) ...[
                const SizedBox.square(
                    dimension: 14, child: LoadingSpinner(strokeWidth: 2)),
                const SizedBox(width: 10),
              ] else ...[
                Icon(LucideIcons.circleAlert,
                    size: 16, color: theme.destructive),
                const SizedBox(width: 10),
              ],
              Expanded(
                child: Text(
                  failure != null
                      ? failure.userMessage
                      : [
                          if (progress != null) stageLabel(progress.stage),
                          if (progress != null && progress.message.isNotEmpty)
                            progress.message,
                        ].join(' · '),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontSize: 14, color: theme.foreground),
                ),
              ),
              if (failure == null && progress != null) ...[
                SizedBox(
                  width: 160,
                  child: ShadProgress(value: progress.pct, minHeight: 4),
                ),
                const SizedBox(width: 12),
              ],
              if (failure != null)
                ShadButton.ghost(
                  height: 28,
                  onPressed: () => setState(() => _details = !_details),
                  child: Text(_details
                      ? PangoStrings.hideDetails
                      : PangoStrings.showDetails),
                ),
              if (failure != null && !failure.cancelled)
                ShadButton.outline(
                  height: 28,
                  onPressed: session.retry,
                  child: const Text(PangoStrings.retry),
                )
              else if (failure == null)
                ShadButton.ghost(
                  height: 28,
                  onPressed: session.cancel,
                  child: const Text(PangoStrings.cancel),
                ),
            ],
          ),
          if (_details && failure != null)
            Container(
              margin: const EdgeInsets.only(top: 8),
              padding: const EdgeInsets.all(8),
              constraints: const BoxConstraints(maxHeight: 160),
              decoration: BoxDecoration(
                color: theme.background,
                borderRadius: BorderRadius.circular(8),
                border: Border.all(color: theme.border),
              ),
              child: SingleChildScrollView(
                reverse: true,
                child: SelectableText(
                  [
                    '${failure.code}: ${failure.message}',
                    ...session.log,
                  ].join('\n'),
                  style: TextStyle(
                    fontSize: 12,
                    fontFamily: 'monospace',
                    color: theme.mutedForeground,
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

enum _Center { video, snapshots, comms }

class _RoundList extends StatelessWidget {
  const _RoundList({
    required this.session,
    required this.selected,
    required this.weakScore,
    required this.onSelect,
  });

  final MatchReviewSession session;
  final int? selected;
  final int weakScore;
  final ValueChanged<int> onSelect;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    final rounds = session.rounds;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const _PanelTitle(PangoStrings.rounds),
        Expanded(
          child: rounds.isEmpty
              ? Padding(
                  padding: const EdgeInsets.all(16),
                  child: session.running
                      ? const Align(
                          alignment: Alignment.topCenter,
                          child: SizedBox.square(
                              dimension: 18, child: LoadingSpinner()),
                        )
                      : Text(
                          PangoStrings.noRounds,
                          style: TextStyle(
                              fontSize: 14, color: theme.mutedForeground),
                        ),
                )
              : ListView.builder(
                  padding: const EdgeInsets.fromLTRB(8, 0, 8, 8),
                  itemCount: rounds.length,
                  itemBuilder: (context, i) => RoundRow(
                    round: rounds[i],
                    score: session.commsFor(rounds[i].index)?.score,
                    weakScore: weakScore,
                    selected: i == selected,
                    onTap: () => onSelect(i),
                  ),
                ),
        ),
        if (session.warnings.isNotEmpty)
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
            child: ShadTooltip(
              builder: (context) => ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 320),
                child: Text(session.warnings.join('\n')),
              ),
              child: Row(
                children: [
                  Icon(LucideIcons.info,
                      size: 14, color: theme.mutedForeground),
                  const SizedBox(width: 6),
                  Text(
                    '${session.warnings.length} '
                    '${session.warnings.length == 1 ? 'note' : 'notes'}',
                    style:
                        TextStyle(fontSize: 12, color: theme.mutedForeground),
                  ),
                ],
              ),
            ),
          ),
      ],
    );
  }
}

class _PanelTitle extends StatelessWidget {
  const _PanelTitle(this.text);

  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
      child: Text(
        text,
        style: TextStyle(
          fontSize: 12,
          fontWeight: FontWeight.w600,
          color: Settings.tacticalVioletTheme.mutedForeground,
        ),
      ),
    );
  }
}

/// One round: its number, the side the team played (only when known), the
/// score going in, who won, and a flag when the detection is unsure.
class RoundRow extends StatefulWidget {
  const RoundRow({
    super.key,
    required this.round,
    required this.selected,
    required this.onTap,
    this.score,
    this.weakScore = 50,
  });

  final AnalysisRound round;
  final int? score;
  final int weakScore;
  final bool selected;
  final VoidCallback onTap;

  @override
  State<RoundRow> createState() => _RoundRowState();
}

class _RoundRowState extends State<RoundRow> {
  bool _hover = false;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    final r = widget.round;
    final side = r.side;
    final winner = r.winner;
    return MouseRegion(
      cursor: SystemMouseCursors.click,
      onEnter: (_) => setState(() => _hover = true),
      onExit: (_) => setState(() => _hover = false),
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: widget.onTap,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 150),
          curve: Settings.easeOut,
          height: 36,
          padding: const EdgeInsets.symmetric(horizontal: 8),
          decoration: widget.selected
              ? Settings.raisedSurface(8)
              : BoxDecoration(
                  color: _hover ? theme.secondary.withValues(alpha: 0.5) : null,
                  borderRadius: BorderRadius.circular(8),
                ),
          child: Row(
            children: [
              SizedBox(
                width: 28,
                child: Text(
                  '${r.number}',
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: widget.selected
                        ? theme.foreground
                        : theme.mutedForeground,
                  ),
                ),
              ),
              SizedBox(
                width: 22,
                child: side == null
                    ? null
                    : ShadTooltip(
                        builder: (context) => Text(side == RoundSide.attack
                            ? PangoStrings.attack
                            : PangoStrings.defense),
                        child: Icon(
                          side == RoundSide.attack
                              ? LucideIcons.swords
                              : LucideIcons.shield,
                          size: 14,
                          color: side == RoundSide.attack
                              ? Settings.attackColor
                              : Settings.defenderColor,
                        ),
                      ),
              ),
              Text(
                '${r.scoreBefore.ally}–${r.scoreBefore.enemy}',
                style: TextStyle(fontSize: 14, color: theme.foreground),
              ),
              const Spacer(),
              if (r.confidence < lowRoundConfidence) ...[
                ShadTooltip(
                  builder: (context) =>
                      Text(PangoStrings.roundConfidence(r.confidence)),
                  child: Icon(LucideIcons.triangleAlert,
                      size: 14, color: theme.mutedForeground),
                ),
                const SizedBox(width: 8),
              ],
              if (widget.score != null) ...[
                Text(
                  '${widget.score}',
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: commsScoreColor(widget.score, widget.weakScore),
                  ),
                ),
                const SizedBox(width: 8),
              ],
              if (winner != null)
                Text(
                  winner == RoundWinner.ally
                      ? PangoStrings.won
                      : PangoStrings.lost,
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                    color: winner == RoundWinner.ally
                        ? Settings.allyInk
                        : Settings.enemyInk,
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Play/pause, the time, and the scrubber with every round's start marked.
class _Transport extends StatelessWidget {
  const _Transport({
    required this.player,
    required this.rounds,
    required this.selected,
    required this.durationMs,
  });

  final VodPlayer player;
  final List<AnalysisRound> rounds;
  final int? selected;
  final int durationMs;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 4, 16, 8),
      child: Row(
        children: [
          ValueListenableBuilder<bool>(
            valueListenable: player.playing,
            builder: (context, playing, _) => ShadTooltip(
              builder: (context) =>
                  Text(playing ? PangoStrings.pause : PangoStrings.play),
              child: ShadIconButton.ghost(
                width: 32,
                height: 32,
                foregroundColor: theme.mutedForeground,
                hoverForegroundColor: theme.foreground,
                onPressed: player.playOrPause,
                icon: Icon(playing ? LucideIcons.pause : LucideIcons.play,
                    size: 18),
              ),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: RoundScrubber(
              player: player,
              rounds: rounds,
              selected: selected,
              durationMs: durationMs,
            ),
          ),
          const SizedBox(width: 12),
          ValueListenableBuilder<int>(
            valueListenable: player.positionMs,
            builder: (context, ms, _) => Text(
              '${clockLabel(ms)} / ${clockLabel(durationMs)}',
              style: TextStyle(
                fontSize: 12,
                fontFeatures: const [FontFeature.tabularFigures()],
                color: theme.mutedForeground,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class RoundScrubber extends StatelessWidget {
  const RoundScrubber({
    super.key,
    required this.player,
    required this.rounds,
    required this.selected,
    required this.durationMs,
  });

  final VodPlayer player;
  final List<AnalysisRound> rounds;
  final int? selected;
  final int durationMs;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(builder: (context, constraints) {
      final width = constraints.maxWidth;
      void seekTo(double dx) =>
          player.seek(timeAtOffset(dx, width, durationMs));
      return MouseRegion(
        cursor: SystemMouseCursors.click,
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTapDown: (d) => seekTo(d.localPosition.dx),
          onHorizontalDragUpdate: (d) => seekTo(d.localPosition.dx),
          child: SizedBox(
            height: 28,
            child: ValueListenableBuilder<int>(
              valueListenable: player.positionMs,
              builder: (context, ms, _) => CustomPaint(
                size: Size(width, 28),
                painter: _ScrubberPainter(
                  position: timeFraction(ms, durationMs),
                  marks: [
                    for (final r in rounds)
                      timeFraction(r.vodStartMs, durationMs)
                  ],
                  selected: selected == null || rounds.isEmpty
                      ? null
                      : () {
                          final span = roundSpan(rounds, selected!, durationMs);
                          return (
                            timeFraction(span.start, durationMs),
                            timeFraction(span.end, durationMs),
                          );
                        }(),
                ),
              ),
            ),
          ),
        ),
      );
    });
  }
}

class _ScrubberPainter extends CustomPainter {
  _ScrubberPainter(
      {required this.position, required this.marks, required this.selected});

  final double position;
  final List<double> marks;
  final (double, double)? selected;

  @override
  void paint(Canvas canvas, Size size) {
    const theme = Settings.tacticalVioletTheme;
    final mid = size.height / 2;
    final track = RRect.fromLTRBR(
        0, mid - 2, size.width, mid + 2, const Radius.circular(2));
    canvas.drawRRect(track, Paint()..color = theme.secondary);
    final span = selected;
    if (span != null) {
      canvas.drawRect(
        Rect.fromLTRB(
            span.$1 * size.width, mid - 2, span.$2 * size.width, mid + 2),
        Paint()..color = theme.input,
      );
    }
    canvas.drawRRect(
      RRect.fromLTRBR(
          0, mid - 2, position * size.width, mid + 2, const Radius.circular(2)),
      Paint()..color = Settings.accentInk,
    );
    final tick = Paint()
      ..color = theme.mutedForeground
      ..strokeWidth = 1;
    for (final m in marks) {
      final x = (m * size.width).roundToDouble() + 0.5;
      canvas.drawLine(Offset(x, mid - 7), Offset(x, mid + 7), tick);
    }
    canvas.drawCircle(Offset(position * size.width, mid), 6,
        Paint()..color = theme.foreground);
  }

  @override
  bool shouldRepaint(_ScrubberPainter old) =>
      old.position != position ||
      old.selected != selected ||
      old.marks.length != marks.length;
}

/// The comms of one round, the line being spoken lit, following playback.
class TranscriptPanel extends StatefulWidget {
  const TranscriptPanel({
    super.key,
    required this.session,
    required this.roundIndex,
    required this.player,
  });

  final MatchReviewSession session;
  final int roundIndex;
  final VodPlayer player;

  @override
  State<TranscriptPanel> createState() => _TranscriptPanelState();
}

class _TranscriptPanelState extends State<TranscriptPanel> {
  final _keys = <String, GlobalKey>{};
  int? _speaking;
  int? _lastStarted;

  List<TranscriptSegment> get _lines => widget.session
      .segmentsFor(widget.session.rounds[widget.roundIndex].index);

  CommsItem? _mark(String id, {required bool good}) {
    final grade =
        widget.session.commsFor(widget.session.rounds[widget.roundIndex].index);
    final items = good ? grade?.goodMoments : grade?.issues;
    for (final item in items ?? const <CommsItem>[]) {
      if (item.segment == id) return item;
    }
    return null;
  }

  @override
  void initState() {
    super.initState();
    widget.player.positionMs.addListener(_follow);
    _follow();
  }

  @override
  void dispose() {
    widget.player.positionMs.removeListener(_follow);
    super.dispose();
  }

  void _follow() {
    final lines = _lines;
    final ms = widget.player.positionMs.value;
    final speaking = speakingLine(lines, ms);
    final last = lastStartedLine(lines, ms);
    if (speaking == _speaking && last == _lastStarted) return;
    final moved = last != _lastStarted;
    setState(() {
      _speaking = speaking;
      _lastStarted = last;
    });
    if (moved && last != null && widget.player.playing.value) {
      final target = _keys[lines[last].id]?.currentContext;
      if (target != null) {
        Scrollable.ensureVisible(
          target,
          alignment: 0.3,
          duration: const Duration(milliseconds: 200),
          curve: Settings.easeOut,
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    final session = widget.session;
    final round = session.rounds[widget.roundIndex];
    final lines = _lines;
    final transcribed = session.transcribedRounds.contains(round.index);
    Widget body;
    if (lines.isNotEmpty) {
      body = SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(8, 0, 8, 8),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            for (var i = 0; i < lines.length; i++)
              TranscriptLine(
                key: _keys.putIfAbsent(lines[i].id, GlobalKey.new),
                segment: lines[i],
                speaking: i == _speaking,
                issue: _mark(lines[i].id, good: false),
                good: _mark(lines[i].id, good: true),
                onTap: () => widget.player.seek(lines[i].vodStartMs),
              ),
          ],
        ),
      );
    } else if (!transcribed && session.running) {
      body = Padding(
        padding: const EdgeInsets.all(16),
        child: Row(
          children: [
            const SizedBox.square(
                dimension: 14, child: LoadingSpinner(strokeWidth: 2)),
            const SizedBox(width: 10),
            Text(PangoStrings.commsPending,
                style: TextStyle(fontSize: 14, color: theme.mutedForeground)),
          ],
        ),
      );
    } else {
      body = Padding(
        padding: const EdgeInsets.all(16),
        child: Text(
          transcribed || session.hasTranscript
              ? PangoStrings.noComms
              : PangoStrings.commsMissing,
          style: TextStyle(fontSize: 14, color: theme.mutedForeground),
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Row(
          children: [
            Expanded(
              child: _PanelTitle(
                  '${PangoStrings.comms} · ${PangoStrings.round(round.number)}'),
            ),
            const TextButton(
              key: ValueKey('pango-forget-voices'),
              onPressed: forgetVoices,
              child: Text(PangoStrings.forgetVoices),
            ),
          ],
        ),
        Expanded(child: body),
      ],
    );
  }
}

/// One transcript line: when it was said and what, with the words the
/// vocabulary pass changed underlined (hover shows what was heard).
class TranscriptLine extends StatefulWidget {
  const TranscriptLine({
    super.key,
    required this.segment,
    required this.speaking,
    required this.onTap,
    this.issue,
    this.good,
  });

  final TranscriptSegment segment;
  final bool speaking;
  final CommsItem? issue;
  final CommsItem? good;
  final VoidCallback onTap;

  @override
  State<TranscriptLine> createState() => _TranscriptLineState();
}

class _TranscriptLineState extends State<TranscriptLine> {
  bool _hover = false;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    final s = widget.segment;
    final unsure = s.confidence < lowLineConfidence;
    final ink = unsure ? theme.mutedForeground : theme.foreground;
    final style = TextStyle(fontSize: 14, height: 1.4, color: ink);
    final text = Text.rich(
      TextSpan(
        style: style,
        children: [
          for (final piece in correctedPieces(s.text, s.corrections))
            if (piece.correction == null)
              TextSpan(text: piece.text)
            else
              WidgetSpan(
                alignment: PlaceholderAlignment.baseline,
                baseline: TextBaseline.alphabetic,
                child: ShadTooltip(
                  builder: (context) =>
                      Text(PangoStrings.heard(piece.correction!.from)),
                  child: Text(
                    piece.text,
                    style: style.copyWith(
                      decoration: TextDecoration.underline,
                      decorationStyle: TextDecorationStyle.dotted,
                      decorationColor: theme.mutedForeground,
                    ),
                  ),
                ),
              ),
        ],
      ),
    );
    final row = AnimatedContainer(
      duration: const Duration(milliseconds: 150),
      curve: Settings.easeOut,
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
      decoration: widget.speaking
          ? Settings.raisedSurface(8)
          : BoxDecoration(
              color: _hover ? theme.secondary.withValues(alpha: 0.5) : null,
              borderRadius: BorderRadius.circular(8),
            ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (s.speaker != null)
            Padding(
              padding: const EdgeInsets.only(top: 2, right: 6),
              child: Text(
                s.speaker!,
                style: TextStyle(fontSize: 12, color: speakerColor(s.speaker!)),
              ),
            ),
          SizedBox(
            width: 44,
            child: Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Text(
                clockLabel(s.vodStartMs),
                style: TextStyle(
                  fontSize: 12,
                  fontFeatures: const [FontFeature.tabularFigures()],
                  color: theme.mutedForeground,
                ),
              ),
            ),
          ),
          Expanded(child: text),
        ],
      ),
    );
    final issue = widget.issue;
    final good = widget.good;
    final marked = issue ?? good;
    final body = marked == null
        ? row
        : DecoratedBox(
            decoration: BoxDecoration(
              border: Border(
                left: BorderSide(
                  color: issue != null ? Settings.enemyInk : Settings.allyInk,
                  width: 3,
                ),
              ),
            ),
            child: row,
          );
    final tip = issue != null
        ? '${issue.whyBad ?? ''}\n${issue.betterCall == null ? '' : PangoStrings.betterCall(issue.betterCall!)}'
        : good?.whyGood;
    return MouseRegion(
      cursor: SystemMouseCursors.click,
      onEnter: (_) => setState(() => _hover = true),
      onExit: (_) => setState(() => _hover = false),
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: widget.onTap,
        child: tip != null && tip.trim().isNotEmpty
            ? ShadTooltip(
                builder: (context) => ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 280),
                  child: Text(tip.trim()),
                ),
                child: body,
              )
            : unsure
                ? ShadTooltip(
                    builder: (context) => const Text(PangoStrings.unsureLine),
                    child: body,
                  )
                : body,
      ),
    );
  }
}

class _CenterSwitch extends StatelessWidget {
  const _CenterSwitch({
    required this.center,
    required this.onVideo,
    required this.onSnapshots,
    required this.onComms,
  });

  final _Center center;
  final VoidCallback onVideo;
  final VoidCallback onSnapshots;
  final VoidCallback onComms;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 4, 8, 0),
      child: Row(
        children: [
          TextButton(
            key: const ValueKey('pango-show-video'),
            onPressed: center == _Center.video ? null : onVideo,
            child: const Text(PangoStrings.video),
          ),
          TextButton(
            key: const ValueKey('pango-show-snapshots'),
            onPressed: center == _Center.snapshots ? null : onSnapshots,
            child: const Text(PangoStrings.snapshots),
          ),
          TextButton(
            key: const ValueKey('pango-show-comms'),
            onPressed: center == _Center.comms ? null : onComms,
            child: const Text(PangoStrings.commsDashboard),
          ),
        ],
      ),
    );
  }
}
