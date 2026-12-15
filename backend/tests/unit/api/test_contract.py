"""The fixtures of the application (app/assets/fixtures/api) follow the API's models.

They are the contract the screens were built on (P1-15, P1-16). The fixtures are the
illustrative JSON files of the repository, not market data.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from noam.api import schemas as s
from noam.settings import REPO_ROOT

FIXTURES = REPO_ROOT / "app" / "assets" / "fixtures" / "api"
OPENAPI = REPO_ROOT / "app" / "openapi.json"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


CASES: list[tuple[str, type[BaseModel]]] = [
    ("runs.json", s.RunList),
    ("runs/*[0-9].json", s.RunDetail),
    ("runs/*.trades.json", s.TradeList),
    ("runs/*.equity.json", s.EquityCurve),
    ("runs/*.funnel.json", s.FunnelStats),
    ("runs/*.verdict.json", s.RunVerdict),
    ("strategies.json", s.StrategyList),
    ("strategies/*.json", s.StrategyDetail),
    ("strategies/*.sensitivity.json", s.FunnelSensitivity),
    ("market/sessions.json", s.MarketSessions),
    ("market/sessions/*.json", s.MarketSession),
    ("instruments.json", s.InstrumentList),
    ("instruments/*.json", s.InstrumentDetail),
    ("instruments/*.bars_*.json", s.BarSeries),
    ("data/status.json", s.DataStatus),
    ("lab/days/*.json", s.LabDay),
    ("lab/review/*.json", s.ReviewCharts),
]


@pytest.mark.parametrize(("pattern", "model"), CASES, ids=[c[0] for c in CASES])
def test_fixtures_follow_the_api_models(pattern: str, model: type[BaseModel]) -> None:
    # `{id}.json` only for the detail patterns (`{id}.sensitivity.json` is another resource)
    detail = pattern.endswith("/*.json")
    files = sorted(f for f in FIXTURES.glob(pattern) if not detail or f.name.count(".") == 1)
    assert files, pattern
    for f in files:
        model.model_validate(_load(f))


def test_the_exported_openapi_is_up_to_date() -> None:
    """`noam openapi` was run after the last change of the API (source of the Dart client)."""
    import tempfile

    from noam.api.app import ApiConfig, create_app

    with tempfile.TemporaryDirectory() as tmp:
        current = create_app(ApiConfig(data_root=Path(tmp), db_url="sqlite://")).openapi()
    assert OPENAPI.is_file(), "lancer : uv run noam openapi"
    assert _load(OPENAPI) == json.loads(json.dumps(current)), "relancer : uv run noam openapi"
