// Icarus Pango addition — Apache-2.0

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:icarus/pango/match_review/match_review_setup.dart';
import 'package:icarus/pango/model/vod_history.dart';
import 'package:icarus/pango/pango_strings.dart';
import 'package:shadcn_ui/shadcn_ui.dart';

/// Opens Match Review from the Replays tab, beside Add replay: a match
/// video is the other way to look back at a game.
class ReviewMatchButton extends ConsumerWidget {
  const ReviewMatchButton({super.key, required this.height});

  final double height;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return ShadTooltip(
      builder: (context) => const Text(PangoStrings.reviewMatchTooltip),
      child: ShadButton.outline(
        key: const ValueKey('pango-review-match'),
        height: height,
        padding: const EdgeInsets.only(left: 8, right: 10),
        leading: const Icon(LucideIcons.clapperboard, size: 16),
        onPressed: () async {
          await Navigator.push(context, MatchReviewSetup.route());
          ref.invalidate(vodHistoryProvider);
        },
        child: const Text(PangoStrings.reviewMatch),
      ),
    );
  }
}
