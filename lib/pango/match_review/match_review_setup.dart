// Icarus Pango addition — Apache-2.0
//
// The way into Match Review: pick or drop a VOD. One analysed before opens
// straight from its cache. A new one asks for the map (and, optionally, the
// comms track and the side the team started on), then runs the sidecar with
// its progress in view. As soon as the rounds are known the review opens and
// the comms keep arriving there.

import 'dart:async';
import 'dart:io';

import 'package:desktop_drop/desktop_drop.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:icarus/const/maps.dart';
import 'package:icarus/const/settings.dart';
import 'package:icarus/pango/assets/downloads_pill.dart';
import 'package:icarus/pango/match_review/match_review_screen.dart';
import 'package:icarus/pango/match_review/match_review_session.dart';
import 'package:icarus/pango/match_review/vod_player.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/model/vod_id.dart';
import 'package:icarus/pango/pango_strings.dart';
import 'package:icarus/pango/sidecar/sidecar_client.dart';
import 'package:icarus/pango/sidecar/sidecar_provider.dart';
import 'package:icarus/pango/timeline/transcript_sync.dart';
import 'package:icarus/widgets/eased_route_transition.dart';
import 'package:icarus/widgets/loading_spinner.dart';
import 'package:icarus/widgets/window_chrome.dart';
import 'package:path/path.dart' as p;
import 'package:shadcn_ui/shadcn_ui.dart';

/// Files dropped or picked go to ffprobe, which decides from the content
/// whether they hold video; the extension is never checked. Folders are
/// skipped.
bool isProbeCandidate(String path) =>
    FileSystemEntity.typeSync(path) == FileSystemEntityType.file;

/// The resolutions round detection was tuned and tested on.
const testedVodHeights = {720, 1080};

/// The map named in [path]'s file name, if one is.
MapValue? guessMap(String path) {
  final name = p.basenameWithoutExtension(path).toLowerCase();
  return MapValue.values.where((m) => name.contains(m.name)).firstOrNull;
}

String formatBytes(int bytes) => bytes >= 1e9
    ? '${(bytes / 1e9).toStringAsFixed(1)} GB'
    : '${(bytes / 1e6).round()} MB';

class MatchReviewSetup extends ConsumerStatefulWidget {
  const MatchReviewSetup({super.key, this.initialPath, this.playerFactory});

  final String? initialPath;
  final VodPlayerFactory? playerFactory;

  static Route<void> route({String? initialPath}) => PageRouteBuilder<void>(
        pageBuilder: (_, __, ___) => MatchReviewSetup(initialPath: initialPath),
        transitionDuration: const Duration(milliseconds: 200),
        reverseTransitionDuration: const Duration(milliseconds: 150),
        transitionsBuilder: (_, animation, __, child) =>
            EasedRouteTransition(animation: animation, child: child),
      );

  @override
  ConsumerState<MatchReviewSetup> createState() => _MatchReviewSetupState();
}

class _MatchReviewSetupState extends ConsumerState<MatchReviewSetup> {
  String? _path;
  bool _checking = false;
  String? _error;
  Map<String, dynamic>? _probe;
  Map<String, dynamic>? _model;
  MapValue? _map;
  int? _track;
  RoundSide? _side;
  String _preset = 'accurate';
  bool _dragging = false;
  MatchReviewSession? _session;

  @override
  void initState() {
    super.initState();
    final initial = widget.initialPath;
    if (initial != null) unawaited(_load(initial));
  }

  @override
  void dispose() {
    // Handed to the review screen once it opened; still ours if it didn't.
    _session?.dispose();
    super.dispose();
  }

  SidecarClient get _client => ref.read(sidecarClientProvider);

  Future<void> _choose() async {
    final result = await FilePicker.platform.pickFiles(type: FileType.any);
    final path = result?.files.single.path;
    if (path != null && mounted) await _load(path);
  }

  Future<void> _load(String path) async {
    setState(() {
      _path = path;
      _checking = true;
      _error = null;
      _probe = null;
      _model = null;
    });
    try {
      try {
        final cached = await loadCachedAnalysis(path);
        if (cached != null && mounted) {
          _open(MatchReviewSession.fromAnalysis(path, cached));
          return;
        }
      } on UnsupportedAnalysisVersion catch (e) {
        _error = e.userMessage;
      }
      final probe = await _client.call('probe_vod', {'path': path});
      final model = await _client.call('model_status', {'preset': _preset});
      if (!mounted) return;
      setState(() {
        _probe = probe;
        _model = model;
        _map = guessMap(path);
        final tracks = (probe['audioTracks'] as List?) ?? const [];
        _track = tracks.length == 1 ? 0 : null;
      });
    } on SidecarFailure catch (e) {
      if (mounted) setState(() => _error = e.userMessage);
    } finally {
      if (mounted) setState(() => _checking = false);
    }
  }

  Future<void> _setPreset(String preset) async {
    setState(() => _preset = preset);
    try {
      final model = await _client.call('model_status', {'preset': preset});
      if (mounted && _preset == preset) setState(() => _model = model);
    } on SidecarFailure catch (e) {
      if (mounted) setState(() => _error = e.userMessage);
    }
  }

  Future<void> _analyze() async {
    final path = _path;
    final map = _map;
    if (path == null || map == null) return;
    final session = MatchReviewSession.pending(
      AnalyzeRequest(
        vodPath: path,
        map: map.name,
        audioTrack: _track,
        startingSide: _side,
        asrPreset: _preset,
        allowDownload: true,
      ),
      durationMs: (_probe?['durationMs'] as num?)?.toInt() ?? 0,
      playbackCopyReason: _probe?['proxyReason'] as String?,
    );
    setState(() => _session = session);
    session.addListener(_onSession);
    await session.run(_client);
  }

  void _onSession() {
    final session = _session;
    if (session == null || !mounted) return;
    if (session.hasRounds || session.finished) {
      session.removeListener(_onSession);
      _open(session);
    } else {
      setState(() {});
    }
  }

  void _open(MatchReviewSession session) {
    _session = null;
    Navigator.pushReplacement(
      context,
      MatchReviewScreen.route(session, playerFactory: widget.playerFactory),
    );
  }

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    return Scaffold(
      body: Column(
        children: [
          const _SetupStrip(),
          Expanded(
            child: DropTarget(
              onDragEntered: (_) => setState(() => _dragging = true),
              onDragExited: (_) => setState(() => _dragging = false),
              onDragDone: (details) {
                setState(() => _dragging = false);
                final path = details.files
                    .map((f) => f.path)
                    .where(isProbeCandidate)
                    .firstOrNull;
                if (path != null && _session == null) unawaited(_load(path));
              },
              child: Center(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.all(24),
                  child: AnimatedContainer(
                    duration: const Duration(milliseconds: 150),
                    curve: Settings.easeOut,
                    width: 520,
                    padding: const EdgeInsets.all(24),
                    decoration: BoxDecoration(
                      color: theme.card,
                      borderRadius: BorderRadius.circular(16),
                      border: Border.all(
                        color: _dragging ? Settings.accentInk : theme.border,
                      ),
                    ),
                    child: _body(),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _body() {
    final session = _session;
    if (session != null) return _RunProgress(session: session);
    if (_checking) {
      return const _Busy(PangoStrings.checking);
    }
    if (_probe == null) {
      return _DropPrompt(onChoose: _choose, error: _error);
    }
    return _form();
  }

  Widget _form() {
    const theme = Settings.tacticalVioletTheme;
    final probe = _probe!;
    final tracks = [
      for (final t in (probe['audioTracks'] as List? ?? const []))
        AudioTrack.fromJson((t as Map).cast<String, dynamic>())
    ];
    final height = (probe['height'] as num?)?.toInt();
    final width = (probe['width'] as num?)?.toInt();
    final duration = (probe['durationMs'] as num?)?.toInt() ?? 0;
    final copyReason = probe['proxyReason'] as String?;
    final model = _model;
    final modelPresent = model?['present'] == true;
    final cuda = model?['cuda'] != false;
    final muted = TextStyle(fontSize: 12, color: theme.mutedForeground);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          p.basename(_path!),
          style: TextStyle(
              fontSize: 16, fontWeight: FontWeight.w600, color: theme.foreground),
          overflow: TextOverflow.ellipsis,
        ),
        const SizedBox(height: 4),
        Text(
          [
            if (width != null && height != null) '$width×$height',
            clockLabel(duration),
            '${tracks.length} audio ${tracks.length == 1 ? 'track' : 'tracks'}',
          ].join(' · '),
          style: muted,
        ),
        if (height != null && !testedVodHeights.contains(height)) ...[
          const SizedBox(height: 12),
          _Note(PangoStrings.untestedResolution(height)),
        ],
        if (copyReason != null) ...[
          const SizedBox(height: 12),
          _Note(PangoStrings.playbackCopy(copyReason)),
        ],
        if (_error != null) ...[
          const SizedBox(height: 12),
          _Note(_error!, error: true),
        ],
        const SizedBox(height: 24),
        const _Label(PangoStrings.map),
        ShadSelect<MapValue>(
          key: const ValueKey('pango-map'),
          placeholder: const Text(PangoStrings.pickMap),
          initialValue: _map,
          minWidth: 472,
          options: [
            for (final m in [...Maps.availableMaps, ...Maps.outofplayMaps])
              ShadOption(value: m, child: Text(Maps.displayName(m))),
          ],
          selectedOptionBuilder: (context, m) => Text(Maps.displayName(m)),
          onChanged: (m) => setState(() => _map = m),
        ),
        if (tracks.length > 1) ...[
          const SizedBox(height: 16),
          const _Label(PangoStrings.audioTrack),
          ShadSelect<int>(
            initialValue: _track ?? -1,
            minWidth: 472,
            options: [
              const ShadOption(value: -1, child: Text(PangoStrings.audioAuto)),
              for (final t in tracks)
                ShadOption(value: t.index, child: Text(_trackLabel(t))),
            ],
            selectedOptionBuilder: (context, v) => Text(v < 0
                ? PangoStrings.audioAuto
                : _trackLabel(tracks.firstWhere((t) => t.index == v))),
            onChanged: (v) => setState(() => _track = v == null || v < 0 ? null : v),
          ),
        ],
        const SizedBox(height: 16),
        const _Label(PangoStrings.startingSide),
        _Choice<RoundSide?>(
          value: _side,
          options: const {
            null: PangoStrings.notSure,
            RoundSide.attack: PangoStrings.attack,
            RoundSide.defense: PangoStrings.defense,
          },
          onChanged: (v) => setState(() => _side = v),
        ),
        const SizedBox(height: 6),
        Text(PangoStrings.startingSideHint, style: muted),
        if (cuda) ...[
          const SizedBox(height: 16),
          const _Label(PangoStrings.transcription),
          _Choice<String>(
            value: _preset,
            options: const {
              'accurate': PangoStrings.accurate,
              'fast': PangoStrings.fast,
            },
            onChanged: (v) => unawaited(_setPreset(v)),
          ),
        ] else ...[
          const SizedBox(height: 16),
          const _Note(PangoStrings.noGpu),
        ],
        if (model != null && !modelPresent) ...[
          const SizedBox(height: 12),
          _Note(PangoStrings.modelDownload(
              formatBytes((model['bytes'] as num?)?.toInt() ?? 0))),
        ],
        const SizedBox(height: 24),
        Row(
          children: [
            ShadButton.ghost(
              onPressed: _choose,
              child: const Text(PangoStrings.chooseOther),
            ),
            const Spacer(),
            ShadButton(
              key: const ValueKey('pango-analyze'),
              enabled: _map != null,
              onPressed: _analyze,
              child: Text(model != null && !modelPresent
                  ? PangoStrings.downloadAndAnalyze
                  : PangoStrings.analyze),
            ),
          ],
        ),
      ],
    );
  }

  String _trackLabel(AudioTrack t) => [
        'Track ${t.index + 1}',
        if (t.label != null && t.label!.isNotEmpty) t.label!,
        if (t.channels != null) '${t.channels} ch',
      ].join(' · ');
}

class _SetupStrip extends StatelessWidget {
  const _SetupStrip();

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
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
              const DownloadsPill(),
              const SizedBox(width: 8),
            ],
          ),
          Center(
            child: IgnorePointer(
              child: Text(
                PangoStrings.title,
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

class _DropPrompt extends StatelessWidget {
  const _DropPrompt({required this.onChoose, this.error});

  final VoidCallback onChoose;
  final String? error;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(LucideIcons.film, size: 22, color: theme.mutedForeground),
        const SizedBox(height: 12),
        Text(
          PangoStrings.dropTitle,
          style: TextStyle(
              fontSize: 16, fontWeight: FontWeight.w600, color: theme.foreground),
        ),
        const SizedBox(height: 8),
        Text(
          PangoStrings.dropHint,
          textAlign: TextAlign.center,
          style: TextStyle(fontSize: 14, color: theme.mutedForeground),
        ),
        if (error != null) ...[
          const SizedBox(height: 16),
          _Note(error!, error: true),
        ],
        const SizedBox(height: 24),
        ShadButton(
          key: const ValueKey('pango-choose-video'),
          onPressed: onChoose,
          child: const Text(PangoStrings.chooseVideo),
        ),
      ],
    );
  }
}

class _Busy extends StatelessWidget {
  const _Busy(this.message);

  final String message;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      mainAxisAlignment: MainAxisAlignment.center,
      children: [
        const SizedBox.square(
            dimension: 16, child: LoadingSpinner(strokeWidth: 2)),
        const SizedBox(width: 12),
        Text(message,
            style: TextStyle(
                fontSize: 14,
                color: Settings.tacticalVioletTheme.mutedForeground)),
      ],
    );
  }
}

/// The run before the rounds are known: each stage ticked off in turn, the
/// current one with its own progress, and a way out.
class _RunProgress extends StatefulWidget {
  const _RunProgress({required this.session});

  final MatchReviewSession session;

  @override
  State<_RunProgress> createState() => _RunProgressState();
}

class _RunProgressState extends State<_RunProgress> {
  bool _details = false;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    final session = widget.session;
    final progress = session.progress;
    final failure = session.failure;
    final current =
        progress == null ? 0 : analysisStages.indexOf(progress.stage);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          p.basename(session.vodPath),
          style: TextStyle(
              fontSize: 16, fontWeight: FontWeight.w600, color: theme.foreground),
          overflow: TextOverflow.ellipsis,
        ),
        const SizedBox(height: 16),
        for (var i = 0; i < analysisStages.length; i++)
          _StageRow(
            label: stageLabel(analysisStages[i]),
            state: failure != null && i == current
                ? _StageState.failed
                : i < current || (i == current && (progress?.pct ?? 0) >= 1)
                    ? _StageState.done
                    : i == current && session.running
                        ? _StageState.active
                        : _StageState.pending,
            pct: i == current ? progress?.pct : null,
            message: i == current ? progress?.message : null,
          ),
        if (failure != null) ...[
          const SizedBox(height: 12),
          _Note(failure.userMessage, error: true),
          if (_details) ...[
            const SizedBox(height: 8),
            Container(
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
        ],
        const SizedBox(height: 24),
        Row(
          children: [
            if (failure != null)
              ShadButton.ghost(
                onPressed: () => setState(() => _details = !_details),
                child: Text(_details
                    ? PangoStrings.hideDetails
                    : PangoStrings.showDetails),
              ),
            const Spacer(),
            if (session.running)
              ShadButton.outline(
                onPressed: session.cancel,
                child: const Text(PangoStrings.cancel),
              )
            else if (failure != null) ...[
              ShadButton.ghost(
                onPressed: () => Navigator.pop(context),
                child: const Text(PangoStrings.cancel),
              ),
              const SizedBox(width: 8),
              if (!failure.cancelled)
                ShadButton(
                  onPressed: session.retry,
                  child: const Text(PangoStrings.retry),
                ),
            ],
          ],
        ),
      ],
    );
  }
}

enum _StageState { pending, active, done, failed }

class _StageRow extends StatelessWidget {
  const _StageRow(
      {required this.label, required this.state, this.pct, this.message});

  final String label;
  final _StageState state;
  final double? pct;
  final String? message;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    final icon = switch (state) {
      _StageState.done =>
        Icon(LucideIcons.check, size: 16, color: theme.mutedForeground),
      _StageState.failed =>
        Icon(LucideIcons.circleAlert, size: 16, color: theme.destructive),
      _StageState.active => const SizedBox.square(
          dimension: 14, child: LoadingSpinner(strokeWidth: 2)),
      _StageState.pending =>
        Icon(LucideIcons.circle, size: 16, color: theme.border),
    };
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              SizedBox(width: 24, child: Center(child: icon)),
              const SizedBox(width: 8),
              Text(
                label,
                style: TextStyle(
                  fontSize: 14,
                  color: state == _StageState.pending
                      ? theme.mutedForeground
                      : theme.foreground,
                ),
              ),
              if (state == _StageState.active &&
                  message != null &&
                  message!.isNotEmpty) ...[
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    message!,
                    overflow: TextOverflow.ellipsis,
                    style:
                        TextStyle(fontSize: 12, color: theme.mutedForeground),
                  ),
                ),
              ],
            ],
          ),
          if (state == _StageState.active && pct != null && pct! > 0) ...[
            const SizedBox(height: 6),
            Padding(
              padding: const EdgeInsets.only(left: 32),
              child: ShadProgress(value: pct, minHeight: 4),
            ),
          ],
        ],
      ),
    );
  }
}

class _Label extends StatelessWidget {
  const _Label(this.text);

  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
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

class _Note extends StatelessWidget {
  const _Note(this.text, {this.error = false});

  final String text;
  final bool error;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(top: 2),
          child: Icon(error ? LucideIcons.circleAlert : LucideIcons.info,
              size: 14,
              color: error ? theme.destructive : theme.mutedForeground),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: Text(text,
              style: TextStyle(
                  fontSize: 12,
                  color: error ? theme.foreground : theme.mutedForeground)),
        ),
      ],
    );
  }
}

/// A short row of mutually exclusive choices; the chosen one is raised.
class _Choice<T> extends StatelessWidget {
  const _Choice(
      {required this.value, required this.options, required this.onChanged});

  final T value;
  final Map<T, String> options;
  final ValueChanged<T> onChanged;

  @override
  Widget build(BuildContext context) {
    const theme = Settings.tacticalVioletTheme;
    return Container(
      padding: const EdgeInsets.all(3),
      decoration: BoxDecoration(
        color: theme.background,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: theme.border),
      ),
      child: Row(
        children: [
          for (final entry in options.entries)
            Expanded(
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: () => onChanged(entry.key),
                child: MouseRegion(
                  cursor: SystemMouseCursors.click,
                  child: AnimatedContainer(
                    duration: const Duration(milliseconds: 150),
                    curve: Settings.easeOut,
                    height: 28,
                    alignment: Alignment.center,
                    decoration: entry.key == value
                        ? Settings.raisedSurface(6)
                        : const BoxDecoration(),
                    child: Text(
                      entry.value,
                      style: TextStyle(
                        fontSize: 14,
                        color: entry.key == value
                            ? theme.foreground
                            : theme.mutedForeground,
                      ),
                    ),
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}
