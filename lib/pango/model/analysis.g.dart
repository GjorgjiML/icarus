// GENERATED CODE - DO NOT MODIFY BY HAND

part of 'analysis.dart';

// **************************************************************************
// JsonSerializableGenerator
// **************************************************************************

Analysis _$AnalysisFromJson(Map<String, dynamic> json) => Analysis(
      schemaVersion: (json['schemaVersion'] as num).toInt(),
      vod: AnalysisVod.fromJson(json['vod'] as Map<String, dynamic>),
      map: json['map'] as String,
      rounds: (json['rounds'] as List<dynamic>?)
              ?.map((e) => AnalysisRound.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      players: (json['players'] as List<dynamic>?)
              ?.map((e) => AnalysisPlayer.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      positions: json['positions'] == null
          ? null
          : AnalysisPositions.fromJson(
              json['positions'] as Map<String, dynamic>),
      transcript: json['transcript'] == null
          ? null
          : AnalysisTranscript.fromJson(
              json['transcript'] as Map<String, dynamic>),
      quality: json['quality'] == null
          ? null
          : AnalysisQuality.fromJson(json['quality'] as Map<String, dynamic>),
    );

AnalysisVod _$AnalysisVodFromJson(Map<String, dynamic> json) => AnalysisVod(
      path: json['path'] as String,
      id: json['id'] as String,
      durationMs: (json['durationMs'] as num).toInt(),
      fps: (json['fps'] as num?)?.toDouble(),
      width: (json['width'] as num?)?.toInt(),
      height: (json['height'] as num?)?.toInt(),
      audioTracks: (json['audioTracks'] as List<dynamic>?)
              ?.map((e) => AudioTrack.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
    );

AudioTrack _$AudioTrackFromJson(Map<String, dynamic> json) => AudioTrack(
      index: (json['index'] as num).toInt(),
      label: json['label'] as String?,
      codec: json['codec'] as String?,
      channels: (json['channels'] as num?)?.toInt(),
    );

AnalysisRound _$AnalysisRoundFromJson(Map<String, dynamic> json) =>
    AnalysisRound(
      index: (json['index'] as num).toInt(),
      number: (json['number'] as num).toInt(),
      half: (json['half'] as num).toInt(),
      vodStartMs: (json['vodStartMs'] as num).toInt(),
      vodEndMs: (json['vodEndMs'] as num).toInt(),
      scoreBefore: Score.fromJson(json['scoreBefore'] as Map<String, dynamic>),
      source: json['source'] as String,
      confidence: (json['confidence'] as num).toDouble(),
      side: $enumDecodeNullable(_$RoundSideEnumMap, json['side'],
          unknownValue: JsonKey.nullForUndefinedEnumValue),
      sideSource: json['sideSource'] as String?,
      vodBuyEndMs: (json['vodBuyEndMs'] as num?)?.toInt(),
      winner: $enumDecodeNullable(_$RoundWinnerEnumMap, json['winner'],
          unknownValue: JsonKey.nullForUndefinedEnumValue),
    );

const _$RoundSideEnumMap = {
  RoundSide.attack: 'attack',
  RoundSide.defense: 'defense',
};

const _$RoundWinnerEnumMap = {
  RoundWinner.ally: 'ally',
  RoundWinner.enemy: 'enemy',
};

Score _$ScoreFromJson(Map<String, dynamic> json) => Score(
      ally: (json['ally'] as num).toInt(),
      enemy: (json['enemy'] as num).toInt(),
    );

AnalysisTranscript _$AnalysisTranscriptFromJson(Map<String, dynamic> json) =>
    AnalysisTranscript(
      asrModel: json['asrModel'] as String,
      language: json['language'] as String? ?? 'en',
      vocabVersion: json['vocabVersion'] as String?,
      audioTrack: (json['audioTrack'] as num?)?.toInt(),
      separation: json['separation'] as String?,
      diarization: json['diarization'] == null
          ? null
          : AnalysisDiarization.fromJson(
              json['diarization'] as Map<String, dynamic>),
      segments: (json['segments'] as List<dynamic>?)
              ?.map(
                  (e) => TranscriptSegment.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
    );

TranscriptSegment _$TranscriptSegmentFromJson(Map<String, dynamic> json) =>
    TranscriptSegment(
      id: json['id'] as String,
      vodStartMs: (json['vodStartMs'] as num).toInt(),
      vodEndMs: (json['vodEndMs'] as num).toInt(),
      text: json['text'] as String,
      rawText: json['rawText'] as String,
      confidence: (json['confidence'] as num).toDouble(),
      round: (json['round'] as num?)?.toInt(),
      speaker: json['speaker'] as String?,
      words: (json['words'] as List<dynamic>?)
              ?.map((e) => TranscriptWord.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      corrections: (json['corrections'] as List<dynamic>?)
              ?.map((e) =>
                  TranscriptCorrection.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      source: json['source'] as String? ?? 'asr',
    );

TranscriptWord _$TranscriptWordFromJson(Map<String, dynamic> json) =>
    TranscriptWord(
      w: json['w'] as String,
      s: (json['s'] as num).toInt(),
      e: (json['e'] as num).toInt(),
      p: (json['p'] as num).toDouble(),
    );

TranscriptCorrection _$TranscriptCorrectionFromJson(
        Map<String, dynamic> json) =>
    TranscriptCorrection(
      from: json['from'] as String,
      to: json['to'] as String,
      rule: json['rule'] as String,
    );

AnalysisQuality _$AnalysisQualityFromJson(Map<String, dynamic> json) =>
    AnalysisQuality(
      roundsDetected: (json['roundsDetected'] as num).toInt(),
      roundsExpected: (json['roundsExpected'] as num?)?.toInt(),
      warnings: (json['warnings'] as List<dynamic>?)
              ?.map((e) => e as String)
              .toList() ??
          [],
    );

AnalysisDiarization _$AnalysisDiarizationFromJson(Map<String, dynamic> json) =>
    AnalysisDiarization(
      status: json['status'] as String,
      reason: json['reason'] as String?,
    );

AnalysisPlayer _$AnalysisPlayerFromJson(Map<String, dynamic> json) =>
    AnalysisPlayer(
      subject: json['subject'] as String,
      confidence: (json['confidence'] as num).toDouble(),
      source: json['source'] as String,
      agentId: json['agentId'] as String?,
      agent: json['agent'] as String?,
      team: json['team'] as String?,
    );

AnalysisPositions _$AnalysisPositionsFromJson(Map<String, dynamic> json) =>
    AnalysisPositions(
      file: json['file'] as String,
      source: json['source'] as String,
      detector: json['detector'] as String,
      format: json['format'] as String?,
      timeBase: json['timeBase'] as String?,
    );
