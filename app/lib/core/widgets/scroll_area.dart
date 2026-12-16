import 'package:material_ui/material_ui.dart';

/// A scroll view and its bar, on a controller of their own.
///
/// Without one, a [Scrollbar] asks the primary controller for its position; on a desktop and in
/// a desktop browser no scroll view is attached to it, and hovering over the bar throws.
class ScrollArea extends StatefulWidget {
  const ScrollArea({
    super.key,
    required this.child,
    this.scrollDirection = Axis.vertical,
    this.padding,
  });

  final Widget child;
  final Axis scrollDirection;
  final EdgeInsetsGeometry? padding;

  @override
  State<ScrollArea> createState() => _ScrollAreaState();
}

class _ScrollAreaState extends State<ScrollArea> {
  final _controller = ScrollController();

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final behavior = ScrollConfiguration.of(context);
    return Scrollbar(
      controller: _controller,
      // Material adds a bar to a vertical scroll view on a desktop: one is enough here, but the
      // scroll views inside keep theirs.
      child: ScrollConfiguration(
        behavior: behavior.copyWith(scrollbars: false),
        child: SingleChildScrollView(
          controller: _controller,
          scrollDirection: widget.scrollDirection,
          padding: widget.padding,
          child: ScrollConfiguration(behavior: behavior, child: widget.child),
        ),
      ),
    );
  }
}
