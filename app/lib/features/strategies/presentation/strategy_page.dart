import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_providers.dart';
import '../../../core/api/models.dart';
import '../../../core/api/noam_api.dart';
import '../../../core/download/file_saver.dart';
import '../../../core/theme/noam_colors.dart';
import '../../../core/widgets/notice_banner.dart';
import '../../../core/widgets/page_frame.dart';
import '../../../core/widgets/panel.dart';
import '../../runs/data/runs_providers.dart';
import '../../runs/presentation/runs_page.dart' show RunsTable;
import '../data/strategies_providers.dart';
import '../domain/guards.dart';
import '../domain/json_schema.dart';
import '../domain/labels.dart';
import '../domain/line_diff.dart';
import '../domain/strategy_draft.dart';
import 'schema_form.dart';

/// Settings of a strategy without editing its YAML (`/strategies/:id`).
///
/// Mock-up: `docs/design/Strategie.dc.html`. The form is generated from the JSON
/// Schema of `noam strategy schema`; the YAML is rewritten as the settings change,
/// with the diff against the file and the guard rails beside it.
class StrategyPage extends ConsumerStatefulWidget {
  const StrategyPage({super.key, required this.strategyId});

  final String strategyId;

  @override
  ConsumerState<StrategyPage> createState() => _StrategyPageState();
}

class _StrategyPageState extends ConsumerState<StrategyPage> {
  StrategyDraft? _draft;
  StrategyDetail? _draftOf;

  @override
  void dispose() {
    _draft?.dispose();
    super.dispose();
  }

  StrategyDraft _draftFor(StrategyDetail detail, SchemaNode schema) {
    if (_draft == null || !identical(_draftOf, detail)) {
      _draft?.dispose();
      _draft = StrategyDraft(schema: schema, original: detail.document);
      _draftOf = detail;
    }
    return _draft!;
  }

  @override
  Widget build(BuildContext context) {
    final detail = ref.watch(strategyProvider(widget.strategyId));
    final schema = ref.watch(strategySchemaProvider);
    if ((detail, schema) case (AsyncData(value: final d), AsyncData(value: final s))) {
      return DraftScope(
        draft: _draftFor(d, s),
        child: _StrategyView(detail: d),
      );
    }
    final failed = detail.hasError ? detail : schema;
    return PageFrame(
      children: [
        PageHeader(
          title: 'Stratégie',
          above: _Breadcrumb(id: widget.strategyId),
        ),
        AsyncView(
          value: failed,
          onRetry: () {
            ref.invalidate(strategyProvider(widget.strategyId));
            ref.invalidate(strategySchemaProvider);
          },
          data: (_) => const SizedBox.shrink(),
        ),
      ],
    );
  }
}

class _Breadcrumb extends StatelessWidget {
  const _Breadcrumb({required this.id});

  final String id;

  @override
  Widget build(BuildContext context) {
    final muted = TextStyle(fontSize: 13, color: context.noam.muted);
    return Wrap(
      children: [
        Semantics(
          link: true,
          child: InkWell(
            onTap: () => context.go('/strategies'),
            child: Text('Stratégies', style: muted.copyWith(decoration: TextDecoration.underline)),
          ),
        ),
        Text(' › ', style: muted),
        Text(id, style: context.mono.copyWith(fontSize: 13, color: context.noam.muted)),
      ],
    );
  }
}

class _StrategyView extends ConsumerStatefulWidget {
  const _StrategyView({required this.detail});

  final StrategyDetail detail;

  @override
  ConsumerState<_StrategyView> createState() => _StrategyViewState();
}

class _StrategyViewState extends ConsumerState<_StrategyView> {
  int _tab = 0;

  /// Sections unfolded; the funnel first, as in the mock-up.
  final _open = <String>{'funnel'};

  /// Trials already counted for the family of this strategy (D62, D72: every variant
  /// declaring the same `meta.family`), from the runs.
  int? _trialsUsed(List<RunSummary>? runs) {
    if (runs == null) return null;
    final s = widget.detail.summary;
    final mine = runs.where(
      (r) => s.family == null ? r.strategy.id == s.id : r.strategy.family == s.family,
    );
    if (mine.isEmpty) return 0;
    return mine.map((r) => r.familyTrialCount).reduce((a, b) => a > b ? a : b);
  }

  bool _saving = false;

  void _snack(String text) =>
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));

  /// The file the backend writes (comments kept): the saved file, or the one a save
  /// of the draft would write. The fake API cannot merge: its own rendering then.
  Future<void> _download(StrategyDraft draft) async {
    final s = widget.detail.summary;
    final api = ref.read(noamApiProvider);
    final String text;
    var version = draft.targetVersion;
    try {
      if (!draft.isModified) {
        text = await api.downloadStrategyFile(s.id);
      } else if (api.canSaveStrategies && s.contentHash != null) {
        final check = await api.checkStrategy(
          s.id,
          baseHash: s.contentHash!,
          document: draft.output,
        );
        text = check.yaml;
        version = check.version;
      } else {
        text = draft.outputYaml;
      }
    } on NoamApiException catch (e) {
      if (mounted) _snack(e.message);
      return;
    }
    final message = await ref
        .read(fileSaverProvider)
        .saveText('${s.id}-v$version.strategy.yaml', text, mimeType: 'application/yaml');
    if (mounted) _snack(message);
  }

  /// `POST /strategies`: the draft as a new strategy, with its id and README (D72).
  Future<void> _saveAsNew(StrategyDraft draft, {required bool familyChanges}) async {
    final s = widget.detail.summary;
    final meta = draft.current['meta'] as Json? ?? const {};
    final edited = meta['id'] as String?;
    final result = await showDialog<({String id, String readme})>(
      context: context,
      builder: (context) => _NewStrategyDialog(
        initialId: edited != null && edited != s.id ? edited : '${s.id}_variante',
        initialReadme:
            '# ${meta['name'] ?? s.name}\n\n## Hypothèse\n\n'
            '${(meta['hypothesis'] as String? ?? '').trim()}\n',
        familyChanges: familyChanges,
        family: meta['family'] as String? ?? '',
      ),
    );
    if (result == null || !mounted) return;
    final output = Map<String, Object?>.of(draft.output);
    output['meta'] = {...(output['meta'] as Json? ?? const {}), 'id': result.id};
    setState(() => _saving = true);
    try {
      final created = await ref
          .read(noamApiProvider)
          .createStrategy(s.id, baseHash: s.contentHash!, document: output, readme: result.readme);
      ref.invalidate(strategiesProvider);
      if (!mounted) return;
      _snack('Stratégie ${created.summary.id} créée (famille ${created.summary.family})');
      context.go('/strategies/${created.summary.id}');
    } on StrategyRejectedException catch (e) {
      if (mounted) {
        await showDialog<void>(
          context: context,
          builder: (context) => AlertDialog(
            title: const Text('Création refusée'),
            content: SelectableText(e.message),
            actions: [
              TextButton(onPressed: () => Navigator.pop(context), child: const Text('Fermer')),
            ],
          ),
        );
      }
    } on NoamApiException catch (e) {
      if (mounted) _snack(e.message);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  /// `PUT /strategies/{id}`: the backend validates (schema, hard rules) and writes a
  /// new version of the file; the page then reloads it.
  Future<void> _save(StrategyDraft draft) async {
    final s = widget.detail.summary;
    setState(() => _saving = true);
    try {
      final saved = await ref
          .read(noamApiProvider)
          .saveStrategy(s.id, baseHash: s.contentHash!, document: draft.output);
      ref.invalidate(strategyProvider(s.id));
      ref.invalidate(strategiesProvider);
      if (mounted) _snack('Enregistrée en v${saved.summary.version}');
    } on StrategyRejectedException catch (e) {
      if (mounted) {
        await showDialog<void>(
          context: context,
          builder: (context) => AlertDialog(
            title: const Text('Enregistrement refusé'),
            content: SelectableText(e.message),
            actions: [
              TextButton(onPressed: () => Navigator.pop(context), child: const Text('Fermer')),
            ],
          ),
        );
      }
    } on NoamApiException catch (e) {
      if (mounted) _snack(e.message);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final draft = DraftScope.of(context);
    final s = widget.detail.summary;
    final runs = ref.watch(runsProvider).value;
    final mine = runs?.where((r) => r.strategy.id == s.id).toList();
    final used = _trialsUsed(runs);
    final maxTrials = ((draft.current['research'] as Json?)?['max_trials'] as num?)?.toInt();
    final version = draft.isModified && draft.targetVersion != draft.originalVersion
        ? 'v${draft.originalVersion} → v${draft.targetVersion}'
        : 'v${draft.originalVersion}';
    final count = draft.modifiedPaths.length;
    final api = ref.watch(noamApiProvider);
    final canSave = api.canSaveStrategies && s.contentHash != null;
    final hasErrors = draft.isModified && draft.issues.isNotEmpty;
    final meta = draft.current['meta'] as Json?;
    final newFamily = meta?['family'] != s.family;
    final newId = meta?['id'] != s.id;
    // D72: changing family (or id) is a new strategy, never an in-place save
    final identityChanged = newFamily || newId;
    final saveBlocker = !canSave
        ? 'L\'API factice n\'enregistre pas : lancer `noam serve`'
        : identityChanged
        ? 'Nouvelle famille ou nouvel identifiant : enregistrer comme nouvelle stratégie'
        : 'Corriger les erreurs avant d\'enregistrer';

    return PageFrame(
      children: [
        PageHeader(
          above: _Breadcrumb(id: s.id),
          title: (draft.current['meta'] as Json?)?['name'] as String? ?? s.name,
          titleSuffix: version,
          below: Text(
            'Réglez les paramètres ici : le fichier YAML est réécrit en même temps, sans '
            'avoir à l\'éditer.',
            style: TextStyle(color: c.muted),
          ),
          actions: [
            OutlinedButton(
              onPressed: draft.isModified ? draft.reset : null,
              child: const Text('Annuler les modifications'),
            ),
            OutlinedButton.icon(
              onPressed: () => _download(draft),
              icon: const Icon(Icons.download, size: 18),
              label: const Text('Télécharger le YAML'),
            ),
            if (canSave && draft.isModified)
              OutlinedButton(
                onPressed: _saving ? null : () => _saveAsNew(draft, familyChanges: newFamily),
                child: const Text('Enregistrer comme nouvelle stratégie…'),
              ),
            Tooltip(
              message: canSave && !identityChanged
                  ? 'Le backend valide puis enregistre une nouvelle version du fichier, '
                        'commentaires conservés'
                  : saveBlocker,
              child: FilledButton(
                onPressed: canSave && draft.isModified && !hasErrors && !identityChanged && !_saving
                    ? () => _save(draft)
                    : null,
                child: Text('Enregistrer en v${draft.targetVersion}'),
              ),
            ),
          ],
        ),
        if (newFamily)
          NoticeBanner(
            icon: Icons.warning_amber,
            child: Text(
              'Changer de famille (« ${s.family ?? '?'} » → « ${meta?['family'] ?? ''} ») crée une '
              'nouvelle stratégie : nouvel identifiant et README avec l\'hypothèse (D72). Son '
              'compteur d\'essais repart de zéro ; une variante de la même hypothèse reste dans '
              'sa famille, où chaque modification compte comme un essai.',
            ),
          ),
        if (draft.isModified)
          NoticeBanner(
            info: true,
            icon: Icons.edit_note,
            child: Text.rich(
              TextSpan(
                children: [
                  TextSpan(
                    text: count == 1 ? '1 paramètre modifié' : '$count paramètres modifiés',
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  if (used != null && maxTrials != null)
                    TextSpan(
                      text:
                          ' · un backtest sur la période de test comptera l\'essai '
                          'n° ${used + 1} sur $maxTrials de la famille',
                    ),
                ],
              ),
            ),
          ),
        _Tabs(
          index: _tab,
          labels: ['Réglages', 'YAML complet', 'Runs (${mine?.length ?? '…'})'],
          onSelect: (i) => setState(() => _tab = i),
        ),
        switch (_tab) {
          0 => ResponsiveRow(
            flex: const [3, 2],
            minWidths: const [520, 340],
            children: [
              Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 16,
                children: [
                  for (final key in draft.schema.properties.keys)
                    _Section(
                      sectionKey: key,
                      open: _open.contains(key),
                      onToggle: () =>
                          setState(() => _open.contains(key) ? _open.remove(key) : _open.add(key)),
                    ),
                ],
              ),
              Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 16,
                children: [
                  const _DiffPanel(),
                  _GuardsPanel(trialsUsed: used),
                ],
              ),
            ],
          ),
          1 => _YamlPanel(detail: widget.detail),
          _ => Panel(
            child: mine == null
                ? const Center(child: CircularProgressIndicator())
                : mine.isEmpty
                ? const Text('Aucun run pour cette stratégie.')
                : RunsTable(runs: mine),
          ),
        },
      ],
    );
  }
}

/// The tabs of the mock-up: a row of buttons, the selected one underlined.
class _Tabs extends StatelessWidget {
  const _Tabs({required this.index, required this.labels, required this.onSelect});

  final int index;
  final List<String> labels;
  final ValueChanged<int> onSelect;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return Container(
      decoration: BoxDecoration(
        border: Border(bottom: BorderSide(color: c.line)),
      ),
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(
          children: [
            for (var i = 0; i < labels.length; i++)
              Semantics(
                selected: i == index,
                button: true,
                child: InkWell(
                  onTap: () => onSelect(i),
                  child: Container(
                    constraints: const BoxConstraints(minHeight: 44),
                    padding: const EdgeInsets.symmetric(horizontal: 14),
                    alignment: Alignment.center,
                    decoration: BoxDecoration(
                      border: Border(
                        bottom: BorderSide(
                          color: i == index ? c.accent : Colors.transparent,
                          width: 2,
                        ),
                      ),
                    ),
                    child: Text(
                      labels[i],
                      style: TextStyle(
                        fontSize: 14,
                        color: i == index ? c.text : c.muted,
                        fontWeight: i == index ? FontWeight.w600 : FontWeight.w400,
                      ),
                    ),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}

/// A section of the file (`funnel`, `entry`…): its summary when folded, its
/// generated form when unfolded.
class _Section extends StatelessWidget {
  const _Section({required this.sectionKey, required this.open, required this.onToggle});

  final String sectionKey;
  final bool open;
  final VoidCallback onToggle;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final draft = DraftScope.of(context);
    final node = draft.schema.properties[sectionKey]!;
    final modified = draft.modifiedCountAt([sectionKey]);
    final issues = draft.issues.where((i) => i.path.isNotEmpty && i.path.first == sectionKey);
    return Panel(
      title: sectionLabels[sectionKey] ?? sectionKey,
      trailing: Wrap(
        spacing: 10,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Text(sectionKey, style: context.mono.copyWith(fontSize: 12, color: c.muted)),
          if (modified > 0) ModifiedTag(count: modified),
          if (issues.isNotEmpty)
            Text(
              issues.length == 1 ? '1 problème' : '${issues.length} problèmes',
              style: TextStyle(fontSize: 12, color: c.loss, fontWeight: FontWeight.w600),
            ),
          OutlinedButton(
            onPressed: onToggle,
            style: OutlinedButton.styleFrom(minimumSize: const Size(64, 36)),
            child: Text(open ? 'Replier' : 'Régler'),
          ),
        ],
      ),
      child: open
          ? SchemaEditor(node: node, path: [sectionKey], name: sectionKey)
          : Text(
              summarize(draft.current[sectionKey]),
              style: TextStyle(fontSize: 13, color: c.muted),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
    );
  }
}

/// The changes of the YAML against the file: removed lines with `−`, added with `+`.
class _DiffPanel extends StatelessWidget {
  const _DiffPanel();

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final draft = DraftScope.of(context);
    final valid = draft.issues.isEmpty;
    final hunks = draft.isModified
        ? diffHunks(diffLines(draft.originalYaml, draft.outputYaml))
        : const <DiffLine?>[];
    final mono = context.mono.copyWith(fontSize: 12, height: 1.5);
    return Panel(
      title: 'YAML généré · changements',
      trailing: Text(
        valid
            ? '✓ valide'
            : '✗ ${draft.issues.length} problème${draft.issues.length > 1 ? 's' : ''}',
        style: TextStyle(
          fontSize: 12,
          color: valid ? c.accent : c.loss,
          fontWeight: FontWeight.w600,
        ),
      ),
      child: hunks.isEmpty
          ? Text(
              'Aucun changement : le YAML est celui du fichier.',
              style: TextStyle(fontSize: 13, color: c.muted),
            )
          : Container(
              decoration: BoxDecoration(color: c.bg, borderRadius: NoamTokens.borderRadius),
              padding: const EdgeInsets.symmetric(vertical: 8),
              child: SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    for (final line in hunks)
                      if (line == null)
                        Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 10),
                          child: Text('  ⋯', style: mono.copyWith(color: c.muted)),
                        )
                      else
                        Container(
                          color: switch (line.kind) {
                            DiffKind.removed => c.loss.withValues(alpha: 0.14),
                            DiffKind.added => c.accent.withValues(alpha: 0.14),
                            DiffKind.same => null,
                          },
                          padding: const EdgeInsets.symmetric(horizontal: 10),
                          child: Text(
                            '${switch (line.kind) {
                              DiffKind.removed => '−',
                              DiffKind.added => '+',
                              DiffKind.same => ' ',
                            }} ${line.text}',
                            style: mono.copyWith(
                              color: switch (line.kind) {
                                DiffKind.removed => c.loss,
                                DiffKind.added => c.accent,
                                DiffKind.same => c.muted,
                              },
                            ),
                          ),
                        ),
                  ],
                ),
              ),
            ),
    );
  }
}

class _GuardsPanel extends StatelessWidget {
  const _GuardsPanel({required this.trialsUsed});

  final int? trialsUsed;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final draft = DraftScope.of(context);
    final checks = strategyGuards(draft.output, issues: draft.issues, trialsUsed: trialsUsed);
    final issues = draft.issues;
    return Panel(
      title: 'Garde-fous',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 8,
        children: [
          for (final check in checks)
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              spacing: 8,
              children: [
                SizedBox(
                  width: 16,
                  child: Text(
                    switch (check.level) {
                      GuardLevel.ok => '✓',
                      GuardLevel.warning => '!',
                      GuardLevel.error => '✗',
                      GuardLevel.info => 'i',
                    },
                    style: context.mono.copyWith(
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                      color: switch (check.level) {
                        GuardLevel.ok => c.accent,
                        GuardLevel.warning || GuardLevel.error => c.loss,
                        GuardLevel.info => c.muted,
                      },
                    ),
                  ),
                ),
                Expanded(
                  child: Text(
                    check.text,
                    style: TextStyle(
                      fontSize: 13,
                      color: check.level == GuardLevel.info ? c.muted : c.text,
                    ),
                  ),
                ),
              ],
            ),
          if (issues.isNotEmpty) ...[
            const Divider(),
            for (final i in issues.take(8))
              Text.rich(
                TextSpan(
                  children: [
                    TextSpan(
                      text: formatPath(i.path),
                      style: context.mono.copyWith(fontSize: 12, color: c.loss),
                    ),
                    TextSpan(text: ' : ${i.message}'),
                  ],
                ),
                style: const TextStyle(fontSize: 12),
              ),
            if (issues.length > 8)
              Text(
                'et ${issues.length - 8} autres',
                style: TextStyle(fontSize: 12, color: c.muted),
              ),
          ],
        ],
      ),
    );
  }
}

/// The whole YAML: as it would be written, or the file as it is (with its comments).
class _YamlPanel extends StatefulWidget {
  const _YamlPanel({required this.detail});

  final StrategyDetail detail;

  @override
  State<_YamlPanel> createState() => _YamlPanelState();
}

class _YamlPanelState extends State<_YamlPanel> {
  bool _original = false;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final draft = DraftScope.of(context);
    final text = _original ? widget.detail.yaml : draft.outputYaml;
    return Panel(
      title: _original ? widget.detail.summary.path : 'YAML généré',
      trailing: SegmentedButton<bool>(
        showSelectedIcon: false,
        segments: const [
          ButtonSegment(value: false, label: Text('Généré')),
          ButtonSegment(value: true, label: Text('Fichier d\'origine')),
        ],
        selected: {_original},
        onSelectionChanged: (s) => setState(() => _original = s.single),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 12,
        children: [
          if (!_original)
            const NoticeBanner(
              info: true,
              child: Text(
                'Le YAML généré reprend les réglages, pas les commentaires du fichier '
                'd\'origine (références SPEC, notes) : à reporter à la main si besoin.',
              ),
            ),
          Container(
            decoration: BoxDecoration(color: c.bg, borderRadius: NoamTokens.borderRadius),
            padding: const EdgeInsets.all(12),
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: SelectableText(text, style: context.mono.copyWith(fontSize: 12, height: 1.5)),
            ),
          ),
        ],
      ),
    );
  }
}

/// Id and README of a new strategy; warns when the family changes (D72).
class _NewStrategyDialog extends StatefulWidget {
  const _NewStrategyDialog({
    required this.initialId,
    required this.initialReadme,
    required this.familyChanges,
    required this.family,
  });

  final String initialId;
  final String initialReadme;
  final bool familyChanges;
  final String family;

  @override
  State<_NewStrategyDialog> createState() => _NewStrategyDialogState();
}

class _NewStrategyDialogState extends State<_NewStrategyDialog> {
  late final _id = TextEditingController(text: widget.initialId);
  late final _readme = TextEditingController(text: widget.initialReadme);
  static final _identifier = RegExp(r'^[a-z][a-z0-9_]*$');

  @override
  void dispose() {
    _id.dispose();
    _readme.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    final validId = _identifier.hasMatch(_id.text);
    return AlertDialog(
      title: const Text('Enregistrer comme nouvelle stratégie'),
      content: SizedBox(
        width: 560,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 12,
            children: [
              if (widget.familyChanges)
                NoticeBanner(
                  icon: Icons.warning_amber,
                  child: Text(
                    'Nouvelle famille « ${widget.family} » : le compteur d\'essais repart de '
                    'zéro. Ne changez de famille que pour une hypothèse différente, écrite '
                    'ci-dessous (D72).',
                  ),
                )
              else
                Text(
                  'Même famille « ${widget.family} » : les essais de cette variante s\'ajoutent '
                  'à ceux de la famille.',
                  style: TextStyle(color: c.muted),
                ),
              TextField(
                controller: _id,
                decoration: InputDecoration(
                  labelText: 'Identifiant (nom du dossier strategies/…)',
                  errorText: validId ? null : 'snake_case : lettres minuscules, chiffres, _',
                ),
                onChanged: (_) => setState(() {}),
              ),
              TextField(
                controller: _readme,
                minLines: 6,
                maxLines: 12,
                onChanged: (_) => setState(() {}),
                decoration: const InputDecoration(
                  labelText: 'README.md : l\'hypothèse, écrite avant de tester',
                  alignLabelWithHint: true,
                ),
                style: context.mono.copyWith(fontSize: 13),
              ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Annuler')),
        FilledButton(
          onPressed: validId && _readme.text.trim().length >= 20
              ? () => Navigator.pop(context, (id: _id.text, readme: _readme.text))
              : null,
          child: const Text('Créer'),
        ),
      ],
    );
  }
}
