// Icarus Pango addition — Apache-2.0
//
// The counts at the top of the Comms view: how often the team named a
// place, an ability, a plan, and an agent on a place. A tap seeks the line.

import 'package:flutter/material.dart';
import 'package:icarus/const/settings.dart';
import 'package:icarus/pango/comms/comms_focus.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/pango_strings.dart';

class CommsFocusView extends StatefulWidget {
  const CommsFocusView({
    super.key,
    required this.mapName,
    required this.segments,
    required this.rounds,
    required this.rating,
    required this.colorFor,
    this.onSeek,
  });

  final String mapName;
  final List<TranscriptSegment> segments;
  final List<AnalysisRound> rounds;
  final CallRating rating;
  final Color? Function(int score) colorFor;
  final ValueChanged<int>? onSeek;

  @override
  State<CommsFocusView> createState() => _CommsFocusViewState();
}

class _CommsFocusViewState extends State<CommsFocusView> {
  FocusKind? _filter;
  CommsFocus _focus = const CommsFocus([]);
  var _seen = -1;
  var _tail = '';
  var _map = '';

  @override
  void initState() {
    super.initState();
    _ensure();
  }

  /// Rescan only when the transcript or the map changes. Playback rebuilds
  /// the screen often, and the segment list is updated in place.
  void _ensure() {
    final segments = widget.segments;
    final tail = segments.isEmpty ? '' : '${segments.last.id}|${segments.last.text}';
    if (_seen == segments.length && _tail == tail && _map == widget.mapName) return;
    _seen = segments.length;
    _tail = tail;
    _map = widget.mapName;
    _focus = _scan();
  }

  CommsFocus _scan() => CommsFocus(countFocus(
        [for (final segment in widget.segments) FocusLineIn.fromSegment(segment)],
        FocusLexicon.forMap(widget.mapName),
      ));

  int _roundCount(int index, FocusKind kind) => _focus.hits
      .where((hit) => hit.round == index && hit.kind == kind)
      .length;

  @override
  Widget build(BuildContext context) {
    _ensure();
    const theme = Settings.tacticalVioletTheme;
    final muted = TextStyle(fontSize: 12, color: theme.mutedForeground);
    final lines = [
      for (final line in _focus.lines())
        if (_filter == null || line.any((hit) => hit.kind == _filter)) line,
    ];
    return Column(
      key: const ValueKey('pango-comms-focus'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(PangoStrings.whatWeSaid,
            style: TextStyle(
                fontSize: 16, fontWeight: FontWeight.w600, color: theme.foreground)),
        const SizedBox(height: 4),
        Text(PangoStrings.focusNote, style: muted.copyWith(fontSize: 13)),
        if (widget.rating.averageRound != null) ...[
          const SizedBox(height: 10),
          Text(
            '${widget.rating.averageRound}',
            key: const ValueKey('pango-call-score'),
            style: TextStyle(
              fontSize: 28,
              fontWeight: FontWeight.w600,
              color: widget.colorFor(widget.rating.averageRound!) ?? theme.foreground,
            ),
          ),
          const SizedBox(height: 4),
          Text(PangoStrings.callScoreNote, style: muted.copyWith(fontSize: 13)),
        ],
        const SizedBox(height: 12),
        _Cards(focus: _focus),
        if (_focus.hits.isEmpty) ...[
          const SizedBox(height: 8),
          Text(PangoStrings.focusEmpty, style: muted.copyWith(fontSize: 13)),
        ] else ...[
          const SizedBox(height: 14),
          _Chart(
            rounds: widget.rounds,
            count: _roundCount,
            onSeek: widget.onSeek,
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 4,
            children: [
              _Filter(
                label: PangoStrings.allCalls,
                selected: _filter == null,
                onTap: () => setState(() => _filter = null),
              ),
              for (final kind in FocusKind.values)
                _Filter(
                  label: _kindLabel(kind),
                  selected: _filter == kind,
                  color: _kindColor(kind),
                  onTap: () => setState(() => _filter = kind),
                ),
            ],
          ),
          const SizedBox(height: 8),
          if (lines.isEmpty)
            Text(PangoStrings.focusFilterEmpty, style: muted.copyWith(fontSize: 13))
          else
            for (var i = 0; i < lines.length; i++)
              _CallLine(
                hits: lines[i],
                rounds: widget.rounds,
                rating: widget.rating,
                colorFor: widget.colorFor,
                showRound: i == 0 || lines[i].first.round != lines[i - 1].first.round,
                onSeek: widget.onSeek,
              ),
        ],
      ],
    );
  }
}

class _Cards extends StatelessWidget {
  const _Cards({required this.focus});

  final CommsFocus focus;

  @override
  Widget build(BuildContext context) {
    Widget card(FocusKind kind) => _CountCard(
          label: _kindLabel(kind),
          value: '${focus.count(kind)}',
          detail: focus.top(kind),
          color: _kindColor(kind),
          valueKey: ValueKey('pango-focus-${kind.name}'),
        );
    return Column(
      children: [
        Row(
          children: [
            Expanded(child: card(FocusKind.position)),
            const SizedBox(width: 8),
            Expanded(child: card(FocusKind.ability)),
          ],
        ),
        const SizedBox(height: 8),
        Row(
          children: [
            Expanded(child: card(FocusKind.play)),
            const SizedBox(width: 8),
            Expanded(child: card(FocusKind.agent)),
          ],
        ),
      ],
    );
  }
}

class _CountCard extends StatelessWidget {
  const _CountCard({
    required this.label,
    required this.value,
    required this.detail,
    required this.color,
    required this.valueKey,
  });

  final String label;
  final String value;
  final String detail;
  final Color color;
  final Key valueKey;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: theme.secondary.withValues(alpha: 0.35),
        borderRadius: BorderRadius.circular(8),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(label, style: TextStyle(fontSize: 12, color: theme.mutedForeground)),
            Text(value,
                key: valueKey,
                style: TextStyle(fontSize: 22, fontWeight: FontWeight.w600, color: color)),
            if (detail.isNotEmpty) ...[
              const SizedBox(height: 2),
              Text(detail,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(fontSize: 11, color: theme.mutedForeground)),
            ],
          ],
        ),
      ),
    );
  }
}

class _Chart extends StatelessWidget {
  const _Chart({required this.rounds, required this.count, required this.onSeek});

  final List<AnalysisRound> rounds;
  final int Function(int index, FocusKind kind) count;
  final ValueChanged<int>? onSeek;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    var max = 1;
    for (final round in rounds) {
      final total = count(round.index, FocusKind.position) +
          count(round.index, FocusKind.ability) +
          count(round.index, FocusKind.play);
      if (total > max) max = total;
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          height: 88,
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              for (final round in rounds)
                Expanded(
                  child: _RoundStack(
                    round: round,
                    count: count,
                    max: max,
                    onSeek: onSeek,
                  ),
                ),
            ],
          ),
        ),
        const SizedBox(height: 6),
        Wrap(
          spacing: 12,
          children: [
            for (final kind in [FocusKind.position, FocusKind.ability, FocusKind.play])
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Container(
                    width: 8,
                    height: 8,
                    decoration: BoxDecoration(
                      color: _kindColor(kind),
                      borderRadius: BorderRadius.circular(2),
                    ),
                  ),
                  const SizedBox(width: 4),
                  Text(_kindLabel(kind),
                      style: TextStyle(fontSize: 11, color: theme.mutedForeground)),
                ],
              ),
          ],
        ),
      ],
    );
  }
}

class _RoundStack extends StatelessWidget {
  const _RoundStack({
    required this.round,
    required this.count,
    required this.max,
    required this.onSeek,
  });

  final AnalysisRound round;
  final int Function(int index, FocusKind kind) count;
  final int max;
  final ValueChanged<int>? onSeek;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    final parts = [
      for (final kind in [FocusKind.position, FocusKind.ability, FocusKind.play])
        if (count(round.index, kind) > 0) (kind, count(round.index, kind)),
    ];
    final total = parts.fold<int>(0, (sum, part) => sum + part.$2);
    final bar = total == 0 ? 0.0 : 8.0 + total / max * 64;
    final agents = count(round.index, FocusKind.agent);
    final tip = StringBuffer(PangoStrings.round(round.number))
      ..write(': ')
      ..write(parts.isEmpty
          ? '0'
          : parts.map((p) => '${p.$2} ${_kindLabel(p.$1).toLowerCase()}').join(', '));
    if (agents > 0) tip.write(', $agents ${PangoStrings.agentAndPlace.toLowerCase()}');
    return Tooltip(
      message: tip.toString(),
      child: GestureDetector(
        onTap: onSeek == null ? null : () => onSeek!(round.vodStartMs),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 1),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.end,
            children: [
              if (parts.isEmpty)
                Container(
                  height: 2,
                  decoration: BoxDecoration(
                    color: theme.mutedForeground.withValues(alpha: 0.35),
                    borderRadius: BorderRadius.circular(2),
                  ),
                )
              else
                for (final part in parts.reversed)
                  Container(
                    height: bar * part.$2 / total,
                    decoration: BoxDecoration(
                      color: _kindColor(part.$1).withValues(alpha: 0.9),
                      borderRadius: BorderRadius.circular(2),
                    ),
                  ),
            ],
          ),
        ),
      ),
    );
  }
}

class _Filter extends StatelessWidget {
  const _Filter({
    required this.label,
    required this.selected,
    required this.onTap,
    this.color,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    final ink = selected ? (color ?? theme.foreground) : theme.mutedForeground;
    return TextButton(
      onPressed: onTap,
      style: TextButton.styleFrom(
        foregroundColor: ink,
        backgroundColor: selected ? ink.withValues(alpha: 0.14) : null,
        visualDensity: VisualDensity.compact,
      ),
      child: Text(label, style: const TextStyle(fontSize: 13)),
    );
  }
}

class _CallLine extends StatelessWidget {
  const _CallLine({
    required this.hits,
    required this.rounds,
    required this.rating,
    required this.colorFor,
    required this.showRound,
    required this.onSeek,
  });

  final List<FocusHit> hits;
  final List<AnalysisRound> rounds;
  final CallRating rating;
  final Color? Function(int score) colorFor;
  final bool showRound;
  final ValueChanged<int>? onSeek;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    final hit = hits.first;
    final number = _number(rounds, hit.round);
    final rated = hit.round == null ? null : rating.byRound[hit.round];
    final who = hit.speaker == null || hit.speaker!.isEmpty ? '' : '${hit.speaker} · ';
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (showRound) ...[
            Text(
              number == null ? PangoStrings.betweenRounds : PangoStrings.round(number),
              style: TextStyle(
                  fontSize: 13, fontWeight: FontWeight.w600, color: theme.foreground),
            ),
            if (rated != null) ...[
              const SizedBox(height: 2),
              Text(
                '${rated.score} · ${rated.parts}',
                style: TextStyle(
                  fontSize: 12,
                  color: colorFor(rated.score) ?? theme.mutedForeground,
                ),
              ),
            ],
            const SizedBox(height: 4),
          ],
          Material(
            color: Colors.transparent,
            child: InkWell(
              onTap: onSeek == null ? null : () => onSeek!(hit.vodStartMs),
              borderRadius: BorderRadius.circular(6),
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 4, horizontal: 2),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('$who${_clock(hit.vodStartMs)}',
                        style: TextStyle(fontSize: 11, color: theme.mutedForeground)),
                    const SizedBox(height: 2),
                    Text(hit.quote,
                        style: TextStyle(fontSize: 14, color: theme.foreground)),
                    const SizedBox(height: 4),
                    Wrap(
                      spacing: 4,
                      runSpacing: 4,
                      children: [
                        for (final item in hits)
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                            decoration: BoxDecoration(
                              color: _kindColor(item.kind).withValues(alpha: 0.16),
                              borderRadius: BorderRadius.circular(4),
                            ),
                            child: Text(item.label,
                                style: TextStyle(
                                    fontSize: 11,
                                    color: _kindColor(item.kind),
                                    fontWeight: FontWeight.w600)),
                          ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

int? _number(List<AnalysisRound> rounds, int? index) {
  if (index == null) return null;
  for (final round in rounds) {
    if (round.index == index) return round.number;
  }
  return index + 1;
}

String _clock(int ms) {
  final total = ms ~/ 1000;
  final minutes = total ~/ 60;
  final seconds = total % 60;
  return '$minutes:${seconds.toString().padLeft(2, '0')}';
}

String _kindLabel(FocusKind kind) => switch (kind) {
      FocusKind.position => PangoStrings.positions,
      FocusKind.ability => PangoStrings.abilities,
      FocusKind.play => PangoStrings.whereToPlay,
      FocusKind.agent => PangoStrings.agentAndPlace,
    };

Color _kindColor(FocusKind kind) {
  const theme = Settings.tacticalVioletTheme;
  return switch (kind) {
    FocusKind.position => Settings.allyInk,
    FocusKind.ability => const Color(0xFFFFB020),
    FocusKind.play => theme.primary,
    FocusKind.agent => theme.foreground,
  };
}
