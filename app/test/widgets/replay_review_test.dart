import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/api/lab/fabricated_replay_api.dart';
import 'package:noam_app/core/api/lab/lab_models.dart';
import 'package:noam_app/core/api/lab/replay_models.dart';
import 'package:noam_app/features/blind_replay/presentation/intraday_chart.dart';
import 'package:noam_app/features/laboratory/domain/resistance.dart';
import 'package:noam_app/features/laboratory/presentation/resistance_chart.dart';
import 'package:noam_app/features/laboratory/presentation/setup_chart.dart';

import '../helpers/mouse.dart';
import '../helpers/pump_app.dart';

void main() {
  const context = FabricatedReplayApi.contextSessions;

  testWidgets('lists the replays and opens one at its start', (tester) async {
    await pumpApp(tester, location: '/labo/rejeu');
    expect(find.text('6 titres à rejouer'), findsOneWidget);
    expect(find.textContaining('À commencer · 0/40 séances'), findsNWidgets(6));
    await tester.tap(find.text('ZQAK'));
    await tester.pumpAndSettle();
    expect(find.textContaining('séance 0/40'), findsOneWidget);
    expect(tester.widget<ResistanceChart>(find.byType(ResistanceChart)).bars, hasLength(context));
  });

  testWidgets('→ reveals one session at a time, nothing more ever reaches the chart', (
    tester,
  ) async {
    final api = FixtureNoamApi();
    final id = (await api.replay.listReplays()).first.id;
    await pumpApp(tester, api: api, location: '/labo/rejeu?id=$id');
    for (var i = 1; i <= 3; i++) {
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
      await tester.pumpAndSettle();
      final chart = tester.widget<ResistanceChart>(find.byType(ResistanceChart));
      final served = await api.replay.getReplay(id);
      expect(served.revealed, i);
      expect(chart.bars, hasLength(context + i));
      expect(chart.bars.last.bar.time, served.current);
      expect(find.textContaining('séance $i/40'), findsOneWidget);
    }
    // The zoom keeps the last sessions up to the current one, never beyond.
    await tester.sendKeyEvent(LogicalKeyboardKey.keyZ);
    await tester.pumpAndSettle();
    final zoomed = tester.widget<ResistanceChart>(find.byType(ResistanceChart));
    expect(zoomed.zoomed, isTrue);
    expect(zoomed.bars, hasLength(context + 3));
  });

  testWidgets('a ready setup with its line, then the next session in 5 minutes and an entry', (
    tester,
  ) async {
    final api = FixtureNoamApi();
    final id = (await api.replay.listReplays()).first.id;
    await pumpApp(tester, api: api, location: '/labo/rejeu?id=$id');
    for (var i = 0; i < 4; i++) {
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
      await tester.pumpAndSettle();
    }

    // C, then a click: the consolidation starts on the candle clicked.
    await tester.sendKeyEvent(LogicalKeyboardKey.keyC);
    await tester.pumpAndSettle();
    expect(find.byType(ResistanceChart), findsNothing);
    final picking = tester.getRect(find.text('Cliquez la bougie où la consolidation commence.'));
    await tester.tapAt(Offset(picking.left + 400, picking.top - 200));
    await tester.pumpAndSettle();
    final start = (await api.replay.getReplay(id)).marks.single;
    expect(start.kind, ReplayMarkKind.consolidationStart);
    expect(start.position, 4);

    // S: the setup is ready, a judgment without line. T, then two clicks: the resistance, which
    // arms an alert.
    await tester.sendKeyEvent(LogicalKeyboardKey.keyS);
    await tester.pumpAndSettle();
    await tester.sendKeyEvent(LogicalKeyboardKey.keyT);
    await tester.pumpAndSettle();
    // High on the chart, without the magnet: the next session does not reach it in its first
    // candles.
    await tester.tap(find.text('Aimanter sur les corps'));
    await tester.pumpAndSettle();
    final area = tester.getRect(find.byType(ResistanceChart));
    await tester.tapAt(Offset(area.left + area.width * 0.55, area.top + 12));
    await tester.pumpAndSettle();
    await tester.tapAt(Offset(area.left + area.width * 0.78, area.top + 12));
    await tester.pumpAndSettle();
    var served = await api.replay.getReplay(id);
    final setup = served.marks.singleWhere((m) => m.kind == ReplayMarkKind.setupReady);
    expect(setup.line, isNull);
    final line = served.resistance!;
    expect(line.line, isNotNull);
    expect(line.session, served.current);
    expect(served.alerts.single.markId, line.id);
    expect(find.textContaining('Alerte armée : → ouvre la séance suivante'), findsOneWidget);
    expect(find.textContaining('Alerte armée : résistance à'), findsOneWidget);

    // → opens the next session in 5 minutes, without its daily candle.
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
    await tester.pumpAndSettle();
    expect(find.byType(IntradayChart), findsOneWidget);
    expect(find.textContaining('0/78 bougies'), findsOneWidget);
    for (var k = 1; k <= 4; k++) {
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
      await tester.pumpAndSettle();
      expect(tester.widget<IntradayChart>(find.byType(IntradayChart)).bars, hasLength(k));
    }
    expect(find.textContaining('dernière à 09:45'), findsOneWidget);
    served = await api.replay.getReplay(id);
    expect(served.revealed, 4, reason: 'the daily candle of the session stays hidden');

    // E, a click on the third candle: entry there, stop at the low of the day so far.
    await tester.sendKeyEvent(LogicalKeyboardKey.keyE);
    await tester.pumpAndSettle();
    final chart = tester.getRect(find.byType(IntradayChart));
    final scale = IntradayScale(served.intraday!.bars, 78, chart.size);
    await tester.tapAt(chart.topLeft + Offset(scale.x(2), chart.height / 3));
    await tester.pumpAndSettle();
    final bars = served.intraday!.bars;
    final low = [bars[0].low, bars[1].low, bars[2].low].reduce((a, b) => a < b ? a : b);
    expect(find.textContaining('Entrée sur la bougie de 09:40'), findsOneWidget);
    expect(find.textContaining('(${low.toStringAsFixed(2).replaceAll('.', ',')})'), findsOneWidget);
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pumpAndSettle();
    served = await api.replay.getReplay(id);
    final decision = served.intraday!.decision!;
    expect(decision.kind, DecisionKind.entry);
    expect(decision.time, bars[2].time);
    expect(decision.stop, low);
    expect(decision.revealed, 4);
    expect(decision.price, inInclusiveRange(bars[2].low, bars[2].high));

    // → closes the session: its daily candle, never its next 5-minute candles.
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
    await tester.pumpAndSettle();
    expect(find.byType(IntradayChart), findsNothing);
    expect(find.textContaining('séance 5/40'), findsOneWidget);
    expect(
      tester.widget<ResistanceChart>(find.byType(ResistanceChart)).bars,
      hasLength(context + 5),
    );
  });

  testWidgets('with a mouse: a click out of the drawing mode says how, then two clicks draw', (
    tester,
  ) async {
    final api = FixtureNoamApi();
    final id = (await api.replay.listReplays()).first.id;
    await pumpApp(tester, api: api, location: '/labo/rejeu?id=$id');
    var area = tester.getRect(find.byType(ResistanceChart));
    await mouseClick(tester, Offset(area.left + area.width * 0.5, area.top + 150));
    expect(find.textContaining('Pour tracer : cliquez « Tracer la résistance »'), findsOneWidget);
    expect((await api.replay.getReplay(id)).marks, isEmpty);

    await tester.tap(find.text('Tracer la résistance'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Pour tracer :'), findsNothing);
    area = tester.getRect(find.byType(ResistanceChart));
    await mouseClick(tester, Offset(area.left + area.width * 0.5, area.top + 150));
    expect(find.textContaining('cliquez le second point'), findsOneWidget);
    await mouseClick(tester, Offset(area.left + area.width * 0.7, area.top + 150));
    final mark = (await api.replay.getReplay(id)).marks.single;
    expect(mark.kind, ReplayMarkKind.resistance);
    expect(mark.line, isNotNull);
  });

  testWidgets('without the magnet, the line of the setup is drawn freely', (tester) async {
    final api = FixtureNoamApi();
    final id = (await api.replay.listReplays()).first.id;
    await pumpApp(tester, api: api, location: '/labo/rejeu?id=$id');
    for (var i = 0; i < 3; i++) {
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
      await tester.pumpAndSettle();
    }
    await tester.tap(find.text('Aimanter sur les corps'));
    await tester.pumpAndSettle();
    await tester.sendKeyEvent(LogicalKeyboardKey.keyT);
    await tester.pumpAndSettle();
    final view = find.descendant(
      of: find.byType(ResistanceChart),
      matching: find.byType(SetupChartView),
    );
    final box = tester.getRect(view), chart = tester.widget<SetupChartView>(view);
    final scale = SetupScale(chart.bars, box.size, named: chart.named, first: chart.first);
    final bars = chart.bars, n = bars.length;
    final high = bars[n - 6].bar.high + 0.9, low = bars[n - 1].bar.low - 0.4;
    await tester.tapAt(box.topLeft + Offset(scale.x(n - 6), scale.y(high)));
    await tester.pumpAndSettle();
    await tester.tapAt(box.topLeft + Offset(scale.x(n - 1), scale.y(low)));
    await tester.pumpAndSettle();
    final (a, b) = (await api.replay.getReplay(id)).marks.single.line!;
    expect((a.point.session, a.snapped), (bars[n - 6].bar.time, false));
    expect(a.point.price, closeTo(high, 0.011));
    expect((b.point.session, b.snapped), (bars[n - 1].bar.time, false));
    expect(b.point.price, closeTo(low, 0.011));
    expect(find.textContaining('libre →'), findsOneWidget);
  });

  testWidgets('B then two clicks: a support, kept with its type and the session', (tester) async {
    final api = FixtureNoamApi();
    final id = (await api.replay.listReplays()).first.id;
    await pumpApp(tester, api: api, location: '/labo/rejeu?id=$id');
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
    await tester.pumpAndSettle();
    final view = find.descendant(
      of: find.byType(ResistanceChart),
      matching: find.byType(SetupChartView),
    );
    Future<void> draw(LogicalKeyboardKey key, int from, int to) async {
      await tester.sendKeyEvent(key);
      await tester.pumpAndSettle();
      final box = tester.getRect(view), chart = tester.widget<SetupChartView>(view);
      final scale = SetupScale(chart.bars, box.size, named: chart.named, first: chart.first);
      for (final i in [from, to]) {
        final at = Offset(scale.x(i), scale.y(chart.bars[i].bar.high));
        await tester.tapAt(box.topLeft + at);
        await tester.pumpAndSettle();
      }
    }

    await draw(LogicalKeyboardKey.keyB, 50, 58);
    await draw(LogicalKeyboardKey.keyL, 30, 55);
    final s = await api.replay.getReplay(id);
    expect(s.marks.map((m) => (m.kind, m.slot)), [
      (ReplayMarkKind.support, DrawnSlot.support),
      (ReplayMarkKind.support, DrawnSlot.widerSupport),
    ]);
    final (a, b) = s.marks.first.line!;
    expect(a, (
      point: (session: s.bars[50].bar.time, price: bodyBottom(s.bars[50])),
      snapped: true,
    ));
    expect(b.point.price, bodyBottom(s.bars[58]));
    expect(s.resistance, isNull, reason: 'a support alone buys nothing');
    expect(tester.widget<SetupChartView>(view).supports, hasLength(2));

    // The support is in sight, with its level of tomorrow, while the stop is placed.
    await tester.sendKeyEvent(LogicalKeyboardKey.keyA);
    await tester.pumpAndSettle();
    expect(tester.widget<SetupChartView>(find.byType(SetupChartView).first).supports, hasLength(2));
    expect(find.textContaining('Votre support vaut'), findsOneWidget);
    expect(find.widgetWithText(TextField, 'Stop'), findsNothing, reason: 'the stop stays his');
  });

  testWidgets('A, a click for the stop, then Enter: an anticipation, entry at the next open', (
    tester,
  ) async {
    final api = FixtureNoamApi();
    final id = (await api.replay.listReplays()).first.id;
    await pumpApp(tester, api: api, location: '/labo/rejeu?id=$id');
    for (var i = 0; i < 3; i++) {
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
      await tester.pumpAndSettle();
    }
    await tester.sendKeyEvent(LogicalKeyboardKey.keyA);
    await tester.pumpAndSettle();
    expect(find.textContaining('Cliquez le niveau du stop'), findsOneWidget);
    final view = find.byType(SetupChartView).first;
    final box = tester.getRect(view), chart = tester.widget<SetupChartView>(view);
    final scale = SetupScale(chart.bars, box.size, named: chart.named, first: chart.first);
    final bars = chart.bars, n = bars.length;
    final level = bars[n - 1].bar.low - 0.5;
    await tester.tapAt(box.topLeft + Offset(scale.x(n - 3), scale.y(level)));
    await tester.pumpAndSettle();
    final field = find.widgetWithText(TextField, 'Stop');
    final placed = double.parse(
      tester.widget<TextField>(field).controller!.text.replaceAll(',', '.'),
    );
    expect(placed, closeTo(level, 0.011));
    // Changed by hand before it is sent.
    final edited = ((placed - 0.25) * 100).roundToDouble() / 100;
    final typed = edited.toStringAsFixed(2).replaceAll('.', ',');
    await tester.enterText(field, typed);
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Valider l\'anticipation'));
    // Enter in the field sends it.
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();
    final mark = (await api.replay.getReplay(id)).marks.single;
    expect(mark.kind, ReplayMarkKind.anticipation);
    expect(mark.session, bars.last.bar.time);
    expect(mark.stop, edited);
    expect(mark.entry, AnticipationEntry.nextOpen);
    expect(find.textContaining('Entrée à l\'ouverture suivante, stop $typed'), findsOneWidget);
  });

  testWidgets('no entry with its reason, in one click', (tester) async {
    final api = FixtureNoamApi();
    final id = (await api.replay.listReplays()).first.id;
    var s = await api.replay.next(id);
    final a = s.bars[s.bars.length - 4].bar, b = s.bars.last.bar;
    await api.replay.addMark(
      id,
      NewReplayMark(
        kind: ReplayMarkKind.resistance,
        session: b.time,
        line: (
          (point: (session: a.time, price: a.high * 3), snapped: false),
          (point: (session: b.time, price: b.high * 3), snapped: false),
        ),
      ),
    );
    await api.replay.next(id);
    await pumpApp(tester, api: api, location: '/labo/rejeu?id=$id');
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.widgetWithText(ChoiceChip, 'RVOL faible'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ChoiceChip, 'RVOL faible'));
    await tester.pumpAndSettle();
    s = await api.replay.getReplay(id);
    expect(s.intraday!.decision!.kind, DecisionKind.noEntry);
    expect(s.intraday!.decision!.reason, NoEntryReason.lowRvol);
    expect(s.intraday!.decision!.revealed, 1);
    expect(find.textContaining('Pas d\'entrée (rvol faible)'), findsOneWidget);
    expect(
      tester.widget<ChoiceChip>(find.widgetWithText(ChoiceChip, 'RVOL faible')).selected,
      isTrue,
    );
    // N alone: no entry without a reason.
    await tester.sendKeyEvent(LogicalKeyboardKey.keyN);
    await tester.pumpAndSettle();
    expect((await api.replay.getReplay(id)).intraday!.decision!.reason, isNull);
  });

  testWidgets('V advances to the crossing of the resistance, then E enters there', (tester) async {
    final api = FixtureNoamApi();
    final id = (await api.replay.listReplays()).first.id;
    var s = await api.replay.next(id);
    final a = s.bars[s.bars.length - 4].bar, b = s.bars.last.bar;
    await api.replay.addMark(
      id,
      NewReplayMark(
        kind: ReplayMarkKind.resistance,
        session: b.time,
        line: (
          (point: (session: a.time, price: 1), snapped: false),
          (point: (session: b.time, price: 1), snapped: false),
        ),
      ),
    );
    await pumpApp(tester, api: api, location: '/labo/rejeu?id=$id');
    expect(find.text('Séance du ${_frDate(s.nextSession!)} en 5 min'), findsOneWidget);
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
    await tester.pumpAndSettle();
    expect(find.text('Avancer jusqu\'à l\'alerte'), findsOneWidget);
    await tester.sendKeyEvent(LogicalKeyboardKey.keyV);
    await tester.pumpAndSettle();
    s = await api.replay.getReplay(id);
    expect(s.intraday!.bars, hasLength(2), reason: 'never before 09:35');
    expect(find.textContaining('Résistance franchie à 09:35'), findsOneWidget);
    expect(find.text('Avancer jusqu\'à l\'alerte'), findsNothing);
    await tester.sendKeyEvent(LogicalKeyboardKey.keyE);
    await tester.pumpAndSettle();
    s = await api.replay.getReplay(id);
    final d = s.intraday!.decision!;
    expect(d.kind, DecisionKind.entry);
    expect(d.time, s.intraday!.bars[1].time);
    expect(find.text('Fermer la séance'), findsOneWidget);
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
    await tester.pumpAndSettle();
    expect(find.byType(IntradayChart), findsNothing);
  });

  testWidgets('a mark is deleted; a refusal of the server is shown', (tester) async {
    final api = FixtureNoamApi();
    final id = (await api.replay.listReplays()).first.id;
    await pumpApp(tester, api: api, location: '/labo/rejeu?id=$id');
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
    await tester.pumpAndSettle();
    await tester.sendKeyEvent(LogicalKeyboardKey.keyR);
    await tester.pumpAndSettle();
    expect((await api.replay.getReplay(id)).marks.single.kind, ReplayMarkKind.missed);
    await tester.tap(find.byTooltip('Effacer la marque'));
    await tester.pumpAndSettle();
    expect((await api.replay.getReplay(id)).marks, isEmpty);

    for (var i = 1; i <= 40; i++) {
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
      await tester.pumpAndSettle();
    }
    // The button is off at the end; the key still asks, and the server says no.
    expect(find.textContaining('séance 40/40'), findsOneWidget);
    expect(find.text('Fin du rejeu : toute la fenêtre est révélée.'), findsNWidgets(2));
  });

  for (final location in ['/labo/rejeu', '/labo/rejeu?id=rj-2018-01']) {
    testWidgets('$location is usable on a phone', (tester) async {
      await pumpApp(tester, location: location, size: phone);
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      if (location.contains('id=')) expect(find.textContaining('séance 1/40'), findsOneWidget);
    });
  }
}

String _frDate(DateTime d) =>
    '${d.day.toString().padLeft(2, '0')}/${d.month.toString().padLeft(2, '0')}/${d.year}';
