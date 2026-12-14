"""Merging an edited JSON document into a strategy YAML (ruamel round trip)."""

from __future__ import annotations

import copy
import shutil
from pathlib import Path
from typing import Any

import pytest

from noam.api.strategy_files import (
    apply_document,
    json_document,
    next_minor,
    read_strategy,
)
from noam.settings import REPO_ROOT

NOAM = "noam_breakout_long"
VERSION = str(read_strategy(REPO_ROOT / "strategies", NOAM).meta["version"])  # reference file


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copytree(REPO_ROOT / "strategies" / NOAM, tmp_path / NOAM)
    return tmp_path


def _changed_lines(a: str, b: str) -> list[tuple[str, str]]:
    return [(x, y) for x, y in zip(a.splitlines(), b.splitlines(), strict=True) if x != y]


def test_an_unchanged_document_gives_the_same_bytes(root: Path) -> None:
    f = read_strategy(root, NOAM)
    edited = apply_document(f, json_document(f.document))
    assert edited.text == f.text and not edited.changed and edited.version == VERSION


def test_a_shorthand_stays_a_shorthand(root: Path) -> None:
    path = root / NOAM / "strategy.yaml"
    text = path.read_text(encoding="utf-8")
    flow = '{ id: MOM-001, label: "Force relative", when: "RS25 > 0" }'
    assert flow in text
    path.write_text(text.replace(flow, '"RS25 > 0"'), encoding="utf-8", newline="\n")
    f = read_strategy(root, NOAM)
    doc = json_document(f.document)
    stages: list[Any] = f.document["funnel"]["stages"]
    i, k = next(
        (i, k)
        for i, st in enumerate(stages)
        if st.get("kind") == "filter"
        for k, c in enumerate(st["all"])
        if isinstance(c, str) and ">" in c
    )
    raw: str = stages[i]["all"][k]
    assert doc["funnel"]["stages"][i]["all"][k] == {"when": raw}  # written out in JSON
    doc["funnel"]["stages"][i]["all"][k] = {"when": raw.replace(">", ">=", 1)}
    edited = apply_document(f, doc)
    lines = _changed_lines(f.text, edited.text)
    # the version, then the criterion, still written as a plain string
    assert len(lines) == 2
    assert lines[1][1].lstrip().startswith(('- "', "- '", "- ")) and "when" not in lines[1][1]


def test_a_date_left_alone_is_not_quoted(root: Path) -> None:
    f = read_strategy(root, NOAM)
    doc = json_document(f.document)
    doc["research"]["periods"]["train"]["to"] = "2022-06-30"
    edited = apply_document(f, doc)
    lines = _changed_lines(f.text, edited.text)
    assert lines[-1][1].strip().startswith("train:") and "to: 2022-06-30" in lines[-1][1]
    assert edited.version == next_minor(VERSION)


def test_an_edited_version_is_kept(root: Path) -> None:
    f = read_strategy(root, NOAM)
    doc = copy.deepcopy(json_document(f.document))
    doc["meta"]["version"] = "1.0.0"
    doc["universe"]["price_min"] = 6
    assert apply_document(f, doc).version == "1.0.0"


def test_removing_a_list_item(root: Path) -> None:
    f = read_strategy(root, NOAM)
    doc = json_document(f.document)
    doc["universe"]["exclude"] = doc["universe"]["exclude"][:-1]
    edited = apply_document(f, doc)
    assert "preferred" not in edited.text.split("universe:")[1].split("regime:")[0]


def test_next_minor() -> None:
    assert next_minor("0.1.0") == "0.2.0" and next_minor("1.9.3") == "1.10.0"
    assert next_minor("v1") == "v1"
