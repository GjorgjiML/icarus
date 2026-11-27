// Icarus Pango addition — Apache-2.0
//
// Real HTTP against a loopback server. Kept apart from widget tests, whose
// binding answers every request with HTTP 400.

import 'dart:convert';
import 'dart:io';

import 'package:archive/archive.dart';
import 'package:crypto/crypto.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/pango/assets/env_setup.dart';
import 'package:path/path.dart' as p;

void main() {
  late HttpServer server;
  late Directory dir;
  final body = List<int>.generate(300000, (i) => i % 251);
  final ranges = <String?>[];
  var honourRange = true;
  var status = 200;

  setUp(() async {
    dir = Directory.systemTemp.createTempSync('pango-dl');
    ranges.clear();
    honourRange = true;
    status = 200;
    server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    server.listen((req) async {
      final range = req.headers.value(HttpHeaders.rangeHeader);
      ranges.add(range);
      if (status != 200) {
        req.response.statusCode = status;
        await req.response.close();
        return;
      }
      var start = 0;
      if (range != null && honourRange) {
        start = int.parse(range.substring(6, range.length - 1));
        req.response.statusCode = 206;
      }
      req.response.contentLength = body.length - start;
      req.response.add(body.sublist(start));
      await req.response.close();
    });
  });
  tearDown(() async {
    await server.close(force: true);
    dir.deleteSync(recursive: true);
  });

  PinnedFile pin({String? sha}) => PinnedFile('f.bin', 'http://127.0.0.1:${server.port}/f.bin',
      body.length, sha ?? sha256.convert(body).toString());

  test('resumes a partial file with Range and checks the hash', () async {
    final target = File(p.join(dir.path, 'f.bin'));
    File('${target.path}.part').writeAsBytesSync(body.sublist(0, 1000));
    await downloadPinned(pin(), target);
    expect(target.readAsBytesSync(), body);
    expect(ranges, ['bytes=1000-']);
    expect(File('${target.path}.part').existsSync(), isFalse);
  });

  test('starts over when the server ignores Range', () async {
    honourRange = false;
    final target = File(p.join(dir.path, 'f.bin'));
    File('${target.path}.part').writeAsBytesSync(List.filled(500, 7));
    await downloadPinned(pin(), target);
    expect(target.readAsBytesSync(), body);
  });

  test('deletes a file that fails its checksum', () async {
    final target = File(p.join(dir.path, 'f.bin'));
    await expectLater(downloadPinned(pin(sha: '0' * 64), target),
        throwsA(isA<EnvSetupFailure>().having((e) => e.code, 'code', 'CHECK_FAILED')));
    expect(target.existsSync(), isFalse);
    expect(File('${target.path}.part').existsSync(), isFalse);
  });

  test('a refusal fails at once, a server error retries with backoff', () async {
    final target = File(p.join(dir.path, 'f.bin'));
    final waits = <Duration>[];
    status = 404;
    await expectLater(downloadPinned(pin(), target, wait: (d) async => waits.add(d)),
        throwsA(isA<EnvSetupFailure>().having((e) => e.code, 'code', 'REFUSED')));
    expect(waits, isEmpty);
    status = 503;
    await expectLater(downloadPinned(pin(), target, wait: (d) async => waits.add(d)),
        throwsA(isA<EnvSetupFailure>().having((e) => e.code, 'code', 'OFFLINE')));
    expect(waits, hasLength(3));
  });

  test('installs uv from its pinned zip when PATH has none', () async {
    final zip = ZipEncoder().encode(Archive()
      ..addFile(ArchiveFile.bytes('uv.exe', utf8.encode('uv')))
      ..addFile(ArchiveFile.bytes('uvx.exe', utf8.encode('uvx')))
      ..addFile(ArchiveFile.bytes('uvw.exe', utf8.encode('no'))));
    final zipServer = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    zipServer.listen((req) async {
      req.response.add(zip);
      await req.response.close();
    });
    final uvPin = PinnedFile('uv.zip', 'http://127.0.0.1:${zipServer.port}/uv.zip', zip.length,
        sha256.convert(zip).toString());
    final setup = EnvSetup(sidecarDir: dir.path, storageRoot: dir.path, environment: {'PATH': ''});
    expect(setup.findUv(uvPin), isNull);
    final uv = await setup.installUv(uvPin);
    await zipServer.close(force: true);
    expect(setup.findUv(uvPin), uv);
    if (Platform.isWindows) {
      final names =
          Directory(setup.managedUvDir).listSync().map((f) => p.basename(f.path)).toSet();
      expect(names, {'uv.exe', 'uvx.exe', '.verified'});
    }
  });

  test('sync runs uv with the extras and reports a failure with its last lines', () async {
    final setup = EnvSetup(sidecarDir: dir.path, storageRoot: dir.path);
    final seen = <List<String>>[];
    Future<Process> start(String exe, List<String> args, {String? workingDirectory}) async {
      seen.add([exe, ...args]);
      return Process.start(Platform.isWindows ? 'cmd' : 'sh',
          Platform.isWindows ? ['/c', 'echo resolving&& exit 1'] : ['-c', 'echo resolving; exit 1']);
    }

    await expectLater(setup.sync('uv', ['asr', 'llm'], start: start),
        throwsA(isA<EnvSetupFailure>().having((e) => e.message, 'message', contains('resolving'))));
    expect(seen.single, ['uv', 'sync', '--frozen', '--inexact', '--extra', 'asr', '--extra', 'llm']);
  });
}
