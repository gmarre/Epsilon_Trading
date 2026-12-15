"""P1-07: strategy schema, loader and validator."""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from noam.features.expr.syntax import parse
from noam.settings import REPO_ROOT
from noam.strategy.hard_rules import HardRules, check_account_rules, load_hard_rules
from noam.strategy.schema import SECTIONS, json_schema
from noam.strategy.validate import Loaded, load_strategy, lookback, resolve_path

TEMPLATE = REPO_ROOT / "strategies" / "_template"
QQQ_SHORT = REPO_ROOT / "strategies" / "_drafts" / "qqq_bear_short"
NOAM = REPO_ROOT / "strategies" / "noam_breakout_long"
NOAM_V2 = REPO_ROOT / "strategies" / "_drafts" / "noam_breakout_long_v2"

Doc = dict[str, Any]


@pytest.fixture(scope="module")
def hard() -> HardRules:
    return load_hard_rules()


def _doc(folder: Path) -> Doc:
    return yaml.safe_load((folder / "strategy.yaml").read_text(encoding="utf-8"))


def _write(tmp_path: Path, doc: Doc) -> Path:
    folder = tmp_path / str(doc["meta"]["id"])
    folder.mkdir(parents=True)
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    (folder / "strategy.yaml").write_text(text, encoding="utf-8")
    return folder


def _load(
    tmp_path: Path, hard: HardRules, edit: Callable[[Doc], None], base: Path = TEMPLATE
) -> Loaded:
    doc = copy.deepcopy(_doc(base))
    edit(doc)
    return load_strategy(_write(tmp_path, doc), hard)


def _errors(loaded: Loaded) -> dict[str, str]:
    return {i.where: i.message for i in loaded.issues if i.level == "error"}


# --- valid documents ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "folder",
    [TEMPLATE, QQQ_SHORT, NOAM, NOAM_V2],
    ids=["template", "qqq_short", "noam", "noam_v2"],
)
def test_repository_strategies_are_valid(folder: Path, hard: HardRules) -> None:
    loaded = load_strategy(folder, hard)
    assert loaded.ok, [str(i) for i in loaded.issues]
    assert loaded.strategy is not None
    periods = loaded.strategy.research.periods
    assert periods.warmup_sessions == 252
    assert [(n, p.start.year, p.end.year) for n, p in periods.named()] == [
        ("train", 2018, 2022),
        ("test", 2023, 2024),
        ("validation", 2025, 2026),
    ]
    assert len(loaded.content_hash) == 64


def test_the_template_id_mismatch_is_tolerated_but_not_elsewhere(
    tmp_path: Path, hard: HardRules
) -> None:
    def rename(d: Doc) -> None:
        d["meta"]["id"] = "other"

    doc = copy.deepcopy(_doc(TEMPLATE))
    rename(doc)
    folder = tmp_path / "not_other"
    folder.mkdir(parents=True)
    (folder / "strategy.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    assert "meta.id" in _errors(load_strategy(folder, hard))


def test_the_content_hash_ignores_comments_and_layout(tmp_path: Path, hard: HardRules) -> None:
    rewritten = _load(tmp_path, hard, lambda d: None)
    original = load_strategy(TEMPLATE, hard)
    assert rewritten.content_hash == original.content_hash


# --- invalid documents --------------------------------------------------------------------


def test_a_missing_section_is_refused(tmp_path: Path, hard: HardRules) -> None:
    loaded = _load(tmp_path, hard, lambda d: d.pop("management"))
    assert not loaded.ok
    assert "section absente" in _errors(loaded)["management"]


def test_sections_out_of_order_are_refused(tmp_path: Path, hard: HardRules) -> None:
    def swap(d: Doc) -> None:
        research = d.pop("research")
        items = list(d.items())
        d.clear()
        d["research"] = research
        d.update(items)

    loaded = _load(tmp_path, hard, swap)
    assert any("désordre" in m for m in _errors(loaded).values())
    assert list(SECTIONS)[-1] == "research"


def test_an_unknown_key_is_refused(tmp_path: Path, hard: HardRules) -> None:
    loaded = _load(tmp_path, hard, lambda d: d["risk"].update(leverage=2))
    assert _errors(loaded)["risk.leverage"] == "clé inconnue"


def test_overlapping_periods_are_refused(tmp_path: Path, hard: HardRules) -> None:
    def overlap(d: Doc) -> None:
        d["research"]["periods"]["test"]["from"] = "2022-06-01"

    loaded = _load(tmp_path, hard, overlap)
    assert "les périodes train et test se chevauchent" in _errors(loaded)["research.periods"]


def test_the_old_holdout_period_is_refused(tmp_path: Path, hard: HardRules) -> None:
    def old(d: Doc) -> None:
        p = d["research"]["periods"]
        p["holdout"] = p.pop("validation")

    errors = _errors(_load(tmp_path, hard, old))
    assert errors["research.periods.holdout"] == "clé inconnue"
    assert errors["research.periods.validation"] == "clé obligatoire absente"


def test_a_period_ending_before_it_starts_is_refused(tmp_path: Path, hard: HardRules) -> None:
    def reverse(d: Doc) -> None:
        d["research"]["periods"]["train"] = {"from": "2022-12-31", "to": "2018-01-01"}

    assert "précède son début" in _errors(_load(tmp_path, hard, reverse))["research.periods.train"]


def test_a_warmup_shorter_than_the_longest_window_is_refused(
    tmp_path: Path, hard: HardRules
) -> None:
    def short(d: Doc) -> None:
        d["research"]["periods"]["warmup_sessions"] = 100

    message = _errors(_load(tmp_path, hard, short))["research.periods.warmup_sessions"]
    assert "200" in message


def test_an_intraday_field_in_the_funnel_is_refused(tmp_path: Path, hard: HardRules) -> None:
    loaded = _load(tmp_path, hard, lambda d: d["funnel"]["stages"][1]["all"].append("price > VWAP"))
    assert "funnel.stages[1].all[2]" in _errors(loaded)


def test_criteria_take_an_id_or_get_one_from_their_stage(tmp_path: Path, hard: HardRules) -> None:
    def ids(d: Doc) -> None:
        d["funnel"]["stages"][1]["all"].append({"id": "ADR-MIN", "when": "ADR20 > 3"})
        d["funnel"]["stages"][1]["bonus"] = ["RSI14 > 60"]
        d["funnel"]["stages"][2]["by"] = ["-BONUS", "-PERF63", "instrument_id"]

    loaded = _load(tmp_path, hard, ids)
    assert loaded.ok, [str(i) for i in loaded.issues]
    assert loaded.strategy is not None
    stage = loaded.strategy.funnel.stages[1]
    assert [cid for cid, _ in stage.criteria()] == ["structure.1", "structure.2", "ADR-MIN"]  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType, reportUnknownVariableType]


def test_a_bad_criterion_is_located_by_its_when(tmp_path: Path, hard: HardRules) -> None:
    def bad(d: Doc) -> None:
        d["funnel"]["stages"][1]["all"].append({"id": "X1", "when": "price > VWAP"})

    assert "funnel.stages[1].all[2].when" in _errors(_load(tmp_path, hard, bad))


def test_duplicate_criterion_ids_are_refused(tmp_path: Path, hard: HardRules) -> None:
    def twice(d: Doc) -> None:
        d["funnel"]["stages"][1]["all"] = [
            {"id": "A1", "when": "C > AVGC50"},
            {"id": "A1", "when": "ADR20 >= 4"},
        ]

    errors = _errors(_load(tmp_path, hard, twice))
    assert any("critère en double : A1" in m for m in errors.values()), errors


def test_a_value_where_a_condition_is_expected_is_refused(tmp_path: Path, hard: HardRules) -> None:
    loaded = _load(tmp_path, hard, lambda d: d["entry"]["filters"].append("VWAP"))
    assert "entry.filters[1]" in _errors(loaded)


def test_an_unknown_reference_symbol_is_refused(tmp_path: Path, hard: HardRules) -> None:
    def tlt(d: Doc) -> None:
        d["regime"]["conditions"]["bonds"] = "TLT.C > TLT.AVGC20"

    assert "regime.conditions.bonds" in _errors(_load(tmp_path, hard, tlt))


def test_an_unknown_trigger_type_is_refused(tmp_path: Path, hard: HardRules) -> None:
    def unknown(d: Doc) -> None:
        d["entry"]["triggers"][0]["type"] = "moon_breakout"

    errors = _errors(_load(tmp_path, hard, unknown))
    assert any("moon_breakout" in m and "inconnu" in m for m in errors.values()), errors


def test_a_trigger_on_an_undeclared_level_is_refused(tmp_path: Path, hard: HardRules) -> None:
    def level(d: Doc) -> None:
        d["entry"]["triggers"][0]["level"] = "nowhere"

    assert "entry.triggers[0].level" in _errors(_load(tmp_path, hard, level))


def test_an_opening_range_above_an_undeclared_level_is_refused(
    tmp_path: Path, hard: HardRules
) -> None:
    def level(d: Doc) -> None:
        d["entry"]["triggers"][0]["above_level"] = "nowhere"

    assert "entry.triggers[0].above_level" in _errors(_load(tmp_path, hard, level, base=NOAM))


def test_level_only_against_a_gap_needs_a_level(tmp_path: Path, hard: HardRules) -> None:
    def bare(d: Doc) -> None:
        del d["entry"]["triggers"][0]["above_level"]

    errors = _errors(_load(tmp_path, hard, bare, base=NOAM))
    assert any("level_only demande `above_level`" in m for m in errors.values()), errors


def test_entry_filters_take_an_id(tmp_path: Path, hard: HardRules) -> None:
    loaded = _load(
        tmp_path / "a", hard, lambda d: d["entry"]["filters"].append("PRICE > LOD"), NOAM_V2
    )
    assert loaded.strategy is not None
    ids = [fid for fid, _ in loaded.strategy.entry.named_filters()]
    assert ids == ["ENT-004", "ENT-002", "ENT-003", "entry.4"]

    def bad(d: Doc) -> None:
        d["entry"]["filters"][0]["when"] = "C > VWAP AND sma(PRICE, 3) > 1"

    assert "entry.filters[0].when" in _errors(_load(tmp_path / "b", hard, bad, base=NOAM_V2))

    def twice(d: Doc) -> None:
        d["entry"]["filters"][1]["id"] = "ENT-004"

    errors = _errors(_load(tmp_path / "c", hard, twice, base=NOAM_V2))
    assert any("filtre d'entrée en double : ENT-004" in m for m in errors.values()), errors


def test_entry_filter_notes_are_checked(tmp_path: Path, hard: HardRules) -> None:
    loaded = _load(tmp_path / "a", hard, lambda d: None, NOAM_V2)
    assert loaded.strategy is not None
    notes = loaded.strategy.entry.named_filters()[1][1].notes  # ENT-002 (D69)
    assert [(n.id, n.when) for n in notes] == [("cap_unknown", "NOT known(MKT_CAP)")]

    def bad(d: Doc) -> None:
        d["entry"]["filters"][1]["notes"][0]["when"] = "MKT_CAP"  # a value, not a condition

    assert "entry.filters[1].notes[0].when" in _errors(
        _load(tmp_path / "b", hard, bad, base=NOAM_V2)
    )


def test_a_bad_order_band_is_refused(tmp_path: Path, hard: HardRules) -> None:
    def band(d: Doc) -> None:
        d["execution"]["entry_order"]["band"] = "min(0.001 * trigger, 0.1 * ATR14)"

    errors = _errors(_load(tmp_path, hard, band))
    assert "ATR14" in errors.get("execution.entry_order.band", ""), errors


def test_regime_outcomes_must_cover_every_count(tmp_path: Path, hard: HardRules) -> None:
    def gap(d: Doc) -> None:
        del d["regime"]["outcomes"]["1"]

    errors = _errors(_load(tmp_path, hard, gap))
    assert any(w.startswith("regime") and "sans trou" in m for w, m in errors.items()), errors


def test_a_short_with_a_long_stop_is_refused(tmp_path: Path, hard: HardRules) -> None:
    def lod(d: Doc) -> None:
        d["entry"]["initial_stop"] = {"type": "lod", "buffer_ticks": 1}

    assert "entry.initial_stop" in _errors(_load(tmp_path, hard, lod, base=QQQ_SHORT))


def test_a_long_with_a_short_trigger_is_refused(tmp_path: Path, hard: HardRules) -> None:
    def breakdown(d: Doc) -> None:
        d["entry"]["triggers"][0]["type"] = "level_breakdown"

    assert "entry.triggers[0]" in _errors(_load(tmp_path, hard, breakdown))


def test_a_bad_tunable_path_is_refused(tmp_path: Path, hard: HardRules) -> None:
    def tunable(d: Doc) -> None:
        d["research"]["tunable"] = [
            {"path": "funnel.stages[9].all[0]", "values": ["C > 1", "C > 2"]}
        ]

    assert "research.tunable[0].path" in _errors(_load(tmp_path, hard, tunable))


def test_scope_and_universe_must_agree(tmp_path: Path, hard: HardRules) -> None:
    loaded = _load(tmp_path, hard, lambda d: d["meta"].update(scope="mono"))
    assert any("mono" in m for m in _errors(loaded).values())


def test_a_loosened_hard_rule_is_refused(tmp_path: Path, hard: HardRules) -> None:
    def loosen(d: Doc) -> None:
        d["account_rules"] = {"enabled": True, "max_new_positions_per_session": 5}

    message = _errors(_load(tmp_path, hard, loosen))[
        "account_rules.max_new_positions_per_session.max_new"
    ]
    assert "assouplit" in message and "HR-02" in message


def test_a_tightened_hard_rule_is_accepted(tmp_path: Path, hard: HardRules) -> None:
    def tighten(d: Doc) -> None:
        d["account_rules"] = {
            "enabled": True,
            "max_new_positions_per_session": 2,
            "HR-04": {"days": 5},
        }

    loaded = _load(tmp_path, hard, tighten)
    assert loaded.ok, [str(i) for i in loaded.issues]


def test_a_missing_file_and_bad_yaml_are_reported(tmp_path: Path, hard: HardRules) -> None:
    assert "fichier introuvable" in str(load_strategy(tmp_path, hard).issues[0])
    (tmp_path / "strategy.yaml").write_text("meta: [", encoding="utf-8")
    assert "YAML illisible" in str(load_strategy(tmp_path, hard).issues[0])


# --- hard rules ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "where"),
    [
        ({"max_risky_trades": {"max_risky": 3}}, "account_rules.max_risky_trades.max_risky"),
        ({"HR-03": {"events": ["FOMC"]}}, "account_rules.HR-03.events"),
        ({"HR-04": {"unknown_date_blocks": True, "days": 2}}, "account_rules.HR-04.days"),
        ({"HR-05": {"adr_multiple": 0.1}}, "account_rules.HR-05.adr_multiple"),
        ({"HR-02": {"enabled": False}}, "account_rules.HR-02"),
        ({"HR-99": 1}, "account_rules.HR-99"),
        ({"HR-04": 5}, "account_rules.HR-04"),
    ],
)
def test_every_loosening_is_refused(hard: HardRules, overrides: dict[str, Any], where: str) -> None:
    assert where in dict(check_account_rules(overrides, hard))


def test_stricter_values_pass(hard: HardRules) -> None:
    stricter = {
        "HR-01": {"max_risky": 1, "free_if_all_stops_at_or_above_entry": False},
        "HR-03": {"block_event_day": True},
        "HR-04": {"unknown_date_blocks": True, "proxy_blackout_days": 10},
    }
    assert check_account_rules(stricter, hard) == []


def test_the_repository_hard_rules_load(hard: HardRules) -> None:
    assert [r.id for r in hard.rules] == ["HR-01", "HR-02", "HR-03", "HR-04", "HR-05"]


# --- helpers ------------------------------------------------------------------------------


def test_lookback_of_a_base_with_an_expression_as_range() -> None:
    assert lookback(parse("base_len(5, 25, least(4 * ADR20, 35))")) == 25 + 20 + 20
    assert lookback(parse("base_len(5, 25, 15, 30, 15)")) == 25 + 30 + 20


def test_resolve_path() -> None:
    doc = {"funnel": {"stages": [{"all": ["a", "b"]}]}}
    assert resolve_path(doc, "funnel.stages[0].all[1]") == "b"
    with pytest.raises((KeyError, IndexError, TypeError)):
        resolve_path(doc, "funnel.stages[1]")


def test_the_json_schema_lists_the_three_periods() -> None:
    schema = json_schema()
    periods = schema["$defs"]["Periods"]["properties"]
    assert set(periods) == {"warmup_sessions", "train", "test", "validation"}
    assert schema["$defs"]["Period"]["required"] == ["from", "to"]
