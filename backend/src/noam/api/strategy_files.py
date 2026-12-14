"""Strategy files for the API: listing, JSON view, and saving an edited document into the
YAML without losing its comments (ruamel.yaml round trip; ADR 0019).

The application edits a JSON document (the file with its shorthands written out) and
sends it back whole. The server merges it into the parsed YAML: unchanged values keep
their node (quotes, folded text, comments), changed ones are replaced, and the lines that
did not change are copied from the original file byte for byte. The result is validated
like any strategy (schema, hard rules) before it replaces the file.
"""

from __future__ import annotations

import difflib
import io
import json
import re
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, cast

import yaml
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.scalarstring import ScalarString

from noam.research.registry import family_hash
from noam.strategy.validate import STRATEGY_FILE, Issue, content_hash, load_strategy

_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


class StrategyNotFound(LookupError):
    pass


class StrategyConflict(ValueError):
    """The file changed since the edit started (its content hash differs)."""


def strategy_ids(root: Path) -> list[str]:
    """Strategies of `root`; `_template` and `_drafts` are not loaded by the app (D32)."""
    if not root.is_dir():
        return []
    return sorted(
        d.name
        for d in root.iterdir()
        if d.is_dir() and not d.name.startswith("_") and (d / STRATEGY_FILE).is_file()
    )


def strategy_path(root: Path, strategy_id: str) -> Path:
    if strategy_id not in strategy_ids(root):
        raise StrategyNotFound(strategy_id)
    return root / strategy_id / STRATEGY_FILE


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def plain_document(text: str) -> dict[str, Any]:
    """The YAML as loaded by the engine (PyYAML), as a dict."""
    data: Any = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError("un dictionnaire est attendu")
    return {str(k): v for k, v in cast(dict[Any, Any], data).items()}


def json_document(document: dict[str, Any]) -> dict[str, Any]:
    """JSON view of a strategy: dates as ISO strings, shorthands written out (a criterion,
    a filter or a bonus written as a plain string becomes `{"when": ...}`)."""
    doc = cast(dict[str, Any], json.loads(json.dumps(document, default=_json_default)))

    def objects(items: Any) -> list[Any]:
        return [{"when": v} if isinstance(v, str) else v for v in cast(list[Any], items or [])]

    funnel = doc.get("funnel")
    if isinstance(funnel, dict):
        for stage in cast(list[Any], cast(dict[str, Any], funnel).get("stages") or []):
            if isinstance(stage, dict) and stage.get("kind") == "filter":
                s = cast(dict[str, Any], stage)
                s["all"] = objects(s.get("all"))
                if "bonus" in s:
                    s["bonus"] = objects(s["bonus"])
    entry = doc.get("entry")
    if isinstance(entry, dict) and "filters" in entry:
        e = cast(dict[str, Any], entry)
        e["filters"] = objects(e["filters"])
    return doc


def _json_default(value: Any) -> Any:
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"valeur non sérialisable : {type(value).__name__}")


@dataclass(frozen=True)
class StrategyFile:
    id: str
    path: Path
    text: str
    document: dict[str, Any]
    content_hash: str
    family_hash: str

    @property
    def meta(self) -> dict[str, Any]:
        return cast(dict[str, Any], self.document.get("meta") or {})


def read_strategy(root: Path, strategy_id: str) -> StrategyFile:
    path = strategy_path(root, strategy_id)
    text = read_text(path)
    document = plain_document(text)
    return StrategyFile(
        strategy_id, path, text, document, content_hash(document), family_hash(document)
    )


# --- merging an edited document into the YAML --------------------------------------------


def _yaml() -> YAML:
    y = YAML(typ="rt")
    y.preserve_quotes = True
    y.width = 4096
    y.indent(mapping=2, sequence=4, offset=2)
    return y


def _dump(data: Any) -> str:
    buf = io.StringIO()
    _yaml().dump(data, buf)
    return buf.getvalue()


def _same_scalar(node: Any, value: Any) -> bool:
    if isinstance(node, bool) or isinstance(value, bool):
        return type(node) is type(value) and node == value
    if isinstance(node, date) and isinstance(value, str):
        return node.isoformat() == value
    if isinstance(node, int | float) and isinstance(value, int | float):
        return float(node) == float(value)
    return node == value


def _new_scalar(node: Any, value: Any) -> Any:
    if isinstance(node, ScalarString) and isinstance(value, str):
        return type(node)(value)  # same quoting or block style
    if isinstance(node, date) and isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return value
    return value


def _merge(node: Any, value: Any) -> Any:
    if isinstance(node, CommentedMap) and isinstance(value, dict):
        new = cast(dict[str, Any], value)
        keys = {str(k): k for k in node}
        for text_key, key in keys.items():
            if text_key not in new:
                del node[key]
        for k, v in new.items():
            if k in keys:
                node[keys[k]] = _merge(node[keys[k]], v)
            else:
                node[k] = v
        return node
    if isinstance(node, CommentedSeq) and isinstance(value, list):
        items = cast(list[Any], value)
        for i, v in enumerate(items):
            if i < len(node):
                node[i] = _merge(node[i], v)
            else:
                node.append(v)
        del node[len(items) :]
        return node
    if isinstance(node, str) and isinstance(value, dict) and set(value) == {"when"}:
        return _merge(node, cast(dict[str, Any], value)["when"])  # keep the shorthand
    if isinstance(value, dict | list):
        return value
    return node if _same_scalar(node, value) else _new_scalar(node, value)


def _splice(original: str, before: str, after: str) -> str:
    """`after`, with the lines it shares with `before` taken from `original`.

    ruamel rewrites some unchanged lines (spaces inside `{ ... }`, aligned values); when
    `original` and `before` line up (same number of lines), every line that the edit did
    not touch is copied from `original`."""
    o, b, a = (
        original.splitlines(keepends=True),
        before.splitlines(keepends=True),
        after.splitlines(keepends=True),
    )
    if len(o) != len(b):
        return after
    out: list[str] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=b, b=a, autojunk=False).get_opcodes():
        out.extend(o[i1:i2] if tag == "equal" else a[j1:j2])
    return "".join(out)


def next_minor(version: str) -> str:
    """`0.1.0` → `0.2.0` (same rule as the application)."""
    m = _VERSION.match(version)
    return f"{m[1]}.{int(m[2]) + 1}.0" if m else version


@dataclass(frozen=True)
class Edited:
    text: str
    version: str
    changed: bool
    issues: list[Issue]

    @property
    def ok(self) -> bool:
        return not any(i.level == "error" for i in self.issues)


def apply_document(current: StrategyFile, document: dict[str, Any]) -> Edited:
    """The file with `document` merged in and validated. When the content changes and
    `meta.version` was not edited, the version goes to the next minor (§5.7)."""
    y = _yaml()
    data = y.load(current.text)
    before = _dump(data)
    merged = _merge(data, document)
    old_version = str(current.meta.get("version", ""))
    text = _splice(current.text, before, _dump(merged))
    changed = content_hash(plain_document(text)) != current.content_hash
    meta = merged.get("meta") if isinstance(merged, CommentedMap) else None
    if changed and isinstance(meta, CommentedMap) and str(meta.get("version")) == old_version:
        meta["version"] = next_minor(old_version)
        text = _splice(current.text, before, _dump(merged))
    issues = validate_text(current.id, text)
    version = str(plain_document(text).get("meta", {}).get("version", old_version))
    return Edited(text, version, changed, issues)


def validate_text(strategy_id: str, text: str) -> list[Issue]:
    """Schema and hard rules of a strategy text, as `load_strategy` checks a folder."""
    with tempfile.TemporaryDirectory(prefix="noam_strategy_") as tmp:
        folder = Path(tmp) / strategy_id
        folder.mkdir()
        (folder / STRATEGY_FILE).write_text(text, encoding="utf-8", newline="\n")
        return load_strategy(folder).issues


def save_document(
    root: Path, strategy_id: str, document: dict[str, Any], base_hash: str
) -> tuple[StrategyFile, Edited]:
    """Merge, validate, then replace the file. Nothing is written if the file changed
    since `base_hash`, if nothing changed, or if the result has errors."""
    current = read_strategy(root, strategy_id)
    if current.content_hash != base_hash:
        raise StrategyConflict(
            "le fichier a changé depuis le début de la modification : rechargez la stratégie"
        )
    edited = apply_document(current, document)
    if not edited.ok or not edited.changed:
        return current, edited
    tmp = current.path.with_suffix(".yaml.tmp")
    tmp.write_text(edited.text, encoding="utf-8", newline="\n")
    tmp.replace(current.path)
    return read_strategy(root, strategy_id), edited
