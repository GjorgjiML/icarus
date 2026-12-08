// Icarus Pango addition — Apache-2.0
//
// Keeps the Downloads pill and panel current. On launch it looks for uv and
// asks the sidecar what is installed; with automatic downloads on it then
// installs missing packages and queues the recommended models. The sidecar
// does the downloading in the background; this polls its status while
// anything is moving.

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:icarus/pango/assets/asset_status.dart';
import 'package:icarus/pango/assets/env_setup.dart';
import 'package:icarus/pango/assets/pango_settings.dart';
import 'package:icarus/pango/sidecar/sidecar_client.dart';
import 'package:icarus/pango/sidecar/sidecar_provider.dart';
import 'package:path/path.dart' as p;

enum AssetsPhase {
  /// Not checked yet.
  unknown,

  /// uv or the analysis packages are missing and nobody said yes yet.
  needsSetup,

  /// Fetching uv or running `uv sync`.
  settingUp,

  /// The sidecar runs; its status says what else is missing.
  ready,

  /// Setup failed; [AssetsState.error] says why.
  failed,
}

class AssetsState {
  const AssetsState({
    this.phase = AssetsPhase.unknown,
    this.status,
    this.settings = const PangoSettings(),
    this.setupMessage,
    this.setupProgress,
    this.error,
    this.justReady = const [],
  });

  final AssetsPhase phase;
  final AssetsStatus? status;
  final PangoSettings settings;
  final String? setupMessage;
  final double? setupProgress;
  final String? error;

  /// Titles that finished since the last status, for a toast.
  final List<String> justReady;

  bool get settingUp => phase == AssetsPhase.settingUp;
  bool get downloading => settingUp || (status?.busy.isNotEmpty ?? false);
  bool get needsAttention =>
      phase == AssetsPhase.failed || (status?.failed.isNotEmpty ?? false);
  bool get somethingMissing =>
      phase == AssetsPhase.needsSetup || (status?.missing.isNotEmpty ?? false);

  AssetsState copyWith({
    AssetsPhase? phase,
    AssetsStatus? status,
    PangoSettings? settings,
    String? setupMessage,
    double? setupProgress,
    String? error,
    List<String>? justReady,
    bool clearSetup = false,
    bool clearError = false,
  }) =>
      AssetsState(
        phase: phase ?? this.phase,
        status: status ?? this.status,
        settings: settings ?? this.settings,
        setupMessage: clearSetup ? null : setupMessage ?? this.setupMessage,
        setupProgress: clearSetup ? null : setupProgress ?? this.setupProgress,
        error: clearError ? null : error ?? this.error,
        justReady: justReady ?? const [],
      );
}

/// uv and the Python packages. Faked in tests.
abstract class PangoEnv {
  /// uv's path, or null when neither PATH nor Pango's copy has it.
  Future<String?> uv();
  Future<String> installUv(void Function(double pct) onProgress);
  Future<List<String>> wantedExtras();
  Future<void> sync(
      String uv, List<String> extras, void Function(String line) onLine);
}

class LocalPangoEnv implements PangoEnv {
  LocalPangoEnv(this._settings);

  final PangoSettings Function() _settings;
  Map<String, dynamic>? _manifest;

  Future<PinnedFile> _pin() async {
    _manifest ??= jsonDecode(await rootBundle.loadString('assets/manifest.json'))
        as Map<String, dynamic>;
    return uvPin(_manifest!);
  }

  EnvSetup _setup() {
    final dir = SidecarCommand.sidecarDir();
    if (dir == null) {
      throw const EnvSetupFailure('NO_SIDECAR', 'sidecar folder not found',
          "The analysis engine's folder wasn't found next to the app.");
    }
    return EnvSetup(sidecarDir: dir, storageRoot: _settings().storageRoot());
  }

  @override
  Future<String?> uv() async => _setup().findUv(await _pin());

  @override
  Future<String> installUv(void Function(double pct) onProgress) async =>
      _setup().installUv(await _pin(),
          onProgress: (done, total) => onProgress(total == 0 ? 0 : done / total));

  @override
  Future<List<String>> wantedExtras() async => extrasFor(
      nvidia: await hasNvidiaGpu(),
      vulkan: await hasVulkanLoader(),
      token: File(p.join(PangoSettings.localRoot(), 'hf_token')).existsSync());

  @override
  Future<void> sync(String uv, List<String> extras,
          void Function(String line) onLine) =>
      _setup().sync(uv, extras, onLine: onLine);
}

final pangoEnvProvider = Provider<PangoEnv>(
    (ref) => LocalPangoEnv(() => ref.read(assetsControllerProvider).settings));

final assetsControllerProvider =
    NotifierProvider<AssetsController, AssetsState>(AssetsController.new);

class AssetsController extends Notifier<AssetsState> {
  static const pollEvery = Duration(seconds: 1);
  static const launchDelay = Duration(seconds: 2);

  Timer? _poll;
  bool _panelOpen = false;
  bool _starting = false;

  @override
  AssetsState build() {
    ref.onDispose(() => _poll?.cancel());
    return AssetsState(settings: PangoSettings.load());
  }

  SidecarClient get _client => ref.read(sidecarClientProvider);
  PangoEnv get _env => ref.read(pangoEnvProvider);

  /// Called once after the first frame. With automatic downloads on, this
  /// is the installer's or the pill's yes being carried out.
  Future<void> startOnLaunch({Duration delay = launchDelay}) async {
    await Future<void>.delayed(delay);
    await _prepare(allowDownload: state.settings.autoDownload);
    if (state.phase == AssetsPhase.ready && state.settings.autoDownload) {
      await _queue(null);
    }
  }

  /// The pill's and panel's Download: from now on downloads also resume on
  /// launch, until the switch in Settings turns that off.
  Future<void> downloadRecommended() async {
    await _saveSettings(state.settings.copyWith(autoDownload: true));
    await _prepare(allowDownload: true);
    if (state.phase == AssetsPhase.ready) await _queue(null);
  }

  Future<void> download(String id) async {
    await _prepare(allowDownload: true);
    if (state.phase == AssetsPhase.ready) await _queue([id]);
  }

  Future<void> pause(String id) => _act('assets_pause', {'id': id});
  Future<void> resume(String id) => _act('assets_resume', {'id': id});
  Future<void> cancel(String id) => _act('assets_cancel', {'id': id});

  /// Re-hashes installed files; broken ones are downloaded again.
  Future<List<String>> repair() async {
    final result = await _client.call('assets_verify');
    _apply(result);
    final broken = [
      for (final r in result['results'] as List? ?? const [])
        if ((r as Map)['ok'] != true) '${r['id']}'
    ];
    if (broken.isNotEmpty) await _queue(broken);
    return broken;
  }

  Future<void> moveStorage(String path) async {
    final result = await _client.call('storage_move', {'path': path});
    state = state.copyWith(settings: PangoSettings.load());
    _apply(result);
  }

  Future<void> setAutoDownload(bool on) async {
    await _saveSettings(state.settings.copyWith(autoDownload: on));
    if (on) await downloadRecommended();
  }

  /// Llama is only downloaded once it is chosen here.
  Future<void> setLlmFamily(String family) async {
    await _saveSettings(state.settings.copyWith(llmFamily: family));
    if (state.phase != AssetsPhase.ready) return;
    await refresh();
    final llm = state.status?.missing.where((a) => a.kind == 'llm').toList();
    if (llm != null && llm.isNotEmpty) await _queue([for (final a in llm) a.id]);
  }

  Future<void> setWeakRoundScore(int score) =>
      _saveSettings(state.settings.copyWith(weakRoundScore: score));

  /// The panel keeps the status fresh while it is open.
  void panelOpened() {
    _panelOpen = true;
    unawaited(refresh());
    _schedule();
  }

  void panelClosed() {
    _panelOpen = false;
    _schedule();
  }

  Future<void> refresh() async {
    if (state.phase != AssetsPhase.ready) return;
    try {
      _apply(await _client.call('assets_status'));
    } on SidecarFailure catch (e) {
      state = state.copyWith(error: e.userMessage);
    }
  }

  Future<void> _prepare({required bool allowDownload}) async {
    if (_starting || state.settingUp) return;
    _starting = true;
    try {
      var uv = await _env.uv();
      if (uv == null) {
        if (!allowDownload) {
          state = state.copyWith(phase: AssetsPhase.needsSetup);
          return;
        }
        state = state.copyWith(
            phase: AssetsPhase.settingUp,
            setupMessage: 'Downloading uv',
            setupProgress: 0,
            clearError: true);
        uv = await _env.installUv((pct) =>
            state = state.copyWith(setupMessage: 'Downloading uv', setupProgress: pct));
      }
      final engine = await _client.call('engine_status');
      final missing = missingExtras(await _env.wantedExtras(), engine);
      if (missing.isNotEmpty) {
        if (!allowDownload) {
          state = state.copyWith(phase: AssetsPhase.needsSetup);
          return;
        }
        state = state.copyWith(
            phase: AssetsPhase.settingUp,
            setupMessage: 'Installing the analysis engine',
            clearError: true);
        await _env.sync(uv, await _env.wantedExtras(), (line) {
          state = state.copyWith(setupMessage: line.trim());
        });
      }
      state = state.copyWith(phase: AssetsPhase.ready, clearSetup: true);
      await refresh();
    } on EnvSetupFailure catch (e) {
      state = state.copyWith(
          phase: AssetsPhase.failed, error: e.userMessage, clearSetup: true);
    } on SidecarFailure catch (e) {
      state = state.copyWith(
          phase: AssetsPhase.failed, error: e.userMessage, clearSetup: true);
    } finally {
      _starting = false;
    }
  }

  Future<void> _queue(List<String>? ids) =>
      _act('assets_download', {if (ids != null) 'ids': ids});

  Future<void> _act(String method, Map<String, dynamic> params) async {
    try {
      _apply(await _client.call(method, params));
    } on SidecarFailure catch (e) {
      state = state.copyWith(error: e.userMessage);
    }
  }

  void _apply(Map<String, dynamic> json) {
    final next = AssetsStatus.fromJson(json);
    final before = state.status;
    final ready = before == null
        ? const <String>[]
        : [
            for (final a in next.assets)
              if (a.installed && before.byId(a.id)?.state.busy == true) a.title
          ];
    state = state.copyWith(status: next, justReady: ready, clearError: true);
    _schedule();
  }

  Future<void> _saveSettings(PangoSettings settings) async {
    await settings.save();
    state = state.copyWith(settings: settings);
  }

  void _schedule() {
    final wanted = _panelOpen || (state.status?.active ?? false);
    if (!wanted) {
      _poll?.cancel();
      _poll = null;
      return;
    }
    _poll ??= Timer.periodic(pollEvery, (_) => unawaited(refresh()));
  }
}
