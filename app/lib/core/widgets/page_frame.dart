import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../api/noam_api.dart';
import '../layout/breakpoints.dart';
import '../theme/noam_colors.dart';

/// Scrollable page body: margins of 32 px on a wide screen, 16 px below 900 px,
/// 16 px between panels (design system §4).
class PageFrame extends StatelessWidget {
  const PageFrame({super.key, required this.children});

  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final narrow = MediaQuery.sizeOf(context).width < Breakpoints.wide;
    return Scrollbar(
      child: SingleChildScrollView(
        padding: EdgeInsets.fromLTRB(narrow ? 16 : 32, 24, narrow ? 16 : 32, 40),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 16,
          children: children,
        ),
      ),
    );
  }
}

/// Page title (h1) with an optional line above (breadcrumb), below, and actions.
class PageHeader extends StatelessWidget {
  const PageHeader({
    super.key,
    required this.title,
    this.titleSuffix,
    this.above,
    this.below,
    this.actions = const [],
  });

  final String title;

  /// Muted text after the title, e.g. the strategy version.
  final String? titleSuffix;
  final Widget? above;
  final Widget? below;
  final List<Widget> actions;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final h1 = Theme.of(context).textTheme.headlineMedium;
    final block = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      spacing: 6,
      children: [
        ?above,
        Semantics(
          header: true,
          child: Text.rich(
            TextSpan(
              text: title,
              children: [
                if (titleSuffix != null)
                  TextSpan(
                    text: ' $titleSuffix',
                    style: TextStyle(fontWeight: FontWeight.w500, color: c.muted),
                  ),
              ],
            ),
            style: h1,
          ),
        ),
        ?below,
      ],
    );
    if (actions.isEmpty) return block;
    final buttons = Wrap(spacing: 10, runSpacing: 10, children: actions);
    return LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth < Breakpoints.wide) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 12,
            children: [block, buttons],
          );
        }
        return Row(
          crossAxisAlignment: CrossAxisAlignment.end,
          spacing: 24,
          children: [
            Expanded(child: block),
            buttons,
          ],
        );
      },
    );
  }
}

/// Loading, error and data states of an [AsyncValue] with the app's look.
class AsyncView<T> extends StatelessWidget {
  const AsyncView({super.key, required this.value, required this.data, this.onRetry});

  final AsyncValue<T> value;
  final Widget Function(T data) data;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    return switch (value) {
      AsyncData(:final value) => data(value),
      AsyncError(:final error) => ErrorNotice(error: error, onRetry: onRetry),
      _ => const Padding(
        padding: EdgeInsets.all(32),
        child: Center(child: CircularProgressIndicator()),
      ),
    };
  }
}

class ErrorNotice extends StatelessWidget {
  const ErrorNotice({super.key, required this.error, this.onRetry});

  final Object error;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final message = switch (error) {
      NotFoundException() => 'Introuvable.',
      NoamApiException(:final message) => message,
      _ => 'Erreur inattendue : $error',
    };
    return Padding(
      padding: const EdgeInsets.all(24),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        spacing: 12,
        children: [
          Icon(Icons.error_outline, color: c.loss),
          Text(message, textAlign: TextAlign.center),
          if (onRetry != null) OutlinedButton(onPressed: onRetry, child: const Text('Réessayer')),
        ],
      ),
    );
  }
}
