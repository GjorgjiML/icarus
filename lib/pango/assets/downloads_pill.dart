// Icarus Pango addition — Apache-2.0
//
// A small pill in the window strip: what is downloading and how far along,
// or an offer to download when something recommended is missing. Hidden
// once everything recommended is installed. A click opens the Downloads
// panel; a finished download gets a toast.

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:icarus/const/settings.dart';
import 'package:icarus/pango/assets/assets_controller.dart';
import 'package:icarus/pango/assets/downloads_panel.dart';
import 'package:icarus/pango/pango_strings.dart';
import 'package:icarus/widgets/loading_spinner.dart';
import 'package:shadcn_ui/shadcn_ui.dart';

class DownloadsPill extends ConsumerWidget {
  const DownloadsPill({super.key, this.height = 28});

  final double height;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.listen(assetsControllerProvider.select((s) => s.justReady),
        (_, ready) {
      for (final title in ready) {
        Settings.showToast(
          message: PangoStrings.readyToast(title),
          backgroundColor: Settings.tacticalVioletTheme.primary,
        );
      }
    });
    final state = ref.watch(assetsControllerProvider);
    const theme = Settings.tacticalVioletTheme;
    final (Widget icon, String label)? look = switch (state) {
      _ when state.settingUp => (
          _ring(state.setupProgress),
          PangoStrings.pillSettingUp(state.setupMessage ?? PangoStrings.pillSetUp)
        ),
      _ when state.needsAttention => (
          Icon(LucideIcons.circleAlert, size: 14, color: theme.destructive),
          PangoStrings.pillAttention
        ),
      _ when state.downloading => (
          _ring(state.status!.progress),
          PangoStrings.pillProgress((state.status!.progress * 100).floor())
        ),
      _ when state.phase == AssetsPhase.needsSetup => (
          const Icon(LucideIcons.download, size: 14),
          PangoStrings.pillSetUp
        ),
      _ when state.somethingMissing => (
          const Icon(LucideIcons.download, size: 14),
          PangoStrings.pillDownload
        ),
      _ => null,
    };
    if (look == null) return const SizedBox.shrink();
    return ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 260),
      child: ShadButton.outline(
        key: const ValueKey('pango-downloads-pill'),
        height: height,
        padding: const EdgeInsets.only(left: 8, right: 10),
        leading: look.$1,
        onPressed: () => showDownloadsPanel(context),
        child: Flexible(
          child: Text(look.$2,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 12)),
        ),
      ),
    );
  }

  Widget _ring(double? pct) => SizedBox.square(
        dimension: 14,
        child: pct == null || pct <= 0
            ? const LoadingSpinner(strokeWidth: 2)
            : CircularProgressIndicator(
                value: pct,
                strokeWidth: 2,
                color: Settings.tacticalVioletTheme.primary,
                backgroundColor: Settings.tacticalVioletTheme.border,
              ),
      );
}
