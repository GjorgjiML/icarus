// Icarus Pango addition — Apache-2.0
//
// Match Review's words. English only for now; they move into the app's ARB
// files when Pango is translated.

abstract final class PangoStrings {
  static const reviewMatch = 'Review a match';
  static const reviewMatchTooltip =
      'Load a match video: find its rounds and transcribe the comms, all on this PC';
  static const title = 'Match Review';
  static const back = 'Back to the library';

  static const dropTitle = 'Drop a match video here';
  static const dropHint =
      'MP4, MKV, MOV, WebM, AVI, M4V, FLV or TS. Nothing leaves this PC: the video, its audio and the transcript stay here.';
  static const chooseVideo = 'Choose video';
  static const chooseOther = 'Choose another video';
  static const checking = 'Reading the video';

  static const map = 'Map';
  static const pickMap = 'Pick the map';
  static const audioTrack = 'Comms track';
  static const audioAuto = 'Auto (the track with the most speech)';
  static const startingSide = 'Your team started on';
  static const notSure = 'Not sure';
  static const attack = 'Attack';
  static const defense = 'Defense';
  static const startingSideHint =
      'Sides are only shown when you say which side your team started on.';
  static const transcription = 'Transcription';
  static const accurate = 'Accurate';
  static const fast = 'Fast';
  static const noGpu =
      'No NVIDIA GPU found, so comms will be transcribed on the CPU with a smaller model. It is slower and less accurate.';
  static String untestedResolution(int height) =>
      'Round detection was tuned on 720p and 1080p video. ${height}p is untested, so rounds may be missed.';
  static String unevenPlayback(String codec) =>
      'This video uses the $codec codec, which may play back unevenly. The analysis is not affected.';
  static String modelDownload(String size) =>
      'The speech model ($size) downloads once from Hugging Face and is checked before use. Nothing is uploaded.';

  static const analyze = 'Analyze';
  static const downloadAndAnalyze = 'Download model and analyze';
  static const cancel = 'Cancel';
  static const retry = 'Try again';
  static const showDetails = 'Show details';
  static const hideDetails = 'Hide details';
  static const noDetails = 'The analysis engine wrote nothing.';

  static const stageIngest = 'Read the video';
  static const stageRounds = 'Find the rounds';
  static const stageMinimap = 'Read the minimap';
  static const stageAudio = 'Find the comms track';
  static const stageModel = 'Load the speech model';
  static const stageAsr = 'Transcribe the comms';
  static const stageExport = 'Save';

  static const rounds = 'Rounds';
  static const comms = 'Comms';
  static const noRounds =
      'No rounds were found. Round detection reads the score at the top of the screen, so it needs the in-game HUD visible.';
  static const noComms = 'No comms in this round.';
  static const commsPending = 'Transcribing…';
  static const commsMissing = 'Comms were not transcribed.';
  static const lowConfidence = 'Low confidence';
  static String roundConfidence(double c) =>
      'Detected from the HUD, ${(c * 100).round()}% confident';
  static String heard(String raw) => 'Heard “$raw”';
  static const unsureLine = 'The speech model was unsure of this line';
  static String round(int number) => 'Round $number';
  static const won = 'Won';
  static const lost = 'Lost';
  static const play = 'Play (Space)';
  static const pause = 'Pause (Space)';

  static const video = 'Video';
  static const snapshots = 'Snapshots';
  static const noPositions =
      'No positions for this video yet. They appear after the minimap stage, and only when this map has an accepted calibration.';
  static const previousStep = 'Previous step';
  static const nextStep = 'Next step';
  static const exportRound = 'Export round';
  static const exportMatch = 'Export match';
  static const openInIcarus = 'Open in Icarus';
  static const exportFailed = 'Could not save this round.';
  static const forgetVoices = 'Forget voices';
}
