/// French names of the measures of the dataset (dictionary of ADR 0032, whose `text` gives the
/// full definition). A measure without a name here keeps the one of its column.
const _labels = {
  'imp_rise_adr': 'Hauteur de l\'impulsion',
  'imp_days': 'Durée de l\'impulsion',
  'imp_age': 'Âge du sommet',
  'imp_top_dist_adr': 'Distance au sommet',
  'chan_slope_adr': 'Pente du canal',
  'chan_width_adr': 'Largeur du canal',
  'range_to_imp': 'Amplitude / impulsion',
  'body_to_imp': 'Corps / impulsion',
  'nr4': 'NR4',
  'nr7': 'NR7',
  'inside_bar': 'Bougie intérieure',
  'vol_slope': 'Pente du volume',
  'vol_to_imp': 'Volume / impulsion',
  'vol_to_avg50': 'Volume / moyenne 50 j',
  'high_dist_adr': 'Distance au plus haut',
  'sma_dist_adr': 'Distance à la MM',
  'base_len': 'Durée de la base V2',
  'rs25': 'Force relative 25 j',
  'ext50': 'Extension sur la MM50',
  'adr20': 'ADR',
  'mom_rating': 'Momentum',
  'vix_close': 'VIX',
  'proxies_up': 'Proxys sur leur MM20',
  'spy_extension': 'Extension du SPY',
  'sa_vix': 'SA : VIX > 20',
  'sa_participation': 'SA : participation',
  'sa_extension': 'SA : SPY étendu',
  'note_d1': 'Note de séance',
  'sa_note': 'SA : note sous 1,5',
  'sa_unfavourable': 'Conditions SA défavorables',
  'sa_d1': 'SA',
  'breadth50': 'Largeur du marché',
  'hr03': 'Veille macro (HR-03)',
  'gap_pct': 'Gap d\'ouverture',
};

final _windowed = RegExp(r'^([a-z]+)(\d+)_(.+)$');

/// `chan5_slope_adr` is `chan_slope_adr` on 5 sessions; `gap_pct` has no window.
({String base, int? window}) splitMeasure(String column) => switch (_windowed.firstMatch(column)) {
  final m? => (base: '${m[1]}_${m[3]}', window: int.parse(m[2]!)),
  null => (base: column, window: null),
};

String measureLabel(String base) => _labels[base] ?? base;

const _pivots = {
  'pivot3': 'plus haut de 3 séances',
  'pivot5': 'plus haut de 5 séances',
  'pivot_base': 'haut de la base V2',
};

String pivotLabel(String key) => _pivots[key] ?? key;
