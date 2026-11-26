// Icarus Pango addition — Apache-2.0

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:icarus/pango/sidecar/sidecar_client.dart';

/// The one sidecar process the app talks to. It starts on the first request
/// and is killed with the provider container.
final sidecarClientProvider = Provider<SidecarClient>((ref) {
  final client = SidecarClient(SidecarCommand.resolve());
  ref.onDispose(client.dispose);
  return client;
});
