/// Short name of a trigger type in the trades. A setup without a short name is shown as is;
/// `valueLabel` gives the long name, the one of the strategy screen.
const _setupLabels = {
  'opening_range_breakout': 'Cassure OR',
  'opening_range_breakdown': 'Cassure OR ↓',
  'level_breakout': 'Cassure niveau',
  'level_breakdown': 'Cassure niveau ↓',
  'daily_level_break': 'Niveau daily',
};

String setupLabel(String setup) => _setupLabels[setup] ?? setup;

bool hasSetupLabel(String setup) => _setupLabels.containsKey(setup);
