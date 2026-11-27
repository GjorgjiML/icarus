// Icarus Pango addition — Apache-2.0
//
// One VOD under review: its rounds and comms, either loaded from the cached
// analysis or filled in live as the sidecar reports them. The setup screen
// starts the run; the review screen keeps watching the same session, so the
// first rounds are on screen while the comms are still being transcribed.

import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/pango_strings.dart';
import 'package:icarus/pango/sidecar/sidecar_client.dart';

/// The sidecar's progress stages, in the order a run goes through them.
const analysisStages = [
  'ingest',
  'rounds',
  'minimap',
  'audio',
  'model',
  'asr',
  'export'
];

String stageLabel(String stage) => switch (stage) {
      'ingest' => PangoStrings.stageIngest,
      'rounds' => PangoStrings.stageRounds,
      'minimap' => PangoStrings.stageMinimap,
      'audio' => PangoStrings.stageAudio,
      'model' => PangoStrings.stageModel,
      'asr' => PangoStrings.stageAsr,
      'export' => PangoStrings.stageExport,
      _ => stage,
    };

/// What `analyze` is asked to do (SPEC.md §6).
class AnalyzeRequest {
  const AnalyzeRequest({
    required this.vodPath,
    required this.map,
    this.audioTrack,
    this.startingSide,
    this.asrPreset = 'accurate',
    this.allowDownload = false,
  });

  final String vodPath;
  final String map;
  final int? audioTrack;
  final RoundSide? startingSide;
  final String asrPreset;
  final bool allowDownload;

  Map<String, dynamic> toParams() => {
        'vodPath': vodPath,
        'map': map,
        if (audioTrack != null) 'audioTrack': audioTrack,
        if (startingSide != null) 'startingSide': startingSide!.name,
        'options': {'asrPreset': asrPreset, 'allowDownload': allowDownload},
      };
}

class MatchReviewSession extends ChangeNotifier {
  MatchReviewSession.fromAnalysis(this.vodPath, Analysis analysis)
      : map = analysis.map,
        durationMs = analysis.vod.durationMs {
    _apply(analysis);
  }

  MatchReviewSession.pending(AnalyzeRequest request, {required this.durationMs})
      : vodPath = request.vodPath,
        map = request.map,
        _request = request;

  final String vodPath;
  final String map;
  final int durationMs;
  AnalyzeRequest? _request;

  List<AnalysisRound> rounds = [];
  List<AnalysisPlayer> players = const [];
  AnalysisPositions? positions;

  /// sha256 id of the VOD, once an analysis exists. The icrp sits beside it.
  String? vodId;

  /// Every line so far, sorted by start.
  List<TranscriptSegment> segments = [];
  List<String> warnings = [];

  /// Whether the run that made this session transcribed comms at all.
  bool hasTranscript = false;

  /// Rounds whose comms have arrived.
  final transcribedRounds = <int>{};

  bool running = false;
  SidecarProgress? progress;
  SidecarFailure? failure;

  SidecarClient? _client;
  String? _requestId;
  bool _disposed = false;

  bool get finished => !running && failure == null && _request == null;

  /// The sidecar's recent stderr, for "show details".
  List<String> get log => _client?.recentLog ?? const [];

  /// Whether the run has got as far as knowing the rounds.
  bool get hasRounds => rounds.isNotEmpty;

  /// The lines of round [index].
  List<TranscriptSegment> segmentsFor(int index) => [
        for (final s in segments)
          if (s.round == index) s
      ];

  /// Runs `analyze`, updating as events arrive. Completes when the run ends,
  /// however it ends; [failure] says if it went wrong.
  Future<void> run(SidecarClient client) async {
    final request = _request;
    if (request == null || running) return;
    _client = client;
    running = true;
    failure = null;
    progress = null;
    _notify();
    final req = client.request('analyze', request.toParams());
    _requestId = req.id;
    await for (final event in req.events) {
      if (_disposed) continue;
      switch (event) {
        case SidecarProgress():
          progress = event;
        case SidecarRound(:final round):
          rounds = [
            for (final r in rounds)
              if (r.index != round.index) r,
            round,
          ]..sort((a, b) => a.vodStartMs.compareTo(b.vodStartMs));
        case SidecarSegments(:final round, segments: final lines):
          hasTranscript = true;
          transcribedRounds.add(round);
          segments = [
            for (final s in segments)
              if (s.round != round) s,
            ...lines,
          ]..sort((a, b) => a.vodStartMs.compareTo(b.vodStartMs));
        case SidecarResult(:final result):
          final path = result['path'] as String?;
          if (path != null) {
            try {
              _apply(Analysis.parse(await File(path).readAsString()));
            } catch (_) {
              // What streamed in is already on screen; the cache file is
              // read again next time this VOD is opened.
            }
          }
          _request = null;
          running = false;
        case SidecarFailure():
          failure = event;
          running = false;
      }
      _notify();
    }
    _requestId = null;
  }

  /// Retries a failed run; stages that finished are reused from the cache.
  Future<void> retry() async {
    final client = _client;
    if (client == null || running) return;
    await run(client);
  }

  Future<void> cancel() async {
    final id = _requestId;
    if (id != null) await _client?.cancel(id);
  }

  void _apply(Analysis analysis) {
    vodId = analysis.vod.id;
    players = analysis.players;
    positions = analysis.positions;
    rounds = [...analysis.rounds]
      ..sort((a, b) => a.vodStartMs.compareTo(b.vodStartMs));
    segments = [...analysis.segments]
      ..sort((a, b) => a.vodStartMs.compareTo(b.vodStartMs));
    warnings = analysis.quality?.warnings ?? const [];
    hasTranscript = analysis.transcript != null;
    if (hasTranscript) {
      transcribedRounds.addAll([for (final r in rounds) r.index]);
    }
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    if (running) unawaited(cancel());
    super.dispose();
  }
}
