// Icarus Pango addition — Apache-2.0

import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:icarus/pango/comms/comms_focus.dart';

List<String> _labels(String text, FocusKind kind) {
  final hits = countFocus(
    [
      FocusLineIn(
        id: 's',
        text: text,
        round: 0,
        speaker: 'Speaker 1',
        vodStartMs: 10,
      ),
    ],
    FocusLexicon.forMap('haven'),
  );
  return [for (final hit in hits) if (hit.kind == kind) hit.label];
}

void main() {
  test('the vocab lists Jett, Haven and the Killjoy alias', () {
    final vocab = FocusVocab.parse(
        File('sidecar/vocab/valorant.yaml').readAsStringSync());
    expect(vocab.agents['Jett'], contains('Updraft'));
    expect(vocab.maps['Haven'], contains('C Long'));
    expect(vocab.aliases['Killjoy'], contains('kj'));
  });

  test('an agent, a place and an ability on one line', () {
    const text = 'Jett heaven, smoke A main.';
    expect(_labels(text, FocusKind.position), ['Heaven', 'A Main']);
    expect(_labels(text, FocusKind.ability), ['Smoke']);
    expect(_labels(text, FocusKind.agent), ['Jett at Heaven']);
    expect(_labels(text, FocusKind.play), isEmpty);
  });

  test('a play call is not also a spotted site', () {
    expect(_labels("Let's play A.", FocusKind.play), ["Let's Play A"]);
    expect(_labels("Let's play A.", FocusKind.position), isEmpty);
    expect(_labels("Let's play A.", FocusKind.agent), isEmpty);
  });

  test('a counted site call', () {
    expect(_labels('2 A, 2 A.', FocusKind.position), ['A', 'A']);
    expect(_labels('2 A, 2 A.', FocusKind.play), isEmpty);
  });

  test('a quiet line counts nothing', () {
    const text = 'yeah nothing here';
    expect(_labels(text, FocusKind.position), isEmpty);
    expect(_labels(text, FocusKind.ability), isEmpty);
    expect(_labels(text, FocusKind.play), isEmpty);
    expect(_labels(text, FocusKind.agent), isEmpty);
  });

  test('nade, mid and default', () {
    const text = 'Raze nade mid, then default.';
    expect(_labels(text, FocusKind.position), ['Mid']);
    expect(_labels(text, FocusKind.ability), ['Nade']);
    expect(_labels(text, FocusKind.agent), ['Raze at Mid']);
    expect(_labels(text, FocusKind.play), ['Default']);
  });

  test('an official ability name', () {
    expect(_labels('Updraft out.', FocusKind.ability), ['Updraft']);
    expect(_labels('turret down', FocusKind.ability), ['Turret']);
  });

  test('the longer ability name wins', () {
    const text = 'Sky smoke B site';
    expect(_labels(text, FocusKind.ability), ['Sky Smoke']);
    expect(_labels(text, FocusKind.position), ['B Site']);
  });

  test('an alias with a callout', () {
    const text = 'KJ on C long';
    expect(_labels(text, FocusKind.position), ['C Long']);
    expect(_labels(text, FocusKind.agent), ['Killjoy at C Long']);
  });

  test('hit a shot is not a plan', () {
    expect(_labels('hit a shot', FocusKind.play), isEmpty);
    expect(_labels('hit B', FocusKind.play), ['Hit B']);
  });

  test('plain English is not a site', () {
    expect(_labels('in a second', FocusKind.position), isEmpty);
  });

  test('the round score fills and then stops rising', () {
    expect(rateCounts(positions: 0, abilities: 0, plays: 0, agents: 0).score, 0);
    expect(rateCounts(positions: 0, abilities: 0, plays: 1, agents: 0).score, 28);
    expect(rateCounts(positions: 2, abilities: 0, plays: 0, agents: 0).score, 14);
    final full = rateCounts(positions: 5, abilities: 2, plays: 2, agents: 2);
    expect(full.plan, 40);
    expect(full.places, 30);
    expect(full.agents, 15);
    expect(full.abilities, 15);
    expect(full.score, 100);
    expect(rateCounts(positions: 20, abilities: 10, plays: 9, agents: 6).score, 100);
    expect(rateCounts(positions: 1, abilities: 1, plays: 1, agents: 1).score, 52);
  });

  test('a path is a play call', () {
    expect(_labels('End goal might be B to A.', FocusKind.play), ['B to A']);
    expect(_labels('End goal might be B to A.', FocusKind.position), isEmpty);
  });
}
