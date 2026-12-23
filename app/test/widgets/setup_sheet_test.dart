import 'dart:async';
import 'dart:convert';
import 'dart:ui' show PointerDeviceKind;

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:noam_app/core/api/fixture_noam_api.dart';
import 'package:noam_app/core/api/lab/fixture_lab_api.dart';
import 'package:noam_app/core/api/lab/lab_models.dart';
import 'package:noam_app/core/api/noam_api.dart';
import 'package:noam_app/core/settings/settings_store.dart';
import 'package:noam_app/features/laboratory/domain/resistance.dart';
import 'package:noam_app/features/laboratory/presentation/answer_row.dart';
import 'package:noam_app/features/laboratory/presentation/lab_page_frame.dart' show LabCheckbox;
import 'package:noam_app/features/laboratory/presentation/resistance_chart.dart';
import 'package:noam_app/features/laboratory/presentation/setup_chart.dart';
import 'package:noam_app/features/laboratory/presentation/setup_details.dart';

import '../helpers/mouse.dart';
import '../helpers/pump_app.dart';

const _size = Size(1440, 2400);
const _crwd = 'tkr:CRWD:2018-01-31';
const _sheet = '/labo/revue?date=2018-10-29&titre=$_crwd';
final _d = DateTime.utc(2018, 10, 29);

SetupChartView _chart(WidgetTester tester) =>
    tester.widget(find.descendant(of: find.byType(ResistanceChart), matching: _view));
final _view = find.byType(SetupChartView);

/// Where a bar and a price are on the large chart.
Offset _at(WidgetTester tester, int bar, double price) {
  final chart = find.descendant(of: find.byType(ResistanceChart), matching: _view);
  final box = tester.getRect(chart), view = _chart(tester);
  final s = SetupScale(view.bars, box.size, named: view.named, first: view.first);
  return box.topLeft + Offset(s.x(bar), s.y(price));
}

/// An end of the drawn line, that can be dragged.
Finder _handle(String label) =>
    find.byWidgetPredicate((w) => w is Semantics && w.properties.label == label);

Future<void> _drawLine(WidgetTester tester, int from, int to) async {
  await tester.tap(find.text('Tracer la résistance'));
  await tester.pumpAndSettle();
  final bars = _chart(tester).bars;
  for (final i in [from, to]) {
    // Beside the bar: the magnet takes the top of its body.
    await tester.tapAt(_at(tester, i, bars[i].bar.low));
    await tester.pumpAndSettle();
  }
}

/// The fixtures, with a laboratory that keeps or refuses the notes as told.
class _Api extends FixtureNoamApi {
  _Api({bool served = true}) : _lab = _Lab(served);

  final _Lab _lab;

  @override
  _Lab get lab => _lab;
}

class _Lab extends FixtureLabApi {
  _Lab(this._served)
    : super((path) async {
        // Not loadString: it decodes a large file in an isolate, which a widget test never sees.
        final data = await rootBundle.load('assets/fixtures/api/$path');
        return jsonDecode(utf8.decode(data.buffer.asUint8List())) as Map<String, Object?>;
      });

  final bool _served;
  bool refusing = false;

  @override
  bool keepsSupports = true;
  final notes = <SetupNote>[], lines = <DrawnLine>[];

  @override
  Future<List<SetupNote>> listNotes() async =>
      _served ? super.listNotes() : throw const NotFoundException('Not Found');

  @override
  Future<List<DrawnLine>> listDrawnLines() async =>
      _served ? super.listDrawnLines() : throw const NotFoundException('Not Found');

  @override
  Future<SetupNote> saveNote(SetupNote note) async {
    if (refusing) throw const RefusedException('disque plein', statusCode: 500);
    notes.add(note);
    return super.saveNote(note);
  }

  @override
  Future<DrawnLine> saveDrawnLine(DrawnLine line) async {
    lines.add(line);
    return super.saveDrawnLine(line);
  }

  @override
  Future<List<PivotLine>> getPivotLines(String instrumentId, DateTime session) async {
    asked.add(session);
    await held?.future;
    return super.getPivotLines(instrumentId, session);
  }

  /// When set, the lines of the engine come once it completes.
  Completer<void>? held;

  /// Sessions whose engine lines were read.
  final asked = <DateTime>[];
}

void main() {
  testWidgets('a chart opens in large from the review, and comes back to it', (tester) async {
    await pumpApp(tester, location: '/labo/revue', size: _size);
    await tester.tap(find.byTooltip('Agrandir : tracer, étiqueter, commenter').at(1));
    await tester.pumpAndSettle();
    expect(find.text('DECK  2/9'), findsOneWidget);
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
    await tester.pumpAndSettle();
    expect(find.text('DUOL  3/9'), findsOneWidget);
    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pumpAndSettle();
    expect(_view, findsNWidgets(9));
    // The last chart opened is the one selected: Enter opens it again.
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pumpAndSettle();
    expect(find.text('DUOL  3/9'), findsOneWidget);
  });

  group('the resistance of the owner', () {
    testWidgets('two clicks, on the top of the bodies, prolonged to D', (tester) async {
      final api = _Api();
      await pumpApp(tester, location: _sheet, size: _size, api: api);
      expect(find.text('Aucune résistance tracée.'), findsOneWidget);
      // The later point first: the line is kept in the order of the sessions.
      await _drawLine(tester, 66, 62);
      final bars = _chart(tester).bars, line = api.lab.lines.single;
      expect((line.session, line.instrumentId, line.symbol), (_d, _crwd, 'CRWD'));
      expect(line.start, (session: bars[62].bar.time, price: bodyTop(bars[62])));
      expect(line.end, (session: bars[66].bar.time, price: bodyTop(bars[66])));
      expect((line.startSnapped, line.endSnapped), (true, true));
      expect(find.textContaining('(aimanté) → '), findsOneWidget);
      expect(find.textContaining('à D : '), findsOneWidget);
      expect(find.text('Tracer la résistance'), findsNothing);
    });

    testWidgets('with a mouse: a click out of the drawing mode says how, then two clicks draw', (
      tester,
    ) async {
      final api = _Api();
      await pumpApp(tester, location: _sheet, size: _size, api: api);
      final bars = _chart(tester).bars;
      await mouseClick(tester, _at(tester, 60, bars[60].bar.high));
      expect(find.textContaining('Pour tracer : cliquez « Tracer la résistance »'), findsOneWidget);
      expect(api.lab.lines, isEmpty);
      await tester.tap(find.text('Tracer la résistance'));
      await tester.pumpAndSettle();
      await mouseClick(tester, _at(tester, 60, bars[60].bar.high));
      await mouseClick(tester, _at(tester, 66, bars[66].bar.high));
      final line = api.lab.lines.single;
      expect(line.start.session, bars[60].bar.time);
      expect(line.end.session, bars[66].bar.time);
    });

    testWidgets('without the magnet, a click keeps its price', (tester) async {
      final api = _Api();
      await pumpApp(tester, location: _sheet, size: _size, api: api);
      await tester.tap(find.text('Aimanter sur les corps'));
      await tester.pumpAndSettle();
      await _drawLine(tester, 60, 66);
      final bars = _chart(tester).bars, line = api.lab.lines.single;
      expect(line.start.price, closeTo(bars[60].bar.low, 0.3));
      expect(line.end.price, closeTo(bars[66].bar.low, 0.3));
    });

    testWidgets('without the magnet, each point is the price of the pointer, off the candles', (
      tester,
    ) async {
      final api = _Api();
      await pumpApp(tester, location: _sheet, size: _size, api: api);
      await tester.tap(find.text('Aimanter sur les corps'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Tracer la résistance'));
      await tester.pumpAndSettle();
      final bars = _chart(tester).bars;
      // Well above the first candle, between the low and the top of the body of the second.
      final above = bars[58].bar.high + 1.234;
      final inside = (bars[64].bar.low + bodyTop(bars[64])) / 2;
      for (final (i, price) in [(58, above), (64, inside)]) {
        await tester.tapAt(_at(tester, i, price));
        await tester.pumpAndSettle();
      }
      final line = api.lab.lines.single;
      double cents(double v) => (v * 100).roundToDouble() / 100;
      expect(line.start.session, bars[58].bar.time);
      expect(line.start.price, closeTo(cents(above), 0.011));
      expect(line.start.price, cents(line.start.price));
      expect(line.start.price, isNot(bodyTop(bars[58])));
      expect(line.end.session, bars[64].bar.time);
      expect(line.end.price, closeTo(cents(inside), 0.011));
      expect((line.startSnapped, line.endSnapped), (false, false));
      expect(find.textContaining('(libre) → '), findsOneWidget);
    });

    testWidgets('an end dragged without the magnet is free, the other stays snapped', (
      tester,
    ) async {
      final api = _Api();
      await pumpApp(tester, location: _sheet, size: _size, api: api);
      await _drawLine(tester, 60, 66);
      await tester.tap(find.text('Aimanter sur les corps'));
      await tester.pumpAndSettle();
      final bars = _chart(tester).bars;
      final target = bars[68].bar.high + 0.8;
      final finger = await tester.startGesture(
        _at(tester, 66, bodyTop(bars[66])),
        kind: PointerDeviceKind.touch,
      );
      await finger.moveTo(_at(tester, 67, target));
      await finger.moveTo(_at(tester, 68, target));
      await finger.up();
      await tester.pumpAndSettle();
      final moved = api.lab.lines.last;
      expect(moved.start, (session: bars[60].bar.time, price: bodyTop(bars[60])));
      expect(moved.end.session, bars[68].bar.time);
      expect(moved.end.price, closeTo(target, 0.011));
      expect((moved.startSnapped, moved.endSnapped), (true, false));
    });

    testWidgets('the magnet stays as last chosen, from a visit to the next', (tester) async {
      final settings = MemorySettingsStore();
      bool magnet() => tester
          .widget<LabCheckbox>(find.widgetWithText(LabCheckbox, 'Aimanter sur les corps'))
          .value;
      await pumpApp(tester, location: _sheet, size: _size, api: _Api(), settings: settings);
      expect(magnet(), isTrue);
      await tester.tap(find.text('Aimanter sur les corps'));
      await tester.pumpAndSettle();
      expect(settings.read('resistance_magnet'), 'false');

      // A new visit: the application is closed, then opened again.
      await tester.pumpWidget(const SizedBox());
      await pumpApp(tester, location: _sheet, size: _size, api: _Api(), settings: settings);
      expect(magnet(), isFalse);
      await tester.tap(find.text('Aimanter sur les corps'));
      await tester.pumpAndSettle();
      await tester.pumpWidget(const SizedBox());
      await pumpApp(tester, location: _sheet, size: _size, api: _Api(), settings: settings);
      expect(magnet(), isTrue);
    });

    testWidgets('an end is dragged, then the line is taken back', (tester) async {
      final api = _Api();
      await pumpApp(tester, location: _sheet, size: _size, api: api);
      await _drawLine(tester, 60, 66);
      final bars = _chart(tester).bars;
      final start = _at(tester, 66, bodyTop(bars[66]));
      final finger = await tester.startGesture(start, kind: PointerDeviceKind.touch);
      await finger.moveTo(_at(tester, 67, bars[67].bar.low));
      await finger.moveTo(_at(tester, 68, bars[68].bar.low));
      await tester.pumpAndSettle();
      expect(api.lab.lines, hasLength(1)); // nothing is sent before the end is dropped
      await finger.up();
      await tester.pumpAndSettle();
      final moved = api.lab.lines.last;
      expect(moved.start.session, bars[60].bar.time);
      expect(moved.end, (session: bars[68].bar.time, price: bodyTop(bars[68])));

      await tester.tap(find.text('Effacer le tracé'));
      await tester.pumpAndSettle();
      expect(await api.lab.listDrawnLines(), isEmpty);
      expect(find.text('Aucune résistance tracée.'), findsOneWidget);
    });

    testWidgets('two clicks on one session make no line; Escape gives up', (tester) async {
      final api = _Api();
      await pumpApp(tester, location: _sheet, size: _size, api: api);
      await _drawLine(tester, 60, 60);
      expect(find.textContaining('cliquez le second point'), findsOneWidget);
      await tester.sendKeyEvent(LogicalKeyboardKey.escape);
      await tester.pumpAndSettle();
      expect(find.text('Tracer la résistance'), findsOneWidget);
      expect(api.lab.lines, isEmpty);
    });
  });

  group('the supports of the owner', () {
    Future<void> twoClicks(WidgetTester tester, int from, int to) async {
      final bars = _chart(tester).bars;
      for (final i in [from, to]) {
        await tester.tapAt(_at(tester, i, bars[i].bar.high));
        await tester.pumpAndSettle();
      }
    }

    testWidgets('two at most beside the resistance, on the bottom of the bodies', (tester) async {
      final api = _Api();
      await pumpApp(tester, location: _sheet, size: _size, api: api);
      await _drawLine(tester, 60, 66);
      await tester.sendKeyEvent(LogicalKeyboardKey.keyB);
      await tester.pumpAndSettle();
      await twoClicks(tester, 61, 67);
      await tester.sendKeyEvent(LogicalKeyboardKey.keyL);
      await tester.pumpAndSettle();
      await twoClicks(tester, 45, 65);
      final bars = _chart(tester).bars;
      expect(api.lab.lines.map((l) => l.slot), DrawnSlot.values);
      final support = api.lab.lines[1];
      expect(support.start, (session: bars[61].bar.time, price: bodyBottom(bars[61])));
      expect(support.end, (session: bars[67].bar.time, price: bodyBottom(bars[67])));
      expect((support.startSnapped, support.endSnapped), (true, true));
      expect(await api.lab.listDrawnLines(), hasLength(3));
      expect(_chart(tester).drawn, isNotNull);
      expect(_chart(tester).supports.keys, DrawnSlot.supports);

      // Drawn again, a support replaces itself only.
      await tester.tap(find.text('Retracer le support'));
      await tester.pumpAndSettle();
      await twoClicks(tester, 62, 68);
      expect(await api.lab.listDrawnLines(), hasLength(3));

      // A reload gives the three back.
      await tester.pumpWidget(const SizedBox());
      await pumpApp(tester, location: _sheet, size: _size, api: api);
      expect(_chart(tester).supports[DrawnSlot.support]!.$1.session, bars[62].bar.time);
      expect(_chart(tester).supports, hasLength(2));

      // Erased, it leaves the two others.
      await tester.tap(find.byTooltip('Effacer le support'));
      await tester.pumpAndSettle();
      expect((await api.lab.listDrawnLines()).map((l) => l.slot).toSet(), {
        DrawnSlot.resistance,
        DrawnSlot.widerSupport,
      });
    });

    testWidgets('free without the magnet; an end dragged moves the support alone', (tester) async {
      final api = _Api();
      await pumpApp(tester, location: _sheet, size: _size, api: api);
      await _drawLine(tester, 50, 56);
      await tester.tap(find.text('Aimanter sur les corps'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Tracer le support'));
      await tester.pumpAndSettle();
      final bars = _chart(tester).bars;
      final level = (bars[60].bar.low + bars[60].bar.high) / 2;
      for (final i in [60, 66]) {
        await tester.tapAt(_at(tester, i, level));
        await tester.pumpAndSettle();
      }
      expect(api.lab.lines.last.start.price, closeTo(level, 0.011));
      expect(api.lab.lines.last.endSnapped, isFalse);

      await tester.tap(find.text('Aimanter sur les corps'));
      await tester.pumpAndSettle();
      expect(_handle('Fin du support'), findsOneWidget);
      final finger = await tester.startGesture(
        _at(tester, 66, api.lab.lines.last.end.price),
        kind: PointerDeviceKind.touch,
      );
      await finger.moveTo(_at(tester, 67, level));
      await finger.moveTo(_at(tester, 68, level));
      await finger.up();
      await tester.pumpAndSettle();
      final moved = api.lab.lines.last;
      expect(moved.slot, DrawnSlot.support);
      expect(moved.end, (session: bars[68].bar.time, price: bodyBottom(bars[68])));
      expect((moved.startSnapped, moved.endSnapped), (false, true));
      expect(_chart(tester).drawn!.$1.session, bars[50].bar.time);
    });

    testWidgets('none is offered while the backend does not keep them', (tester) async {
      final api = _Api()..lab.keepsSupports = false;
      await pumpApp(tester, location: _sheet, size: _size, api: api);
      expect(find.text('Tracer le support'), findsNothing);
      expect(find.textContaining('quand le serveur les gardera'), findsOneWidget);
      await tester.sendKeyEvent(LogicalKeyboardKey.keyB);
      await tester.pumpAndSettle();
      expect(find.text('Cliquez le premier point.'), findsNothing);
    });
  });

  testWidgets('the lines of the engine wait for the answer, with a box each', (tester) async {
    final api = _Api();
    await pumpApp(tester, location: _sheet, size: _size, api: api);
    expect(_chart(tester).levels, isEmpty);
    expect(_chart(tester).lines, isEmpty);
    expect(api.lab.asked, isEmpty); // not even read
    expect(find.textContaining('Droite, impulsion'), findsNothing);
    expect(find.byType(SetupDetails), findsNothing);

    await tester.sendKeyEvent(LogicalKeyboardKey.digit2);
    await tester.pumpAndSettle();
    expect(_chart(tester).levels, SetupPivot.values.toSet());
    final v1 = _chart(tester).lines.last;
    expect(_chart(tester).lines.map((l) => (l.key, l.value)), [
      ('pivot_line5', 119.07),
      ('pivot_line10', 119.07),
      ('pivot_line_v1', v1.value),
    ]);
    expect(find.textContaining('Droite v1, enveloppe des corps : '), findsOneWidget);
    final v1Box = find.descendant(
      of: find.ancestor(of: find.textContaining('Droite v1'), matching: find.byType(InkWell)).first,
      matching: find.byType(Checkbox),
    );
    expect(tester.widget<Checkbox>(v1Box).value, isTrue); // ticked by default
    expect(api.lab.asked, [_d]);
    expect(find.byType(SetupDetails), findsOneWidget);

    await tester.tap(find.text('3 séances, mèches : 120,77'));
    await tester.tap(find.text('Droite, impulsion 5 : 119,07 (2 touches)'));
    await tester.pumpAndSettle();
    expect(_chart(tester).levels, SetupPivot.values.skip(1).toSet());
    expect(_chart(tester).lines.map((l) => l.key), ['pivot_line10', 'pivot_line_v1']);

    // v1 has its own box.
    await tester.tap(find.textContaining('Droite v1, enveloppe des corps'));
    await tester.pumpAndSettle();
    expect(_chart(tester).lines.map((l) => l.key), ['pivot_line10']);
  });

  testWidgets('a discreet reminder to draw first, as long as no answer is given', (tester) async {
    final api = _Api();
    await pumpApp(tester, location: _sheet, size: _size, api: api);
    expect(find.text(DrawFirstHint.text), findsOneWidget);
    await _drawLine(tester, 20, 66);
    expect(find.text(DrawFirstHint.text), findsOneWidget); // until the answer
    await tester.sendKeyEvent(LogicalKeyboardKey.digit2);
    await tester.pumpAndSettle();
    expect(find.text(DrawFirstHint.text), findsNothing);
    await tester.tap(find.textContaining('Non  2')); // the answer given, pressed: taken back
    await tester.pumpAndSettle();
    expect(find.text(DrawFirstHint.text), findsOneWidget);
  });

  testWidgets('a zoom on the last 30 sessions, the whole chart by default', (tester) async {
    final api = _Api();
    await pumpApp(tester, location: _sheet, size: _size, api: api);
    await _drawLine(tester, 20, 66);
    expect(_chart(tester).first, 0);
    expect(_handle('Début de la résistance'), findsOneWidget);

    await tester.tap(find.text('30 dernières séances'));
    await tester.pumpAndSettle();
    final bars = _chart(tester).bars;
    expect((bars.length, _chart(tester).first), (70, 40));
    // The line keeps its start, out of sight: only its end can be taken.
    expect(_chart(tester).drawn!.$1.session, bars[20].bar.time);
    expect(_handle('Début de la résistance'), findsNothing);
    expect(_handle('Fin de la résistance'), findsOneWidget);

    // Drawn in the zoom, the line lands on the same bars.
    await tester.tap(find.text('Retracer'));
    await tester.pumpAndSettle();
    for (final i in [41, 66]) {
      await tester.tapAt(_at(tester, i, bars[i].bar.low));
      await tester.pumpAndSettle();
    }
    expect(api.lab.lines.last.start, (session: bars[41].bar.time, price: bodyTop(bars[41])));

    await tester.sendKeyEvent(LogicalKeyboardKey.keyZ);
    await tester.pumpAndSettle();
    expect(_chart(tester).first, 0);
    expect(find.text('30 dernières séances'), findsOneWidget);
  });

  testWidgets('the pivots come with the lines, once the backend has served them', (tester) async {
    final api = _Api()..lab.held = Completer();
    await pumpApp(tester, location: _sheet, size: _size, api: api);
    await tester.sendKeyEvent(LogicalKeyboardKey.digit1);
    await tester.pump();
    await tester.pump();
    expect(api.lab.asked, [_d]);
    expect(_chart(tester).levels, isEmpty);
    expect(find.textContaining('chargement'), findsOneWidget);
    api.lab.held!.complete();
    await tester.pumpAndSettle();
    expect(_chart(tester).levels, SetupPivot.values.toSet());
  });

  testWidgets('the backend tells what is blind, and the page still says it once reloaded', (
    tester,
  ) async {
    final api = _Api();
    await pumpApp(tester, location: _sheet, size: _size, api: api);
    await _drawLine(tester, 62, 66);
    expect(find.text('Trait tracé à l\'aveugle.'), findsOneWidget);
    await tester.sendKeyEvent(LogicalKeyboardKey.digit1);
    await tester.pumpAndSettle();
    expect(find.textContaining('À l\'aveugle : réponse enregistrée avant'), findsOneWidget);

    // The lines of the engine are now in sight: a line drawn again is no longer blind.
    await tester.tap(find.text('Retracer'));
    await tester.pumpAndSettle();
    final bars = _chart(tester).bars;
    for (final i in [60, 66]) {
      await tester.tapAt(_at(tester, i, bars[i].bar.low));
      await tester.pumpAndSettle();
    }
    const late = 'il ne sert pas au réglage du détecteur';
    expect(find.textContaining(late), findsOneWidget);
    expect(api.lab.lines.map((l) => l.start.session), [bars[62].bar.time, bars[60].bar.time]);

    await pumpApp(tester, location: _sheet, size: _size, api: api); // a reload
    expect(find.textContaining('À l\'aveugle : réponse enregistrée avant'), findsOneWidget);
    expect(find.textContaining(late), findsOneWidget);
  });

  testWidgets('labels and comment are kept; the keys typed answer nothing', (tester) async {
    final api = _Api();
    await pumpApp(tester, location: _sheet, size: _size, api: api);
    await tester.tap(find.text('Drapeau descendant'));
    await tester.tap(find.text('Triangle'));
    await tester.tap(find.text('Vue trop tôt : bon jour après D'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Un jour de plus'));
    await tester.pumpAndSettle();
    expect(find.text('séances après D (vue trop tôt).'), findsOneWidget);
    // The other way round replaces it: a chart cannot be both.
    await tester.tap(find.text('Vue trop tard : bon jour avant D'));
    await tester.pumpAndSettle();
    expect(find.text('séances avant D (vue trop tard).'), findsOneWidget);

    await tester.tap(find.byType(TextField));
    await tester.pumpAndSettle();
    await tester.sendKeyEvent(LogicalKeyboardKey.digit1);
    await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
    await tester.enterText(find.byType(TextField), 'base 1 et 2, trop large');
    await tester.pump(const Duration(seconds: 1));
    await tester.pumpAndSettle();
    expect(find.text('CRWD  1/9'), findsOneWidget);
    expect(await api.lab.listLabels(), isEmpty);
    final note = (await api.lab.listNotes()).single;
    expect(note.tags, {SetupTag.descendingFlag, SetupTag.triangle});
    expect(note.timing, (seen: SeenWhen.tooLate, sessions: 2));
    expect(note.comment, 'base 1 et 2, trop large');
    expect(find.text('Enregistré.'), findsOneWidget);

    await tester.tap(find.text('Tous les graphiques'));
    await tester.pumpAndSettle();
    expect(
      find.text('Drapeau descendant · Triangle · Vue trop tard (bon jour : 2 séances avant D)'),
      findsOneWidget,
    );
    expect(find.text('« base 1 et 2, trop large »'), findsOneWidget);
  });

  testWidgets('a refused note stays in sight and can be sent again', (tester) async {
    final api = _Api();
    await pumpApp(tester, location: _sheet, size: _size, api: api);
    api.lab.refusing = true;
    await tester.tap(find.text('Base plate'));
    await tester.pumpAndSettle();
    expect(find.text('Non enregistré : disque plein'), findsOneWidget);
    expect(tester.widget<FilterChip>(find.byType(FilterChip).at(2)).selected, isTrue);
    api.lab.refusing = false;
    await tester.tap(find.text('Réessayer'));
    await tester.pumpAndSettle();
    expect(find.text('Enregistré.'), findsOneWidget);
    expect(api.lab.notes.single.tags, {SetupTag.flatBase});
    // Taken back, nothing is left of the note.
    await tester.tap(find.text('Base plate'));
    await tester.pumpAndSettle();
    expect(await api.lab.listNotes(), isEmpty);
  });

  testWidgets('without a route for the notes, the page says so and takes none', (tester) async {
    await pumpApp(tester, location: _sheet, size: _size, api: _Api(served: false));
    expect(find.textContaining('indisponible'), findsNWidgets(2));
    expect(tester.widget<TextField>(find.byType(TextField)).enabled, isFalse);
    expect(
      tester.widgetList<FilterChip>(find.byType(FilterChip)).map((x) => x.onSelected).nonNulls,
      isEmpty,
    );
    await tester.sendKeyEvent(LogicalKeyboardKey.keyT);
    await tester.pumpAndSettle();
    expect(find.text('Tracer la résistance'), findsOneWidget);
    // The answer does not depend on it.
    await tester.sendKeyEvent(LogicalKeyboardKey.digit3);
    await tester.pumpAndSettle();
    expect(find.byType(SetupDetails), findsOneWidget);
  });

  group('the days beside', () {
    testWidgets('the chart ends the day before; everything is kept for the day', (tester) async {
      final api = _Api();
      await pumpApp(tester, location: _sheet, size: _size, api: api);
      expect(_chart(tester).bars.last.bar.time, DateTime.utc(2018, 10, 26));
      await tester.tap(find.text('Jour suivant'));
      await tester.pumpAndSettle();
      expect(find.text('D = 30/10/2018'), findsOneWidget);
      expect(_chart(tester).bars.last.bar.time, _d);
      await tester.sendKeyEvent(LogicalKeyboardKey.digit1);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Drapeau ascendant'));
      await tester.pumpAndSettle();
      final next = DateTime.utc(2018, 10, 30);
      final label = (await api.lab.listLabels()).single;
      expect((label.session, label.blind), (next, true));
      expect(api.lab.notes.single.session, next);
      expect(api.lab.asked, [next]);

      // The bar of the first day has been seen: answered now, it is not blind.
      await tester.tap(find.text('Revenir au 29/10/2018'));
      await tester.pumpAndSettle();
      expect(find.byType(SetupDetails), findsNothing);
      await tester.sendKeyEvent(LogicalKeyboardKey.digit2);
      await tester.pumpAndSettle();
      // The backend showed that bar: not blind, whatever the application said.
      expect((await api.lab.listLabels(session: _d)).single.blind, isFalse);
      expect(find.textContaining('Pas à l\'aveugle'), findsOneWidget);
    });

    testWidgets('by keyboard, as far as the sessions go', (tester) async {
      await pumpApp(tester, location: _sheet, size: _size);
      await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowLeft);
      await tester.pumpAndSettle();
      await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
      expect(find.text('D = 26/10/2018'), findsOneWidget);
      expect(_chart(tester).bars.last.bar.time, DateTime.utc(2018, 10, 25));
    });

    testWidgets('a day out of the training is not shown', (tester) async {
      await pumpApp(tester, location: '$_sheet&jour=2023-01-03', size: _size);
      expect(find.text('D = 29/10/2018'), findsOneWidget);
    });
  });

  testWidgets('the sheet is usable on a phone', (tester) async {
    await pumpApp(tester, location: _sheet, size: phone);
    expect(tester.takeException(), isNull);
    await tester.sendKeyEvent(LogicalKeyboardKey.digit1);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });
}
