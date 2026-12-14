/// Kind of a line of a diff.
enum DiffKind { same, removed, added }

class DiffLine {
  const DiffLine(this.kind, this.text);

  final DiffKind kind;
  final String text;
}

/// Line diff of [before] and [after] (longest common subsequence), removals before
/// additions within a change.
List<DiffLine> diffLines(String before, String after) {
  final a = _lines(before);
  final b = _lines(after);
  final n = a.length, m = b.length;
  // lcs[i][j]: length of the LCS of a[i:] and b[j:].
  final lcs = List.generate(n + 1, (_) => List<int>.filled(m + 1, 0));
  for (var i = n - 1; i >= 0; i--) {
    for (var j = m - 1; j >= 0; j--) {
      lcs[i][j] = a[i] == b[j]
          ? lcs[i + 1][j + 1] + 1
          : (lcs[i + 1][j] >= lcs[i][j + 1] ? lcs[i + 1][j] : lcs[i][j + 1]);
    }
  }
  final out = <DiffLine>[];
  var i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] == b[j]) {
      out.add(DiffLine(DiffKind.same, a[i]));
      i++;
      j++;
    } else if (lcs[i + 1][j] >= lcs[i][j + 1]) {
      out.add(DiffLine(DiffKind.removed, a[i++]));
    } else {
      out.add(DiffLine(DiffKind.added, b[j++]));
    }
  }
  while (i < n) {
    out.add(DiffLine(DiffKind.removed, a[i++]));
  }
  while (j < m) {
    out.add(DiffLine(DiffKind.added, b[j++]));
  }
  return out;
}

/// The changed lines with [context] unchanged lines around each change; `null`
/// entries mark the elided stretches.
List<DiffLine?> diffHunks(List<DiffLine> diff, {int context = 2}) {
  final keep = List<bool>.filled(diff.length, false);
  for (var k = 0; k < diff.length; k++) {
    if (diff[k].kind == DiffKind.same) continue;
    for (var c = k - context; c <= k + context; c++) {
      if (c >= 0 && c < diff.length) keep[c] = true;
    }
  }
  final out = <DiffLine?>[];
  for (var k = 0; k < diff.length; k++) {
    if (keep[k]) {
      out.add(diff[k]);
    } else if (out.isNotEmpty && out.last != null) {
      out.add(null);
    }
  }
  if (out.isNotEmpty && out.last == null) out.removeLast();
  return out;
}

List<String> _lines(String text) {
  final lines = text.split('\n');
  if (lines.isNotEmpty && lines.last.isEmpty) lines.removeLast();
  return lines;
}
