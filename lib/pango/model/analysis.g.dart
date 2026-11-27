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
      comms: json['comms'] == null
          ? null
          : Comms.fromJson(json['comms'] as Map<String, dynamic>),
      quality: json['quality'] == null
          ? null
          : AnalysisQuality.fromJson(json['quality'] as Map<String, dynamic>),
    );

CommsItem _$CommsItemFromJson(Map<String, dynamic> json) => CommsItem(
      type: json['type'] as String,
      segment: json['segment'] as String,
      line: (json['line'] as num).toInt(),
      vodMs: (json['vodMs'] as num).toInt(),
      quote: json['quote'] as String,
      confidence: (json['confidence'] as num).toDouble(),
      speaker: json['speaker'] as String?,
      whyBad: json['whyBad'] as String?,
      betterCall: json['betterCall'] as String?,
      whyGood: json['whyGood'] as String?,
      source: json['source'] as String? ?? 'llm',
    );

CommsRound _$CommsRoundFromJson(Map<String, dynamic> json) => CommsRound(
      round: (json['round'] as num).toInt(),
      status: json['status'] as String,
      score: (json['score'] as num?)?.toInt(),
      subScores: (json['subScores'] as Map<String, dynamic>?)?.map(
        (k, e) => MapEntry(k, (e as num?)?.toInt()),
      ),
      issues: (json['issues'] as List<dynamic>?)
              ?.map((e) => CommsItem.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      goodMoments: (json['goodMoments'] as List<dynamic>?)
              ?.map((e) => CommsItem.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      summary: json['summary'] as String?,
      takeaway: json['takeaway'] as String?,
      confidence: (json['confidence'] as num?)?.toDouble(),
      source: json['source'] as String? ?? 'llm',
    );

CommsSpeaker _$CommsSpeakerFromJson(Map<String, dynamic> json) => CommsSpeaker(
      talkSeconds: (json['talkSeconds'] as num).toDouble(),
      lines: (json['lines'] as num).toInt(),
      issues: (json['issues'] as num).toInt(),
      goodMoments: (json['goodMoments'] as num).toInt(),
      speaker: json['speaker'] as String?,
    );

CommsGroup _$CommsGroupFromJson(Map<String, dynamic> json) => CommsGroup(
      rounds: (json['rounds'] as num).toInt(),
      averageScore: (json['averageScore'] as num?)?.toDouble(),
    );

CommsCoachItem _$CommsCoachItemFromJson(Map<String, dynamic> json) =>
    CommsCoachItem(
      type: json['type'] as String,
      count: (json['count'] as num).toInt(),
      practice: json['practice'] as String,
      example: json['example'] as Map<String, dynamic>?,
      averageSubScore: (json['averageSubScore'] as num?)?.toDouble(),
    );

CommsMatch _$CommsMatchFromJson(Map<String, dynamic> json) => CommsMatch(
      roundsScored: (json['roundsScored'] as num).toInt(),
      roundsFailed: (json['roundsFailed'] as num).toInt(),
      averageScore: (json['averageScore'] as num?)?.toDouble(),
      worstRounds: (json['worstRounds'] as List<dynamic>?)
              ?.map((e) => (e as num).toInt())
              .toList() ??
          [],
      issueCounts: (json['issueCounts'] as Map<String, dynamic>?)?.map(
            (k, e) => MapEntry(k, (e as num).toInt()),
          ) ??
          {},
      speakers: (json['speakers'] as List<dynamic>?)
              ?.map((e) => CommsSpeaker.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      won: _won(json, 'won') == null
          ? const CommsGroup(rounds: 0)
          : CommsGroup.fromJson(_won(json, 'won') as Map<String, dynamic>),
      lost: _lost(json, 'lost') == null
          ? const CommsGroup(rounds: 0)
          : CommsGroup.fromJson(_lost(json, 'lost') as Map<String, dynamic>),
      attack: _attack(json, 'attack') == null
          ? const CommsGroup(rounds: 0)
          : CommsGroup.fromJson(
              _attack(json, 'attack') as Map<String, dynamic>),
      defense: _defense(json, 'defense') == null
          ? const CommsGroup(rounds: 0)
          : CommsGroup.fromJson(
              _defense(json, 'defense') as Map<String, dynamic>),
      coach: (json['coach'] as List<dynamic>?)
              ?.map((e) => CommsCoachItem.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
    );

Comms _$CommsFromJson(Map<String, dynamic> json) => Comms(
      status: json['status'] as String,
      promptVersion: json['promptVersion'] as String,
      reason: json['reason'] as String?,
      family: json['family'] as String?,
      rounds: (json['rounds'] as List<dynamic>?)
              ?.map((e) => CommsRound.fromJson(e as Map<String, dynamic>))
              .toList() ??
          [],
      match: json['match'] == null
          ? null
          : CommsMatch.fromJson(json['match'] as Map<String, dynamic>),
      warnings: (json['warnings'] as List<dynamic>?)
              ?.map((e) => e as String)
              .toList() ??
          [],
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
