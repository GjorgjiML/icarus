// Icarus Pango addition — Apache-2.0
//
// A row of analyzed videos at the top of the Replays tab. A tap opens Match
// Review on that file, which reads the cache and keeps the video and the
// transcript on the same clock.

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:icarus/const/maps.dart';
import 'package:icarus/const/settings.dart';
import 'package:icarus/pango/match_review/match_review_setup.dart';
import 'package:icarus/pango/model/vod_history.dart';
import 'package:icarus/pango/pango_strings.dart';

class VodHistoryStrip extends ConsumerWidget {
  const VodHistoryStrip({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final history = ref.watch(vodHistoryProvider);
    return history.maybeWhen(
      data: (entries) {
        if (entries.isEmpty) return const SizedBox.shrink();
        const theme = Settings.tacticalVioletTheme;
        return Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                PangoStrings.videos,
                style: TextStyle(
                  fontSize: 13,
                  fontWeight: FontWeight.w600,
                  color: theme.mutedForeground,
                ),
              ),
              const SizedBox(height: 8),
              SizedBox(
                height: 92,
                child: ListView.separated(
                  scrollDirection: Axis.horizontal,
                  itemCount: entries.length,
                  separatorBuilder: (_, __) => const SizedBox(width: 10),
                  itemBuilder: (context, index) =>
                      _VodHistoryCard(entry: entries[index]),
                ),
              ),
            ],
          ),
        );
      },
      orElse: () => const SizedBox.shrink(),
    );
  }
}

class _VodHistoryCard extends ConsumerWidget {
  const _VodHistoryCard({required this.entry});

  final VodHistoryEntry entry;

  Future<void> _open(BuildContext context, WidgetRef ref) async {
    if (!entry.videoExists) {
      Settings.showToast(
        message: PangoStrings.videoMissing,
        backgroundColor: Settings.tacticalVioletTheme.destructive,
      );
      return;
    }
    await Navigator.push(
      context,
      MatchReviewSetup.route(initialPath: entry.videoPath),
    );
    ref.invalidate(vodHistoryProvider);
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    const theme = Settings.tacticalVioletTheme;
    final map = _mapValue(entry.map);
    final detail = [
      if (map != null) Maps.displayName(map),
      formatVodDuration(entry.durationMs),
      PangoStrings.vodRounds(entry.rounds),
      entry.transcribed
          ? PangoStrings.vodLines(entry.lines)
          : PangoStrings.noCommsShort,
    ].join(' · ');
    return Opacity(
      opacity: entry.videoExists ? 1 : 0.5,
      child: Material(
        color: theme.card,
        borderRadius: BorderRadius.circular(12),
        child: InkWell(
          key: ValueKey('pango-vod-${entry.videoPath}'),
          borderRadius: BorderRadius.circular(12),
          onTap: () => _open(context, ref),
          child: Container(
            width: 320,
            padding: const EdgeInsets.all(8),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(12),
              border: Border.all(color: theme.border),
            ),
            child: Row(
              children: [
                _Thumbnail(map: map),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Text(
                        entry.fileName,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 13,
                          fontWeight: FontWeight.w600,
                          color: theme.foreground,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        detail,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 12,
                          color: theme.mutedForeground,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _Thumbnail extends StatelessWidget {
  const _Thumbnail({required this.map});

  final MapValue? map;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    final name = map == null ? null : Maps.mapNames[map];
    return ClipRRect(
      borderRadius: BorderRadius.circular(8),
      child: SizedBox(
        width: 76,
        height: 76,
        child: name == null
            ? ColoredBox(color: theme.secondary)
            : Image.asset(
                'assets/maps/thumbnails/${name}_thumbnail.webp',
                fit: BoxFit.cover,
              ),
      ),
    );
  }
}

MapValue? _mapValue(String name) {
  for (final value in MapValue.values) {
    if (value.name == name) return value;
  }
  return null;
}
