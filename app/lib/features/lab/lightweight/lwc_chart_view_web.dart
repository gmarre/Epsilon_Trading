import 'dart:async';
import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:material_ui/material_ui.dart';
import 'package:web/web.dart' as web;

import '../../../core/theme/noam_colors.dart';
import 'lwc_spec.dart';

/// Vendored standalone build (web/vendor/lightweight-charts/, Apache-2.0), loaded on
/// first use only.
const _scriptUrl = 'vendor/lightweight-charts/lightweight-charts.standalone.production.js';
Future<void>? _loading;

Future<void> _ensureLoaded() {
  return _loading ??= () {
    if (globalContext.has('LightweightCharts')) return Future<void>.value();
    final done = Completer<void>();
    final script = web.HTMLScriptElement()
      ..src = _scriptUrl
      ..async = true;
    script.onload = ((web.Event _) => done.complete()).toJS;
    script.onerror = ((web.Event _) {
      _loading = null;
      done.completeError(StateError('impossible de charger $_scriptUrl'));
    }).toJS;
    web.document.head!.append(script);
    return done.future;
  }();
}

extension type _Lwc._(JSObject _) implements JSObject {
  external _Chart createChart(web.HTMLElement container, JSAny? options);
  external JSObject createSeriesMarkers(_Series series, JSAny markers);
}

extension type _Chart._(JSObject _) implements JSObject {
  external _Series addSeries(JSAny definition, JSAny? options, int paneIndex);
  external _TimeScale timeScale();
  external JSArray<_Pane> panes();
  external void remove();
}

extension type _Series._(JSObject _) implements JSObject {
  external void setData(JSAny data);
  external JSObject createPriceLine(JSAny options);
}

extension type _TimeScale._(JSObject _) implements JSObject {
  external void fitContent();
}

extension type _Pane._(JSObject _) implements JSObject {
  external void setHeight(int height);
}

/// A Lightweight Charts chart in a `<div>` platform view.
class LwcChartView extends StatefulWidget {
  const LwcChartView({super.key, required this.spec, required this.height, this.onRendered});

  final LwcChartSpec spec;
  final double height;

  /// Time from chart creation to the first animation frame after the data were set.
  final ValueChanged<Duration>? onRendered;

  @override
  State<LwcChartView> createState() => _LwcChartViewState();
}

class _LwcChartViewState extends State<LwcChartView> {
  web.HTMLDivElement? _div;
  _Chart? _chart;
  Object? _error;

  @override
  void didUpdateWidget(LwcChartView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.spec, widget.spec)) unawaited(_render());
  }

  @override
  void dispose() {
    _chart?.remove();
    _chart = null;
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_error != null) {
      return SizedBox(
        height: widget.height,
        child: Center(
          child: Text('$_error', style: TextStyle(color: context.noam.loss)),
        ),
      );
    }
    return SizedBox(
      height: widget.height,
      child: HtmlElementView.fromTagName(
        tagName: 'div',
        onElementCreated: (element) {
          _div = (element as web.HTMLDivElement)
            ..style.width = '100%'
            ..style.height = '100%';
          unawaited(_render());
        },
      ),
    );
  }

  Future<void> _render() async {
    try {
      await _ensureLoaded();
    } on Object catch (e) {
      if (mounted) setState(() => _error = e);
      return;
    }
    // The platform view is attached and sized on the next frame: a chart created
    // before has a zero width, and fitContent() then shows only the last bars.
    await _nextFrame();
    final div = _div;
    if (!mounted || div == null) return;

    final spec = widget.spec;
    final watch = Stopwatch()..start();
    _chart?.remove();
    final lwc = globalContext['LightweightCharts']! as _Lwc;
    final options = {...spec.options, 'autoSize': true}.jsify()! as JSObject;
    if (spec.priceFormatter case final format?) {
      final localization = (options['localization'] as JSObject?) ?? JSObject();
      localization['priceFormatter'] = ((double price) => format(price)).toJS;
      options['localization'] = localization;
    }
    final chart = lwc.createChart(div, options);
    for (final s in spec.series) {
      final series = chart.addSeries(lwc[s.type.jsName]!, s.options.jsify(), s.pane);
      series.setData(s.data.jsify()!);
      for (final line in s.priceLines) {
        series.createPriceLine(line.jsify()!);
      }
      if (s.markers.isNotEmpty) lwc.createSeriesMarkers(series, s.markers.jsify()!);
    }
    final panes = chart.panes().toDart;
    spec.paneHeights.forEach((index, height) {
      if (index < panes.length) panes[index].setHeight(height);
    });
    chart.timeScale().fitContent();
    _chart = chart;
    // The library paints on the next animation frame.
    await _nextFrame();
    watch.stop();
    chart.timeScale().fitContent();
    widget.onRendered?.call(watch.elapsed);
  }

  static Future<void> _nextFrame() {
    final done = Completer<void>();
    web.window.requestAnimationFrame(((double _) => done.complete()).toJS);
    return done.future;
  }
}
