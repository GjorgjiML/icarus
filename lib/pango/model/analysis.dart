// Icarus Pango addition — Apache-2.0
//
// analysis.json as Match Review reads it (SPEC.md §5). The sidecar's pydantic
// models in sidecar/src/pango_sidecar/pipeline/models.py write it; both sides
// test against sidecar/tests/fixtures/analysis_v1.json and analysis_v2.json.
// Unknown keys are ignored and optional ones may be missing, so newer
// additive fields never break an older app. Only a newer major
// schemaVersion is refused. Version 2 adds the optional comms object.

import 'dart:convert';

import 'package:json_annotation/json_annotation.dart';

part 'analysis.g.dart';

const supportedAnalysisSchemaVersion = 2;

class UnsupportedAnalysisVersion implements Exception {
  const UnsupportedAnalysisVersion(this.version);

  final int version;

  String get userMessage =>
      'This analysis was made by a newer version of Pango. Update the app, or analyze the video again.';

  @override
  String toString() => 'UnsupportedAnalysisVersion($version)';
}

@JsonSerializable(createToJson: false)
class Analysis {
  const Analysis({
    required this.schemaVersion,
    required this.vod,
    required this.map,
    required this.rounds,
    this.players = const [],
    this.positions,
    this.transcript,
    this.comms,
    this.quality,
  });

  final int schemaVersion;
  final AnalysisVod vod;

  /// Icarus map value name, e.g. "haven".
  final String map;

  @JsonKey(defaultValue: <AnalysisRound>[])
  final List<AnalysisRound> rounds;

  @JsonKey(defaultValue: <AnalysisPlayer>[])
  final List<AnalysisPlayer> players;

  final AnalysisPositions? positions;

  final AnalysisTranscript? transcript;

  /// Round scores and the match rollup. Absent on a version 1 analysis.
  final Comms? comms;

  final AnalysisQuality? quality;

  List<TranscriptSegment> get segments => transcript?.segments ?? const [];

  factory Analysis.fromJson(Map<String, dynamic> json) {
    final version = (json['schemaVersion'] as num?)?.toInt() ?? 0;
    if (version > supportedAnalysisSchemaVersion) {
      throw UnsupportedAnalysisVersion(version);
    }
    return _$AnalysisFromJson(json);
  }

  factory Analysis.parse(String source) =>
      Analysis.fromJson(jsonDecode(source) as Map<String, dynamic>);
}

@JsonSerializable(createToJson: false)
class CommsItem {
  const CommsItem({
    required this.type,
    required this.segment,
    required this.line,
    required this.vodMs,
    required this.quote,
    required this.confidence,
    this.speaker,
    this.whyBad,
    this.betterCall,
    this.whyGood,
    this.source = 'llm',
  });

  final String type;
  final String segment;
  final int line;
  final int vodMs;
  final String? speaker;
  final String quote;
  final String? whyBad;
  final String? betterCall;
  final String? whyGood;
  final double confidence;

  @JsonKey(defaultValue: 'llm')
  final String source;

  factory CommsItem.fromJson(Map<String, dynamic> json) =>
      _$CommsItemFromJson(json);
}

@JsonSerializable(createToJson: false)
class CommsRound {
  const CommsRound({
    required this.round,
    required this.status,
    this.score,
    this.subScores,
    this.issues = const [],
    this.goodMoments = const [],
    this.summary,
    this.takeaway,
    this.confidence,
    this.source = 'llm',
  });

  final int round;

  /// ok, silent or failed.
  final String status;
  final int? score;

  /// clarity, infoTiming, callAccuracy, noise, leadership. A null value means
  /// that part could not be scored.
  final Map<String, int?>? subScores;

  @JsonKey(defaultValue: <CommsItem>[])
  final List<CommsItem> issues;

  @JsonKey(defaultValue: <CommsItem>[])
  final List<CommsItem> goodMoments;

  final String? summary;
  final String? takeaway;
  final double? confidence;

  @JsonKey(defaultValue: 'llm')
  final String source;

  factory CommsRound.fromJson(Map<String, dynamic> json) =>
      _$CommsRoundFromJson(json);
}

@JsonSerializable(createToJson: false)
class CommsSpeaker {
  const CommsSpeaker({
    required this.talkSeconds,
    required this.lines,
    required this.issues,
    required this.goodMoments,
    this.speaker,
  });

  final String? speaker;
  final double talkSeconds;
  final int lines;
  final int issues;
  final int goodMoments;

  factory CommsSpeaker.fromJson(Map<String, dynamic> json) =>
      _$CommsSpeakerFromJson(json);
}

@JsonSerializable(createToJson: false)
class CommsGroup {
  const CommsGroup({required this.rounds, this.averageScore});

  final int rounds;
  final double? averageScore;

  factory CommsGroup.fromJson(Map<String, dynamic> json) =>
      _$CommsGroupFromJson(json);
}

@JsonSerializable(createToJson: false)
class CommsCoachItem {
  const CommsCoachItem({
    required this.type,
    required this.count,
    required this.practice,
    this.example,
    this.averageSubScore,
  });

  final String type;
  final int count;
  final String practice;
  final Map<String, dynamic>? example;
  final double? averageSubScore;

  factory CommsCoachItem.fromJson(Map<String, dynamic> json) =>
      _$CommsCoachItemFromJson(json);
}

@JsonSerializable(createToJson: false)
class CommsMatch {
  const CommsMatch({
    required this.roundsScored,
    required this.roundsFailed,
    this.averageScore,
    this.worstRounds = const [],
    this.issueCounts = const {},
    this.speakers = const [],
    this.won = const CommsGroup(rounds: 0),
    this.lost = const CommsGroup(rounds: 0),
    this.attack = const CommsGroup(rounds: 0),
    this.defense = const CommsGroup(rounds: 0),
    this.coach = const [],
  });

  final double? averageScore;
  final int roundsScored;
  final int roundsFailed;

  @JsonKey(defaultValue: <int>[])
  final List<int> worstRounds;

  @JsonKey(defaultValue: <String, int>{})
  final Map<String, int> issueCounts;

  @JsonKey(defaultValue: <CommsSpeaker>[])
  final List<CommsSpeaker> speakers;

  @JsonKey(readValue: _won)
  final CommsGroup won;

  @JsonKey(readValue: _lost)
  final CommsGroup lost;

  @JsonKey(readValue: _attack)
  final CommsGroup attack;

  @JsonKey(readValue: _defense)
  final CommsGroup defense;

  @JsonKey(defaultValue: <CommsCoachItem>[])
  final List<CommsCoachItem> coach;

  factory CommsMatch.fromJson(Map<String, dynamic> json) =>
      _$CommsMatchFromJson(json);
}

Object? _split(Map<dynamic, dynamic> json, String group, String key) {
  final side = json[group];
  if (side is Map) return side[key];
  return null;
}

Object? _won(Map<dynamic, dynamic> json, String _) => _split(json, 'byResult', 'won');

Object? _lost(Map<dynamic, dynamic> json, String _) => _split(json, 'byResult', 'lost');

Object? _attack(Map<dynamic, dynamic> json, String _) => _split(json, 'bySide', 'attack');

Object? _defense(Map<dynamic, dynamic> json, String _) =>
    _split(json, 'bySide', 'defense');

@JsonSerializable(createToJson: false)
class Comms {
  const Comms({
    required this.status,
    required this.promptVersion,
    this.reason,
    this.family,
    this.rounds = const [],
    this.match,
    this.warnings = const [],
  });

  /// ok, partial, failed, queued or skipped.
  final String status;
  final String promptVersion;
  final String? reason;
  final String? family;

  @JsonKey(defaultValue: <CommsRound>[])
  final List<CommsRound> rounds;

  @JsonKey(name: 'match')
  final CommsMatch? match;

  @JsonKey(defaultValue: <String>[])
  final List<String> warnings;

  factory Comms.fromJson(Map<String, dynamic> json) => _$CommsFromJson(json);
}

@JsonSerializable(createToJson: false)
class AnalysisVod {
  const AnalysisVod({
    required this.path,
    required this.id,
    required this.durationMs,
    this.fps,
    this.width,
    this.height,
    this.audioTracks = const [],
  });

  final String path;
  final String id;
  final int durationMs;
  final double? fps;
  final int? width;
  final int? height;

  @JsonKey(defaultValue: <AudioTrack>[])
  final List<AudioTrack> audioTracks;

  factory AnalysisVod.fromJson(Map<String, dynamic> json) =>
      _$AnalysisVodFromJson(json);
}

@JsonSerializable(createToJson: false)
class AudioTrack {
  const AudioTrack(
      {required this.index, this.label, this.codec, this.channels});

  final int index;
  final String? label;
  final String? codec;
  final int? channels;

  factory AudioTrack.fromJson(Map<String, dynamic> json) =>
      _$AudioTrackFromJson(json);
}

enum RoundSide { attack, defense }

enum RoundWinner { ally, enemy }

@JsonSerializable(createToJson: false)
class AnalysisRound {
  const AnalysisRound({
    required this.index,
    required this.number,
    required this.half,
    required this.vodStartMs,
    required this.vodEndMs,
    required this.scoreBefore,
    required this.source,
    required this.confidence,
    this.side,
    this.sideSource,
    this.vodBuyEndMs,
    this.winner,
  });

  /// 0-based position in [Analysis.rounds].
  final int index;

  /// 1-based round number in the match (ally + enemy score before it, + 1).
  final int number;
  final int half;

  @JsonKey(unknownEnumValue: JsonKey.nullForUndefinedEnumValue)
  final RoundSide? side;

  /// Where [side] came from: "user" when the user said which side the team
  /// started on.
  final String? sideSource;

  final int vodStartMs;
  final int? vodBuyEndMs;
  final int vodEndMs;
  final Score scoreBefore;

  @JsonKey(unknownEnumValue: JsonKey.nullForUndefinedEnumValue)
  final RoundWinner? winner;

  /// "cv" (read from the HUD) or "replay".
  final String source;
  final double confidence;

  factory AnalysisRound.fromJson(Map<String, dynamic> json) =>
      _$AnalysisRoundFromJson(json);
}

@JsonSerializable(createToJson: false)
class Score {
  const Score({required this.ally, required this.enemy});

  final int ally;
  final int enemy;

  factory Score.fromJson(Map<String, dynamic> json) => _$ScoreFromJson(json);
}

@JsonSerializable(createToJson: false)
class AnalysisTranscript {
  const AnalysisTranscript({
    required this.asrModel,
    this.language = 'en',
    this.vocabVersion,
    this.audioTrack,
    this.separation,
    this.diarization,
    this.segments = const [],
  });

  @JsonKey(defaultValue: 'en')
  final String language;
  final String asrModel;
  final String? vocabVersion;
  final int? audioTrack;
  final String? separation;

  /// status and reason when speaker labels were skipped or run.
  final AnalysisDiarization? diarization;

  @JsonKey(defaultValue: <TranscriptSegment>[])
  final List<TranscriptSegment> segments;

  factory AnalysisTranscript.fromJson(Map<String, dynamic> json) =>
      _$AnalysisTranscriptFromJson(json);
}

@JsonSerializable(createToJson: false)
class TranscriptSegment {
  const TranscriptSegment({
    required this.id,
    required this.vodStartMs,
    required this.vodEndMs,
    required this.text,
    required this.rawText,
    required this.confidence,
    this.round,
    this.speaker,
    this.words = const [],
    this.corrections = const [],
    this.source = 'asr',
  });

  final String id;

  /// Index of the round this line belongs to, or null between rounds.
  final int? round;
  final int vodStartMs;
  final int vodEndMs;
  final String? speaker;
  final String text;
  final String rawText;

  @JsonKey(defaultValue: <TranscriptWord>[])
  final List<TranscriptWord> words;

  @JsonKey(defaultValue: <TranscriptCorrection>[])
  final List<TranscriptCorrection> corrections;

  final double confidence;

  @JsonKey(defaultValue: 'asr')
  final String source;

  factory TranscriptSegment.fromJson(Map<String, dynamic> json) =>
      _$TranscriptSegmentFromJson(json);
}

@JsonSerializable(createToJson: false)
class TranscriptWord {
  const TranscriptWord(
      {required this.w, required this.s, required this.e, required this.p});

  final String w;
  final int s;
  final int e;
  final double p;

  factory TranscriptWord.fromJson(Map<String, dynamic> json) =>
      _$TranscriptWordFromJson(json);
}

@JsonSerializable(createToJson: false)
class TranscriptCorrection {
  const TranscriptCorrection(
      {required this.from, required this.to, required this.rule});

  final String from;
  final String to;

  /// site, term, fuzzy, misheard, homophone or numbers.
  final String rule;

  factory TranscriptCorrection.fromJson(Map<String, dynamic> json) =>
      _$TranscriptCorrectionFromJson(json);
}

@JsonSerializable(createToJson: false)
class AnalysisQuality {
  const AnalysisQuality(
      {required this.roundsDetected,
      this.roundsExpected,
      this.warnings = const []});

  final int roundsDetected;
  final int? roundsExpected;

  @JsonKey(defaultValue: <String>[])
  final List<String> warnings;

  factory AnalysisQuality.fromJson(Map<String, dynamic> json) =>
      _$AnalysisQualityFromJson(json);
}

@JsonSerializable(createToJson: false)
@JsonSerializable(createToJson: false)
class AnalysisDiarization {
  const AnalysisDiarization({required this.status, this.reason});

  final String status;
  final String? reason;

  factory AnalysisDiarization.fromJson(Map<String, dynamic> json) =>
      _$AnalysisDiarizationFromJson(json);
}

@JsonSerializable(createToJson: false)
class AnalysisPlayer {
  const AnalysisPlayer({
    required this.subject,
    required this.confidence,
    required this.source,
    this.agentId,
    this.agent,
    this.team,
  });

  final String subject;
  final String? agentId;
  final String? agent;
  final String? team;
  final double confidence;
  final String source;

  factory AnalysisPlayer.fromJson(Map<String, dynamic> json) =>
      _$AnalysisPlayerFromJson(json);
}

@JsonSerializable(createToJson: false)
class AnalysisPositions {
  const AnalysisPositions({
    required this.file,
    required this.source,
    required this.detector,
    this.format,
    this.timeBase,
  });

  /// File name inside the analysis directory, usually pango.icrp.
  final String file;
  final String? format;
  final String source;
  final String? timeBase;
  final String detector;

  factory AnalysisPositions.fromJson(Map<String, dynamic> json) =>
      _$AnalysisPositionsFromJson(json);
}
