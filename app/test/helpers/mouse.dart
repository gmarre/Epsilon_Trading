import 'dart:ui' show PointerDeviceKind;

import 'package:flutter_test/flutter_test.dart';

/// A click of a mouse, as in the browser: the pointer comes in, hovers, goes down and up.
Future<void> mouseClick(WidgetTester tester, Offset at) async {
  final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
  await mouse.addPointer(location: at - const Offset(30, 10));
  await mouse.moveTo(at);
  await tester.pump();
  await mouse.down(at);
  await tester.pump(const Duration(milliseconds: 80));
  await mouse.up();
  await tester.pumpAndSettle();
  await mouse.removePointer();
}
