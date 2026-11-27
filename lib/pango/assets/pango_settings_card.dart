// Icarus Pango addition — Apache-2.0
//
// Match Review's row in Settings: which model analyses the comms, the weak
// round threshold on the comms dashboard, and the way to the Downloads panel
// with the storage folder, its disk use and the file check. Picking Llama
// shows "Built with Llama" and its licence, as that licence asks.

import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:icarus/const/settings.dart';
import 'package:icarus/pango/assets/assets_controller.dart';
import 'package:icarus/pango/assets/downloads_panel.dart';
import 'package:icarus/pango/match_review/match_review_setup.dart'
    show formatBytes;
import 'package:icarus/pango/pango_strings.dart';
import 'package:shadcn_ui/shadcn_ui.dart';
import 'package:url_launcher/url_launcher.dart';

const weakRoundChoices = [40, 45, 50, 55, 60, 65];

class PangoSettingsSection extends ConsumerWidget {
  const PangoSettingsSection({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(assetsControllerProvider);
    final controller = ref.read(assetsControllerProvider.notifier);
    final settings = state.settings;
    final status = state.status;
    final llamaChosen = settings.llmFamily == 'llama';
    return Column(
      children: [
        _Row(
          icon: LucideIcons.messageSquareText,
          title: PangoStrings.commsModel,
          description: PangoStrings.commsModelHint,
          trailing: ShadSelect<String>(
            key: const ValueKey('pango-llm-family'),
            initialValue: settings.llmFamily,
            minWidth: 140,
            options: const [
              ShadOption(value: 'qwen', child: Text(PangoStrings.qwen)),
              ShadOption(value: 'llama', child: Text(PangoStrings.llama)),
            ],
            selectedOptionBuilder: (context, v) =>
                Text(v == 'llama' ? PangoStrings.llama : PangoStrings.qwen),
            onChanged: (v) {
              if (v != null) unawaited(controller.setLlmFamily(v));
            },
          ),
        ),
        if (llamaChosen)
          Padding(
            padding: const EdgeInsets.only(left: 36, bottom: 8),
            child: Row(
              children: [
                const Text(PangoStrings.builtWithLlama,
                    style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
                const SizedBox(width: 8),
                ShadButton.link(
                  size: ShadButtonSize.sm,
                  padding: EdgeInsets.zero,
                  onPressed: () => unawaited(
                      launchUrl(Uri.parse(PangoStrings.llamaLicenceUrl))),
                  child: const Text(PangoStrings.llamaLicence,
                      style: TextStyle(fontSize: 12)),
                ),
              ],
            ),
          ),
        _Row(
          icon: LucideIcons.gauge,
          title: PangoStrings.weakRound,
          description: PangoStrings.weakRoundHint(settings.weakRoundScore),
          trailing: ShadSelect<int>(
            initialValue: weakRoundChoices.contains(settings.weakRoundScore)
                ? settings.weakRoundScore
                : 50,
            minWidth: 90,
            options: [
              for (final s in weakRoundChoices)
                ShadOption(value: s, child: Text('$s')),
            ],
            selectedOptionBuilder: (context, v) => Text('$v'),
            onChanged: (v) {
              if (v != null) unawaited(controller.setWeakRoundScore(v));
            },
          ),
        ),
        _Row(
          icon: LucideIcons.hardDriveDownload,
          title: PangoStrings.downloads,
          description: status == null
              ? settings.storageRoot()
              : PangoStrings.storageLine(status.storage,
                  formatBytes(status.freeDiskBytes), formatBytes(status.storageBytes)),
          trailing: ShadButton.outline(
            key: const ValueKey('pango-open-downloads'),
            size: ShadButtonSize.sm,
            onPressed: () => showDownloadsPanel(context),
            child: const Text(PangoStrings.openDownloads),
          ),
        ),
      ],
    );
  }
}

class _Row extends StatelessWidget {
  const _Row({
    required this.icon,
    required this.title,
    required this.description,
    required this.trailing,
  });

  final IconData icon;
  final String title;
  final String description;
  final Widget trailing;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 10),
      child: Row(
        children: [
          SizedBox(
            width: 24,
            height: 24,
            child: Icon(icon, size: 20, color: Settings.settingsNeutralAccent),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title),
                const SizedBox(height: 2),
                Text(
                  description,
                  style: ShadTheme.of(context).textTheme.small.copyWith(
                        color: Settings.tacticalVioletTheme.mutedForeground,
                        fontSize: 12,
                        height: 1.35,
                      ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 12),
          trailing,
        ],
      ),
    );
  }
}
