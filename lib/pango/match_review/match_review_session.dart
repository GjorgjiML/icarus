// Icarus Pango addition — Apache-2.0
//
// One VOD under review: its rounds and comms, either loaded from the cached
// analysis or filled in live as the sidecar reports them. The setup screen
// starts the run; the review screen keeps watching the same session, so the
// first rounds are on screen while the comms are still being transcribed.

import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:icarus/pango/comms/comms_focus.dart';
import 'package:icarus/pango/model/analysis.dart';
import 'package:icarus/pango/model/vod_id.dart';
import 'package:icarus/pango/pango_strings.dart';
import 'package:icarus/pango/sidecar/sidecar_client.dart';
import 'package:path/path.dart' as p;

/// File name of the smooth playback copy inside a VOD's analysis dir.
const playbackCopyName = 'proxy.mp4';

/// The playback copy made for [vodPath] earlier, if it is still there.
Future<String?> existingPlaybackCopy(String vodPath, {String? root}) async {
  final file = File(p.join(
      analysisDirFor(await computeVodId(vodPath), root: root),
      playbackCopyName));
  return await file.exists() && await file.length() > 0 ? file.path : null;
}

/// The sidecar's progress stages, in the order a run goes through them.
const analysisStages = [
  'ingest',
  'rounds',
  'audio',
  'model',
  'asr',
  'comms',
  'export'
];

String stageLabel(String stage) => switch (stage) {
      'ingest' => PangoStrings.stageIngest,
      'rounds' => PangoStrings.stageRounds,
      'audio' => PangoStrings.stageAudio,
      'model' => PangoStrings.stageModel,
      'asr' => PangoStrings.stageAsr,
      'comms' => PangoStrings.stageComms,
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
        durationMs = analysis.vod.durationMs,
        playbackCopyReason = null {
    _apply(analysis);
  }

  MatchReviewSession.pending(AnalyzeRequest request,
      {required this.durationMs, this.playbackCopyReason})
      : vodPath = request.vodPath,
        map = request.map,
        _request = request;

  final String vodPath;
  final String map;
  final int durationMs;
  AnalyzeRequest? _request;

  /// Why the probe suggested a smooth playback copy, or null when the
  /// original should play well.
  final String? playbackCopyReason;

  List<AnalysisRound> rounds = [];
  List<AnalysisPlayer> players = const [];

  /// sha256 id of the VOD, once an analysis exists.
  String? vodId;

  /// Every line so far, sorted by start.
  List<TranscriptSegment> segments = [];
  List<String> warnings = [];

  /// Scores for the rounds, filled as the comms stage reports them.
  Comms? comms;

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

  CallRating? _callRating;
  var _callSeen = -1;
  var _callTail = '';
  var _callMap = '';

  /// Call score for every round that has a transcript line. Cached until the
  /// transcript or the map changes. Playback rebuilds the screen often.
  CallRating callRating() {
    final tail = segments.isEmpty ? '' : '${segments.last.id}|${segments.last.text}';
    if (_callRating != null &&
        _callSeen == segments.length &&
        _callTail == tail &&
        _callMap == map) {
      return _callRating!;
    }
    _callSeen = segments.length;
    _callTail = tail;
    _callMap = map;
    _callRating = rateTranscript(
      [for (final segment in segments) FocusLineIn.fromSegment(segment)],
      FocusLexicon.forMap(map),
    );
    return _callRating!;
  }

  /// The lines of round [index].
  List<TranscriptSegment> segmentsFor(int index) => [
        for (final s in segments)
          if (s.round == index) s
      ];

  /// The comms grade for round [index], once that round has been scored.
  CommsRound? commsFor(int index) {
    for (final round in comms?.rounds ?? const <CommsRound>[]) {
      if (round.round == index) return round;
    }
    return null;
  }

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
        case SidecarComms(:final round):
          _takeCommsRound(round);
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

  /// Scores comms for an analysis already on disk. Rounds arrive one by one.
  /// A missing model comes back as status "queued" and runs later on its own.
  Future<void> scoreComms(SidecarClient client) async {
    final id = vodId;
    if (id == null || running || _disposed) return;
    _client = client;
    running = true;
    failure = null;
    progress = null;
    _notify();
    final req = client.request('analyze_comms', {'vodId': id});
    _requestId = req.id;
    await for (final event in req.events) {
      if (_disposed) continue;
      switch (event) {
        case SidecarProgress():
          progress = event;
        case SidecarComms(:final round):
          _takeCommsRound(round);
        case SidecarResult(:final result):
          final path = result['path'] as String?;
          if (path != null) {
            try {
              comms = Analysis.parse(await File(path).readAsString()).comms;
            } catch (_) {
              // The rounds that streamed in stay on screen.
            }
          }
          running = false;
        case SidecarFailure():
          failure = event;
          running = false;
        case SidecarRound() || SidecarSegments():
          break;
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

  /// The smooth playback copy: the cached one if it was made before,
  /// otherwise one the sidecar makes now when the probe asked for it. Null
  /// when the original is the one to play. Never throws: a failed copy
  /// leaves the original playing.
  Future<String?> playbackCopy({String? root, SidecarClient? client}) async {
    try {
      final existing = await existingPlaybackCopy(vodPath, root: root);
      if (existing != null) return existing;
      client ??= _client;
      if (playbackCopyReason == null || client == null || _disposed) {
        return null;
      }
      final result = await client.call('make_proxy', {
        'path': vodPath,
        if (root != null) 'cacheDir': root,
      });
      return result['path'] as String?;
    } on SidecarFailure {
      return null;
    } on FileSystemException {
      return null;
    }
  }

  void _apply(Analysis analysis) {
    vodId = analysis.vod.id;
    players = analysis.players;
    rounds = [...analysis.rounds]
      ..sort((a, b) => a.vodStartMs.compareTo(b.vodStartMs));
    segments = [...analysis.segments]
      ..sort((a, b) => a.vodStartMs.compareTo(b.vodStartMs));
    warnings = [
      ...analysis.quality?.warnings ?? const [],
      ...analysis.comms?.warnings ?? const [],
    ];
    comms = analysis.comms;
    hasTranscript = analysis.transcript != null;
    if (hasTranscript) {
      transcribedRounds.addAll([for (final r in rounds) r.index]);
    }
  }

  void _takeCommsRound(CommsRound round) {
    final existing = comms;
    comms = Comms(
      status: existing?.status ?? 'partial',
      promptVersion: existing?.promptVersion ?? '',
      reason: existing?.reason,
      family: existing?.family,
      rounds: [
        for (final scored in existing?.rounds ?? const <CommsRound>[])
          if (scored.round != round.round) scored,
        round,
      ]..sort((a, b) => a.round.compareTo(b.round)),
      match: existing?.match,
      warnings: existing?.warnings ?? const [],
    );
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
