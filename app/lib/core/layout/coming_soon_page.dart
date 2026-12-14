import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../theme/noam_colors.dart';
import '../widgets/page_frame.dart';
import '../widgets/panel.dart';

/// Screen planned in a later task: says which one and what it will show.
class ComingSoonPage extends StatelessWidget {
  const ComingSoonPage({
    super.key,
    required this.title,
    required this.task,
    required this.description,
  });

  final String title;
  final String task;
  final String description;

  @override
  Widget build(BuildContext context) {
    return PageFrame(
      children: [
        PageHeader(title: title),
        Panel(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 8,
            children: [
              Text('Écran prévu en $task.', style: Theme.of(context).textTheme.titleSmall),
              Text(description, style: TextStyle(color: context.noam.muted)),
            ],
          ),
        ),
      ],
    );
  }
}

class NotFoundPage extends StatelessWidget {
  const NotFoundPage({super.key, required this.path});

  final String path;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: PageFrame(
        children: [
          const PageHeader(title: 'Page introuvable'),
          Text('Aucun écran à l\'adresse $path.'),
          Align(
            alignment: Alignment.centerLeft,
            child: OutlinedButton(
              onPressed: () => context.go('/backtests'),
              child: const Text('Retour aux backtests'),
            ),
          ),
        ],
      ),
    );
  }
}
