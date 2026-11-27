// Icarus Pango addition — Apache-2.0
//
// Saves the snapshot pages into the local library with one page write, then
// the caller zips that strategy or opens it.

import 'package:icarus/providers/strategy_page.dart';
import 'package:icarus/strategy/local_library.dart';
import 'package:icarus/strategy/strategy_models.dart';

Future<StrategyData> saveRoundStrategy({
  required Future<StrategyData> Function() create,
  required List<StrategyPage> pages,
}) async {
  final blank = await create();
  final updated = blank.copyWith(pages: pages, lastEdited: DateTime.now());
  (await const LocalLibrary().changePages(updated)).orThrow();
  return updated;
}
