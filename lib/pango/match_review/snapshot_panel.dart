// Icarus Pango addition — Apache-2.0
//
// The round on the Icarus map. Steps are 2.5 s apart from the barrier drop.
// A low-confidence icon, or one held from an older sample, is drawn faint.

import 'dart:async';
import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:icarus/const/maps.dart';
import 'package:icarus/pango/export/export_round.dart';
import 'package:icarus/pango/export/round_strategy_builder.dart';
import 'package:icarus/pango/match_review/match_review_session.dart';
import 'package:icarus/pango/match_review/vod_player.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/model/vod_id.dart';
import 'package:icarus/pango/pango_strings.dart';
import 'package:icarus/pango/timeline/cv_frames.dart';
import 'package:icarus/pango/timeline/round_snapshots.dart';
import 'package:icarus/providers/map_provider.dart';
import 'package:icarus/providers/strategy_page.dart';
import 'package:icarus/providers/strategy_provider.dart';
import 'package:icarus/providers/strategy_settings_provider.dart';
import 'package:icarus/replay/replay_document.dart';
import 'package:icarus/replay/replay_drawing.dart';
import 'package:icarus/replay/replay_map_projection.dart';
import 'package:icarus/replay/replay_playback.dart';
import 'package:icarus/strategy/open_seen.dart';
import 'package:icarus/strategy/strategy_import_export.dart';
import 'package:icarus/strategy/strategy_page_models.dart';
import 'package:icarus/strategy_view.dart';
import 'package:icarus/widgets/replay/replay_canvas.dart';
import 'package:path/path.dart' as p;

const _dimOpacity = 0.4;
const _lowConfidence = 0.5;
const _heldSampleMs = 200;

class SnapshotPanel extends ConsumerStatefulWidget {
  const SnapshotPanel({
    super.key,
    required this.session,
    required this.player,
    required this.round,
  });

  final MatchReviewSession session;
  final VodPlayer player;
  final AnalysisRound round;

  @override
  ConsumerState<SnapshotPanel> createState() => _SnapshotPanelState();
}

class _SnapshotPanelState extends ConsumerState<SnapshotPanel> {
  ReplayDocument? _document;
  ReplayPlayback? _playback;
  ReplayDrawing? _drawing;
  SnapshotClock? _clock;
  String? _error;
  var _loading = true;
  ProviderContainer? _container;
  MapState? _savedMap;
  StrategySettings? _savedSettings;
  var _claimed = false;
  var _busy = false;

  @override
  void initState() {
    super.initState();
    widget.player.positionMs.addListener(_onVideo);
    unawaited(_load());
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _container ??= ProviderScope.containerOf(context);
  }

  @override
  void didUpdateWidget(SnapshotPanel old) {
    super.didUpdateWidget(old);
    if (old.round.index != widget.round.index) _bindRound();
  }

  @override
  void dispose() {
    widget.player.positionMs.removeListener(_onVideo);
    _clock?.removeListener(_onClock);
    _clock?.dispose();
    _playback?.removeListener(_syncSide);
    _drawing?.dispose();
    _playback?.dispose();
    final container = _container;
    final map = _savedMap;
    final settings = _savedSettings;
    // Riverpod refuses provider writes while the tree is building, and
    // dispose runs inside that build.
    scheduleMicrotask(() {
      if (container != null && map != null) {
        container
            .read(mapProvider.notifier)
            .fromHive(map.currentMap, map.isAttack);
      }
      if (container != null && settings != null) {
        container.read(strategySettingsProvider.notifier).fromHive(settings);
      }
    });
    super.dispose();
  }

  Future<void> _load() async {
    final vodId = widget.session.vodId;
    final positions = widget.session.positions;
    if (vodId == null || positions == null) {
      setState(() {
        _loading = false;
        _error = PangoStrings.noPositions;
      });
      return;
    }
    final file = File(p.join(analysisDirFor(vodId), positions.file));
    if (!await file.exists()) {
      if (mounted) {
        setState(() {
          _loading = false;
          _error = PangoStrings.noPositions;
        });
      }
      return;
    }
    try {
      final document = ReplayDocument.fromBytes(await file.readAsBytes());
      final projection = ReplayMapProjection.forMapPath(document.match.mapPath);
      if (projection == null) {
        if (mounted) {
          setState(() {
            _loading = false;
            _error = PangoStrings.noPositions;
          });
        }
        return;
      }
      final playback = ReplayPlayback(
        document: document,
        projection: projection,
        perspective: ReplayTeam.blue,
      )..hideCones();
      final drawing = ReplayDrawing(playback);
      if (!mounted) {
        drawing.dispose();
        playback.dispose();
        return;
      }
      setState(() {
        _document = document;
        _playback = playback;
        _drawing = drawing;
        _loading = false;
      });
      playback.addListener(_syncSide);
      _bindRound();
      _claim();
    } catch (_) {
      if (mounted) {
        setState(() {
          _loading = false;
          _error = PangoStrings.noPositions;
        });
      }
    }
  }

  void _claim() {
    final container = _container;
    final playback = _playback;
    if (container == null || playback == null || _claimed) return;
    _claimed = true;
    _savedMap = container.read(mapProvider);
    _savedSettings = container.read(strategySettingsProvider);
    container
        .read(strategySettingsProvider.notifier)
        .fromHive(StrategySettings());
    container
        .read(mapProvider.notifier)
        .fromHive(playback.frames.projection.map, playback.frame.isAttack);
  }

  void _syncSide() {
    final playback = _playback;
    if (playback == null || !mounted) return;
    ref.read(mapProvider.notifier).setAttack(playback.frame.isAttack);
  }

  void _bindRound() {
    final playback = _playback;
    if (playback == null) return;
    final round = widget.round;
    final steps = snapshotSteps(
      barrierMs:
          barrierMs(buyEndMs: round.vodBuyEndMs, startMs: round.vodStartMs),
      endMs: round.vodEndMs,
    );
    _clock?.removeListener(_onClock);
    _clock?.dispose();
    final clock = SnapshotClock(steps);
    clock.jump(nearestSnapshot(steps, widget.player.positionMs.value));
    clock.addListener(_onClock);
    _clock = clock;
    playback.seek(widget.player.positionMs.value);
    _syncSide();
    if (mounted) setState(() {});
  }

  void _onClock() {
    final clock = _clock;
    final playback = _playback;
    if (clock == null || playback == null) return;
    widget.player.seek(clock.vodMs);
    playback.seek(clock.vodMs);
    if (mounted) setState(() {});
  }

  void _onVideo() {
    final playback = _playback;
    final clock = _clock;
    if (playback == null || clock == null || clock.playing) return;
    final ms = widget.player.positionMs.value;
    playback.seek(ms);
    clock.jump(nearestSnapshot(clock.steps, ms));
    if (mounted) setState(() {});
  }

  double _opacity(String agentId) {
    final document = _document;
    final playback = _playback;
    if (document == null || playback == null) return 1;
    final subject = subjectOfAgent(agentId);
    AnalysisPlayer? player;
    for (final row in widget.session.players) {
      if (row.subject == subject) player = row;
    }
    final lag = sampleLagMs(document, agentId, playback.timeMs);
    final low = (player?.confidence ?? 0) < _lowConfidence;
    final held = lag != null && lag > _heldSampleMs;
    return low || held ? _dimOpacity : 1;
  }

  Future<List<StrategyPage>> _pagesFor(AnalysisRound round) async {
    final document = _document;
    final playback = _playback;
    if (document == null || playback == null) return const [];
    final steps = snapshotSteps(
      barrierMs:
          barrierMs(buyEndMs: round.vodBuyEndMs, startMs: round.vodStartMs),
      endMs: round.vodEndMs,
    );
    final lines = widget.session.segmentsFor(round.index);
    final agents = [
      for (final step in steps)
        freshAgents(
          document,
          playback.frames.frameAt(
            step.vodMs,
            perspective: ReplayTeam.blue,
            watching: '',
          ),
        ),
    ];
    final comms = [
      for (var i = 0; i < steps.length; i++)
        commsBetween(
          lines,
          steps[i].vodMs,
          i + 1 < steps.length
              ? steps[i + 1].vodMs
              : steps[i].vodMs + snapshotIntervalMs,
        ),
    ];
    final attack = round.side == RoundSide.attack ||
        (round.side == null &&
            playback.frames
                .frameAt(steps.first.vodMs,
                    perspective: ReplayTeam.blue, watching: '')
                .isAttack);
    return buildRoundPages(
      steps: steps,
      agents: agents,
      comms: comms,
      isAttack: attack,
      settings: StrategySettings(),
    );
  }

  MapValue? get _map {
    for (final entry in Maps.mapNames.entries) {
      if (entry.value == widget.session.map) return entry.key;
    }
    return _playback?.frames.projection.map;
  }

  Future<void> _saveAnd(
      Future<void> Function(String id, String name) then) async {
    if (_busy) return;
    final map = _map;
    if (map == null) return;
    setState(() => _busy = true);
    try {
      final pages = await _pagesFor(widget.round);
      final number = widget.round.number;
      final strategy = await saveRoundStrategy(
        create: () => ref.read(strategyProvider.notifier).createNewStrategy(
              map: map,
              name: '${_mapLabel()} round $number',
              local: true,
            ),
        pages: pages,
      );
      if (!mounted) return;
      await then(strategy.id, strategy.name);
    } catch (_) {
      if (mounted) setState(() => _error = PangoStrings.exportFailed);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  String _mapLabel() {
    final name = widget.session.map;
    if (name.isEmpty) return 'Round';
    return name[0].toUpperCase() + name.substring(1);
  }

  Future<void> _exportRound() async {
    final path = await FilePicker.platform.saveFile(
      dialogTitle: PangoStrings.exportRound,
      fileName: 'round-${widget.round.number}.ica',
      type: FileType.custom,
      allowedExtensions: const ['ica'],
    );
    if (path == null || !mounted) return;
    await _saveAnd((id, _) async {
      await StrategyImportExportService(ref)
          .zipStrategy(id: id, outputFilePath: path);
    });
  }

  Future<void> _exportMatch() async {
    final dir = await FilePicker.platform.getDirectoryPath(
      dialogTitle: PangoStrings.exportMatch,
    );
    if (dir == null || !mounted) return;
    setState(() => _busy = true);
    try {
      final map = _map;
      if (map == null) return;
      for (final round in widget.session.rounds) {
        final pages = await _pagesFor(round);
        final strategy = await saveRoundStrategy(
          create: () => ref.read(strategyProvider.notifier).createNewStrategy(
                map: map,
                name: '${_mapLabel()} round ${round.number}',
                local: true,
              ),
          pages: pages,
        );
        await StrategyImportExportService(ref).zipStrategy(
          id: strategy.id,
          outputFilePath: p.join(dir, 'round-${round.number}.ica'),
        );
      }
    } catch (_) {
      if (mounted) setState(() => _error = PangoStrings.exportFailed);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _open() async {
    await _saveAnd((id, name) async {
      final map = _map;
      if (map == null || !mounted) return;
      final asked = ref.read(strategyProvider.notifier).askedByTheUserNow();
      final push = StrategyView.open(
        Navigator.of(context),
        asked: asked,
        initialStrategyId: id,
        initialStrategyName: name,
        initialStrategySource: StrategySource.local,
        initialMapValue: map,
        initialIsAttack: widget.round.side != RoundSide.defense,
      );
      if (push is Pushed) await push.closed;
      if (mounted) _claimAgain();
    });
  }

  void _claimAgain() {
    _claimed = false;
    _claim();
  }

  @override
  Widget build(BuildContext context) {
    final playback = _playback;
    final drawing = _drawing;
    final clock = _clock;
    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (playback == null || drawing == null || clock == null) {
      return Center(child: Text(_error ?? PangoStrings.noPositions));
    }
    final map = playback.frames.projection.map;
    return Column(
      children: [
        Expanded(
          child: ReplayCanvas(
            playback: playback,
            drawing: drawing,
            map: map,
            reservedRight: 0,
            agentOpacity: _opacity,
          ),
        ),
        _SnapshotBar(
          clock: clock,
          busy: _busy,
          onExportRound: _exportRound,
          onExportMatch: _exportMatch,
          onOpen: _open,
        ),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.only(bottom: 4),
            child: Text(_error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ),
      ],
    );
  }
}

class _SnapshotBar extends StatelessWidget {
  const _SnapshotBar({
    required this.clock,
    required this.busy,
    required this.onExportRound,
    required this.onExportMatch,
    required this.onOpen,
  });

  final SnapshotClock clock;
  final bool busy;
  final VoidCallback onExportRound;
  final VoidCallback onExportMatch;
  final VoidCallback onOpen;

  @override
  Widget build(BuildContext context) {
    final step = clock.steps[clock.index];
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      child: Wrap(
        crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 4,
        children: [
          IconButton(
            key: const ValueKey('pango-snapshot-prev'),
            tooltip: PangoStrings.previousStep,
            onPressed: () => clock.stepBy(-1),
            icon: const Icon(Icons.skip_previous),
          ),
          IconButton(
            key: const ValueKey('pango-snapshot-play'),
            tooltip: clock.playing ? PangoStrings.pause : PangoStrings.play,
            onPressed: clock.toggle,
            icon: Icon(clock.playing ? Icons.pause : Icons.play_arrow),
          ),
          IconButton(
            key: const ValueKey('pango-snapshot-next'),
            tooltip: PangoStrings.nextStep,
            onPressed: () => clock.stepBy(1),
            icon: const Icon(Icons.skip_next),
          ),
          Text(step.name),
          for (final speed in ReplayPlayback.speeds)
            TextButton(
              key: ValueKey('pango-snapshot-speed-$speed'),
              onPressed: () => clock.setSpeed(speed),
              child: Text(
                '${speed}x',
                style: TextStyle(
                  fontWeight:
                      clock.speed == speed ? FontWeight.w700 : FontWeight.w400,
                ),
              ),
            ),
          TextButton(
            key: const ValueKey('pango-export-round'),
            onPressed: busy ? null : onExportRound,
            child: const Text(PangoStrings.exportRound),
          ),
          TextButton(
            key: const ValueKey('pango-export-match'),
            onPressed: busy ? null : onExportMatch,
            child: const Text(PangoStrings.exportMatch),
          ),
          TextButton(
            key: const ValueKey('pango-open-round'),
            onPressed: busy ? null : onOpen,
            child: const Text(PangoStrings.openInIcarus),
          ),
        ],
      ),
    );
  }
}
