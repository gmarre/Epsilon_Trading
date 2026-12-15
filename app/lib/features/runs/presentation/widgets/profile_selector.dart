import 'package:material_ui/material_ui.dart';

import '../../../../core/api/models.dart';
import '../../../../core/theme/noam_colors.dart';

/// Name of a profile with its role (D77): the verdict reads the reference one only.
String profileLabel(RunProfile profile, {required bool reference}) =>
    '${profile.label} (${reference ? 'référence du verdict' : 'comparaison'})';

/// Choice of the profile shown: constant risk, or the defensive levels for comparison.
/// Segments side by side when there is room, stacked on a phone.
class ProfileSelector extends StatelessWidget {
  const ProfileSelector({
    super.key,
    required this.profiles,
    required this.reference,
    required this.selected,
    required this.onChanged,
  });

  final List<RunProfile> profiles;
  final RunProfile reference;
  final RunProfile selected;
  final ValueChanged<RunProfile> onChanged;

  @override
  Widget build(BuildContext context) {
    final c = context.noam;
    return LayoutBuilder(
      builder: (context, constraints) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 6,
        children: [
          Semantics(
            container: true,
            label: 'Profil affiché',
            child: SegmentedButton<RunProfile>(
              direction: constraints.maxWidth < 560 ? Axis.vertical : Axis.horizontal,
              showSelectedIcon: false,
              segments: [
                for (final p in profiles)
                  ButtonSegment(
                    value: p,
                    label: Text(profileLabel(p, reference: p == reference)),
                  ),
              ],
              selected: {selected},
              onSelectionChanged: (s) => onChanged(s.single),
            ),
          ),
          if (selected != reference)
            Text(
              'Mêmes signaux, taille réduite par les paliers défensifs. Le verdict ne lit pas '
              'ce profil (D77).',
              style: TextStyle(fontSize: 12, color: c.muted),
            ),
        ],
      ),
    );
  }
}
