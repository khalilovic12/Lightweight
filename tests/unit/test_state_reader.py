"""Unit tests for state reader/writer."""

import pytest
from pathlib import Path

from finowl.domain.state import CostState, ResourcesState, ResourceStateCost
from finowl.ingestion.state_reader import load_state, write_state


def _make_state() -> CostState:
    return CostState(
        version="1.0",
        last_updated="2026-03-04T12:00:00Z",
        target="prod",
        tier="premium",
        total_monthly_cost=3500.00,
        resources=ResourcesState(
            jobs={"etl_job": ResourceStateCost(monthly_cost=2000.0)},
            pipelines={"dlt_pipeline": ResourceStateCost(monthly_cost=1500.0)},
        ),
    )


def test_write_then_read_returns_identical_state(tmp_path):
    path = tmp_path / "finowl_state.json"
    original = _make_state()
    write_state(original, path)
    loaded = load_state(path)
    assert loaded is not None
    assert loaded == original


def test_load_state_returns_none_when_file_absent(tmp_path):
    result = load_state(tmp_path / "nonexistent.json")
    assert result is None


def test_write_overwrites_existing_state(tmp_path):
    path = tmp_path / "finowl_state.json"
    state_v1 = _make_state()
    write_state(state_v1, path)

    state_v2 = CostState(
        version="1.0",
        last_updated="2026-03-05T08:00:00Z",
        target="prod",
        tier="premium",
        total_monthly_cost=4000.00,
        resources=ResourcesState(),
    )
    write_state(state_v2, path)

    loaded = load_state(path)
    assert loaded is not None
    assert loaded.total_monthly_cost == 4000.00
    assert loaded.last_updated == "2026-03-05T08:00:00Z"


def test_state_json_is_valid_json(tmp_path):
    import json
    path = tmp_path / "finowl_state.json"
    write_state(_make_state(), path)
    raw = path.read_text()
    parsed = json.loads(raw)
    assert parsed["version"] == "1.0"
    assert parsed["total_monthly_cost"] == 3500.0
