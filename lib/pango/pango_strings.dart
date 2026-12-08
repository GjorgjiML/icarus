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
      'Any video file: MP4, MKV, MOV, WebM, AVI, WMV, FLV, TS and more. Nothing leaves this PC: the video, its audio and the transcript stay here.';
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
  static String playbackCopy(String reason) =>
      'This video may play unevenly: $reason. Pango makes a smooth 720p copy for playback in the background. The analysis reads the original.';
  static const playbackCopyReady =
      'Switched to the smooth playback copy.';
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
  static const stageAudio = 'Find the comms track';
  static const stageModel = 'Load the speech model';
  static const stageAsr = 'Transcribe the comms';
  static const stageComms = 'Score the comms';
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
  static const commsDashboard = 'Comms';
  static const whatWeSaid = 'What the team said';
  static const focusNote =
      'Counted from the words in the transcript. A position is a callout or a site. An ability is utility by name. Where to play is a plan, such as default or play A.';
  static const callScoreNote =
      'The score is out of 100. Where to play is worth 40, positions 30, an agent on a place 15, and abilities 15. A couple of calls fill a part. Repeating a call does not raise it further.';
  static const positions = 'Positions';
  static const abilities = 'Abilities';
  static const whereToPlay = 'Where to play';
  static const agentAndPlace = 'Agent and place';
  static const focusEmpty =
      'No position, ability, or play call in this transcript.';
  static const focusFilterEmpty = 'Nothing in this filter.';
  static const allCalls = 'All';
  static const betweenRounds = 'Between rounds';
  static const scoreComms = 'Score comms';
  static const commsNotScored = 'Comms have not been scored.';
  static const commsQueued =
      'The comms model is still downloading. Scoring starts when it finishes.';
  static const commsSkipped = 'There is no transcript to score yet.';
  static const average = 'Average';
  static const coach = 'Practise';
  static const speakers = 'Speakers';
  static const issues = 'Issues';
  static const exportMarkdown = 'Markdown';
  static const exportJson = 'JSON';
  static const exportPdf = 'PDF';
  static const saveCommsPdf = 'Save the comms PDF';
  static const openReport = 'Open PDF';
  static const openReportFile = 'Open';
  static const openReportFolder = 'Open folder';
  static String savedReport(String name) => 'Saved $name.';
  static String betterCall(String call) => 'Better: $call';
  static const anySide = 'Any side';
  static const anyIssue = 'Any issue';
  static const anySpeaker = 'Any speaker';
  static const worstFirst = 'Worst first';
  static const roundOrder = 'Round order';
  static const goodMoment = 'Good moment';
  static String issueType(String type) => switch (type) {
        'late_call' => 'Late call',
        'vague_call' => 'Vague call',
        'wrong_callout' => 'Wrong callout',
        'no_plan' => 'No plan',
        'overlapping_talk' => 'Talking over',
        'toxic_or_tilt' => 'Toxic',
        'silence_in_key_moment' => 'Silence',
        'info_overload' => 'Too much talk',
        'dead_player_chatter' => 'Dead player',
        'clear_info' => 'Clear info',
        'early_call' => 'Early call',
        'good_plan' => 'Good plan',
        'calm_reset' => 'Calm reset',
        'teamwork' => 'Teamwork',
        'clarity' => 'Clarity',
        'infoTiming' => 'Timing',
        'callAccuracy' => 'Call accuracy',
        'noise' => 'Noise',
        'leadership' => 'Leadership',
        _ => type,
      };
  static const forgetVoices = 'Forget voices';

  // Downloads
  static const downloads = 'Downloads';
  static const downloadsIntro =
      'Everything runs on this PC. These files download once, are checked against their published checksums, and nothing is uploaded.';
  static const pillDownload = 'Download AI models';
  static const pillSetUp = 'Set up AI features';
  static const pillAttention = 'Downloads need attention';
  static String pillProgress(int pct) => 'AI models $pct%';
  static String pillSettingUp(String message) => message;
  static String readyToast(String title) => '$title is ready.';
  static const downloadRecommended = 'Download recommended';
  static const download = 'Download';
  static const resume = 'Resume';
  static const pauseDownload = 'Pause';
  static const cancelDownload = 'Cancel';
  static const retryDownload = 'Retry';
  static const recommendedForThisPc = 'Recommended for this PC';
  static const otherDownloads = 'Other models';
  static const installed = 'Installed';
  static const queued = 'Queued';
  static const paused = 'Paused';
  static const waitingForNetwork = "Can't reach the server. Trying again soon.";
  static const notPublished = 'Not published yet';
  static const needsToken = 'Needs a Hugging Face token';
  static const notDownloaded = 'Not downloaded';
  static String sizeOf(String done, String total) => '$done of $total';
  static String speedEta(String speed, String eta) => '$speed, $eta left';
  static String filesOf(int done, int total) => '$done of $total files';
  static String gpuLine(String name, int gb) =>
      '$name, $gb GB. Picks suit GPUs with ${gb >= 6 ? '6 GB or more' : '3 to 6 GB'}.';
  static const noGpuLine =
      'No graphics chip was found. Transcription and the comms model run on the processor, which is slower.';
  static String graphicsLine(String name) =>
      '$name. The comms model runs on this chip. Transcription runs on the processor, with the small speech model.';
  static const setupNeeded =
      'The analysis engine needs uv and its Python packages first. They come from pinned sources and install into the sidecar folder.';
  static const storage = 'Storage';
  static String storageLine(String path, String free, String used) =>
      '$path. $free free. Pango uses $used.';
  static const changeFolder = 'Change folder';
  static const checkFiles = 'Check files';
  static String checkedFiles(int broken) => broken == 0
      ? 'Every file matches its checksum.'
      : '$broken ${broken == 1 ? 'download was' : 'downloads were'} damaged and will download again.';
  static const autoDownload = 'Download automatically';
  static const autoDownloadHint =
      'Resume and finish downloads when Icarus starts.';
  static const moveFailed = "The files couldn't be moved.";
  static const pauseBeforeMoving = 'Pause the downloads before moving them.';

  // Settings card
  static const pangoSettings = 'Match Review';
  static const commsModel = 'Comms analysis model';
  static const commsModelHint =
      'Qwen2.5 is the default (Apache-2.0). Llama is downloaded only if you pick it here.';
  static const qwen = 'Qwen2.5';
  static const llama = 'Llama 3.1';
  static const builtWithLlama = 'Built with Llama';
  static const llamaLicence = 'Llama 3.1 Community License';
  static const llamaLicenceUrl =
      'https://www.llama.com/llama3_1/license/';
  static const weakRound = 'Weak round score';
  static String weakRoundHint(int score) =>
      'Rounds scoring under $score are marked red on the comms dashboard. Amber runs 15 points above that.';
  static const openDownloads = 'Open downloads';

  static const videos = 'Videos';
  static const videoMissing = 'That video file is no longer where it was.';
  static const noCommsShort = 'No comms';
  static String vodRounds(int rounds) =>
      rounds == 1 ? '1 round' : '$rounds rounds';
  static String vodLines(int lines) => lines == 1 ? '1 line' : '$lines lines';
}
