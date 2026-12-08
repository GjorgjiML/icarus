// Icarus Pango addition — Apache-2.0
//
// What the sidecar's `assets_status` reports: every download in
// assets/manifest.json with its state, and this PC's GPU tier and disk.

enum AssetState {
  installed,
  queued,
  downloading,
  paused,
  waiting,
  failed,
  idle,
  unavailable,
  needsToken;

  static AssetState parse(String? value) => switch (value) {
        'installed' => installed,
        'queued' => queued,
        'downloading' => downloading,
        'paused' => paused,
        'waiting' => waiting,
        'failed' => failed,
        'unavailable' => unavailable,
        'needs_token' => needsToken,
        _ => idle,
      };

  bool get busy => this == queued || this == downloading || this == waiting;
}

class AssetError {
  const AssetError(this.code, this.message, this.userMessage);

  final String code;
  final String message;
  final String userMessage;
}

class AssetRow {
  const AssetRow({
    required this.id,
    required this.title,
    required this.kind,
    required this.state,
    this.family,
    this.licence = '',
    this.bytes = 0,
    this.doneBytes = 0,
    this.onDiskBytes = 0,
    this.speed = 0,
    this.etaS,
    this.filesDone = 0,
    this.filesTotal = 0,
    this.recommended = false,
    this.downloadable = true,
    this.note,
    this.error,
    this.path = '',
    this.priority = 0,
  });

  factory AssetRow.fromJson(Map<String, dynamic> json) {
    final error = (json['error'] as Map?)?.cast<String, dynamic>();
    return AssetRow(
      id: '${json['id']}',
      title: '${json['title']}',
      kind: '${json['kind']}',
      family: json['family'] as String?,
      licence: '${json['licence'] ?? ''}',
      state: AssetState.parse(json['state'] as String?),
      bytes: (json['bytes'] as num?)?.toInt() ?? 0,
      doneBytes: (json['doneBytes'] as num?)?.toInt() ?? 0,
      onDiskBytes: (json['onDiskBytes'] as num?)?.toInt() ?? 0,
      speed: (json['speed'] as num?)?.toDouble() ?? 0,
      etaS: (json['etaS'] as num?)?.toInt(),
      filesDone: (json['filesDone'] as num?)?.toInt() ?? 0,
      filesTotal: (json['filesTotal'] as num?)?.toInt() ?? 0,
      recommended: json['recommended'] == true,
      downloadable: json['downloadable'] != false,
      note: json['note'] as String?,
      error: error == null
          ? null
          : AssetError('${error['code']}', '${error['message']}',
              '${error['userMessage'] ?? error['message']}'),
      path: '${json['path'] ?? ''}',
      priority: (json['priority'] as num?)?.toInt() ?? 0,
    );
  }

  final String id;
  final String title;
  final String kind;
  final String? family;
  final String licence;
  final AssetState state;
  final int bytes;
  final int doneBytes;
  final int onDiskBytes;
  final double speed;
  final int? etaS;
  final int filesDone;
  final int filesTotal;
  final bool recommended;
  final bool downloadable;
  final String? note;
  final AssetError? error;
  final String path;
  final int priority;

  bool get installed => state == AssetState.installed;

  /// 0 to 1. Game assets count files, since their size isn't known ahead.
  double get progress {
    if (installed) return 1;
    if (kind == 'game-assets') {
      return filesTotal == 0 ? 0 : filesDone / filesTotal;
    }
    return bytes == 0 ? 0 : (doneBytes / bytes).clamp(0, 1).toDouble();
  }
}

class AssetsStatus {
  const AssetsStatus({
    required this.assets,
    this.tier = 'low',
    this.gpuName,
    this.gpuTotalMb,
    this.backend = 'cpu',
    this.storage = '',
    this.freeDiskBytes = 0,
    this.storageBytes = 0,
    this.active = false,
  });

  factory AssetsStatus.fromJson(Map<String, dynamic> json) {
    final hardware = (json['hardware'] as Map?)?.cast<String, dynamic>() ?? {};
    final gpu = (hardware['gpu'] as Map?)?.cast<String, dynamic>();
    return AssetsStatus(
      assets: [
        for (final a in json['assets'] as List? ?? const [])
          AssetRow.fromJson((a as Map).cast<String, dynamic>())
      ],
      tier: '${hardware['tier'] ?? 'low'}',
      gpuName: gpu?['name'] as String?,
      gpuTotalMb: (gpu?['total_mb'] as num?)?.toInt(),
      backend: '${hardware['backend'] ?? (gpu == null ? 'cpu' : 'nvidia')}',
      storage: '${hardware['storage'] ?? ''}',
      freeDiskBytes: (hardware['freeDiskBytes'] as num?)?.toInt() ?? 0,
      storageBytes: (json['storageBytes'] as num?)?.toInt() ?? 0,
      active: json['active'] == true,
    );
  }

  final List<AssetRow> assets;
  final String tier;
  final String? gpuName;
  final int? gpuTotalMb;

  /// `nvidia`, `vulkan` or `cpu`.
  final String backend;
  final String storage;
  final int freeDiskBytes;
  final int storageBytes;
  final bool active;

  List<AssetRow> get recommended =>
      assets.where((a) => a.recommended).toList();

  /// Recommended downloads that are not on disk and can be fetched.
  List<AssetRow> get missing => recommended
      .where((a) => !a.installed && a.downloadable && a.state != AssetState.unavailable)
      .toList();

  List<AssetRow> get busy => assets.where((a) => a.state.busy).toList();

  List<AssetRow> get failed =>
      assets.where((a) => a.state == AssetState.failed).toList();

  /// Bytes done over bytes wanted, across what is downloading or queued.
  double get progress {
    final rows = busy.where((a) => a.kind != 'game-assets').toList();
    final total = rows.fold<int>(0, (s, a) => s + a.bytes);
    if (total == 0) return 0;
    return rows.fold<int>(0, (s, a) => s + a.doneBytes) / total;
  }

  AssetRow? byId(String id) => assets.where((a) => a.id == id).firstOrNull;
}
