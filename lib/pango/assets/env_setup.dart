// Icarus Pango addition — Apache-2.0
//
// Before the sidecar can run it needs uv and its Python packages. uv comes
// from PATH, or from the pinned zip in assets/manifest.json when PATH has
// none. The packages come from sidecar/uv.lock through `uv sync --frozen
// --inexact` with the extras this PC can use, so nothing already installed
// is removed. Everything after that is the sidecar's asset manager.

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:archive/archive.dart';
import 'package:crypto/crypto.dart';
import 'package:path/path.dart' as p;

class EnvSetupFailure implements Exception {
  const EnvSetupFailure(this.code, this.message, this.userMessage);

  final String code;
  final String message;
  final String userMessage;

  @override
  String toString() => 'EnvSetupFailure($code: $message)';
}

class PinnedFile {
  const PinnedFile(this.name, this.url, this.size, this.sha256);

  factory PinnedFile.fromJson(Map<String, dynamic> json) => PinnedFile(
      '${json['name']}',
      '${json['url']}',
      (json['size'] as num).toInt(),
      '${json['sha256']}');

  final String name;
  final String url;
  final int size;
  final String sha256;
}

/// The uv entry of assets/manifest.json.
PinnedFile uvPin(Map<String, dynamic> manifest) {
  final uv = (manifest['assets'] as List)
      .cast<Map<String, dynamic>>()
      .firstWhere((a) => a['id'] == 'uv');
  return PinnedFile.fromJson(
      ((uv['files'] as List).first as Map).cast<String, dynamic>());
}

/// The extras `uv sync` installs: transcription always, CUDA builds with an
/// NVIDIA GPU, the CPU LLM build without one, speaker labels with a token.
List<String> extrasFor({
  required bool nvidia,
  required bool vulkan,
  required bool token,
}) =>
    [
      'asr',
      if (nvidia) 'gpu',
      nvidia
          ? 'llm'
          : vulkan
              ? 'llm-vulkan'
              : 'llm-cpu',
      if (token) 'diarize',
    ];

/// The extras in [wanted] that `engine_status` says are not installed.
/// A processor build of the comms engine does not count as the Vulkan build.
List<String> missingExtras(List<String> wanted, Map<String, dynamic> engine) =>
    wanted.where((e) => !_extraInstalled(e, engine)).toList();

bool _extraInstalled(String extra, Map<String, dynamic> engine) {
  final backend = '${engine['llmBackend'] ?? ''}';
  final llm = engine['llm'] == true;
  return switch (extra) {
    'llm' => llm && backend != 'vulkan' && backend != 'cpu',
    'llm-cpu' => llm && backend != 'vulkan',
    'llm-vulkan' => llm && backend == 'vulkan',
    _ => engine[extra] == true,
  };
}

const _backoff = [Duration(seconds: 2), Duration(seconds: 5), Duration(seconds: 15)];

/// Downloads [spec] to [target], resuming a `.part` file with Range, and
/// renames it only after the size and SHA-256 match.
Future<File> downloadPinned(
  PinnedFile spec,
  File target, {
  HttpClient Function()? client,
  void Function(int done, int total)? onProgress,
  Future<void> Function(Duration)? wait,
}) async {
  final part = File('${target.path}.part');
  await target.parent.create(recursive: true);
  for (var attempt = 0;; attempt++) {
    try {
      await _stream(spec, part, client ?? HttpClient.new, onProgress);
      break;
    } on IOException catch (e) {
      if (attempt >= _backoff.length) {
        throw EnvSetupFailure('OFFLINE', '$e',
            "Can't reach the download server. Check the connection and try again.");
      }
      await (wait ?? Future<void>.delayed)(_backoff[attempt]);
    }
  }
  final size = await part.length();
  final digest = await sha256.bind(part.openRead()).first;
  if (size != spec.size || digest.toString() != spec.sha256) {
    await part.delete();
    throw EnvSetupFailure('CHECK_FAILED', '${spec.name}: size $size or SHA-256 mismatch',
        "The download didn't match its checksum, so it was deleted.");
  }
  return part.rename(target.path);
}

Future<void> _stream(PinnedFile spec, File part, HttpClient Function() client,
    void Function(int, int)? onProgress) async {
  var start = part.existsSync() ? part.lengthSync() : 0;
  if (start > spec.size) {
    part.deleteSync();
    start = 0;
  }
  if (start == spec.size) return;
  final http = client();
  try {
    final request = await http.getUrl(Uri.parse(spec.url));
    request.headers.set(HttpHeaders.userAgentHeader, 'icarus-pango (local setup)');
    if (start > 0) request.headers.set(HttpHeaders.rangeHeader, 'bytes=$start-');
    final response = await request.close();
    final code = response.statusCode;
    if (code != 200 && code != 206) {
      await response.drain<void>();
      if (code >= 400 && code < 500) {
        throw EnvSetupFailure('REFUSED', 'HTTP $code for ${spec.name}',
            'The server refused the download (HTTP $code). Update Pango.');
      }
      throw HttpException('HTTP $code for ${spec.name}');
    }
    final append = start > 0 && response.statusCode == 206;
    var done = append ? start : 0;
    final sink = part.openWrite(mode: append ? FileMode.append : FileMode.write);
    try {
      await for (final chunk in response) {
        sink.add(chunk);
        done += chunk.length;
        onProgress?.call(done, spec.size);
      }
    } finally {
      await sink.close();
    }
  } finally {
    http.close(force: true);
  }
}

class EnvSetup {
  EnvSetup({
    required this.sidecarDir,
    required this.storageRoot,
    Map<String, String>? environment,
  }) : _env = environment ?? Platform.environment;

  final String sidecarDir;
  final String storageRoot;
  final Map<String, String> _env;

  static String get _exe => Platform.isWindows ? '.exe' : '';

  String get managedUvDir => p.join(storageRoot, 'tools', 'uv');
  String get managedUv => p.join(managedUvDir, 'uv$_exe');

  String? uvOnPath() {
    final separator = Platform.isWindows ? ';' : ':';
    for (final dir in (_env['PATH'] ?? '').split(separator)) {
      if (dir.isEmpty) continue;
      final candidate = File(p.join(dir, 'uv$_exe'));
      if (candidate.existsSync()) return candidate.path;
    }
    return null;
  }

  /// uv on PATH, else the copy Pango installed if it matches [pin].
  String? findUv(PinnedFile pin) {
    final onPath = uvOnPath();
    if (onPath != null) return onPath;
    final stamp = File(p.join(managedUvDir, '.verified'));
    if (File(managedUv).existsSync() &&
        stamp.existsSync() &&
        stamp.readAsStringSync().trim() == pin.sha256) {
      return managedUv;
    }
    return null;
  }

  Future<String> installUv(PinnedFile pin,
      {void Function(int done, int total)? onProgress,
      HttpClient Function()? client}) async {
    final download = Directory(p.join(managedUvDir, '_download'));
    final zip = await downloadPinned(pin, File(p.join(download.path, pin.name)),
        onProgress: onProgress, client: client);
    final archive = ZipDecoder().decodeBytes(await zip.readAsBytes());
    for (final entry in archive.files) {
      final base = p.basename(entry.name);
      final keep = base == 'uv$_exe' ||
          base == 'uvx$_exe' ||
          base.toUpperCase().startsWith('LICENSE');
      if (!entry.isFile || !keep) continue;
      await File(p.join(managedUvDir, base))
          .writeAsBytes(entry.content as List<int>);
    }
    await File(p.join(managedUvDir, '.verified')).writeAsString(pin.sha256);
    await download.delete(recursive: true);
    return managedUv;
  }

  /// `uv sync --frozen --inexact --extra ...`, reporting uv's lines.
  Future<void> sync(String uv, List<String> extras,
      {void Function(String line)? onLine,
      Future<Process> Function(String, List<String>, {String? workingDirectory})?
          start}) async {
    final args = [
      'sync',
      '--frozen',
      '--inexact',
      for (final e in extras) ...['--extra', e],
    ];
    final process = await (start ?? _start)(uv, args, workingDirectory: sidecarDir);
    final tail = <String>[];
    void take(String line) {
      tail.add(line);
      if (tail.length > 20) tail.removeAt(0);
      onLine?.call(line);
    }

    final done = [
      process.stdout.transform(utf8.decoder).transform(const LineSplitter()).forEach(take),
      process.stderr.transform(utf8.decoder).transform(const LineSplitter()).forEach(take),
    ];
    final code = await process.exitCode;
    await Future.wait(done);
    if (code != 0) {
      throw EnvSetupFailure('ENV_SYNC_FAILED', tail.join('\n'),
          "The analysis engine's packages couldn't be installed.");
    }
  }

  static Future<Process> _start(String exe, List<String> args,
          {String? workingDirectory}) =>
      Process.start(exe, args, workingDirectory: workingDirectory);
}

/// True when `nvidia-smi` lists a GPU.
Future<bool> hasNvidiaGpu() async {
  try {
    final result = await Process.run('nvidia-smi', ['-L']);
    return result.exitCode == 0 && '${result.stdout}'.contains('GPU');
  } on ProcessException {
    return false;
  }
}

/// True when the graphics driver installed a Vulkan loader. Ryzen laptops ship one.
Future<bool> hasVulkanLoader() async {
  if (!Platform.isWindows) return false;
  final root = Platform.environment['SystemRoot'];
  if (root == null || root.isEmpty) return false;
  return File(p.join(root, 'System32', 'vulkan-1.dll')).existsSync();
}
