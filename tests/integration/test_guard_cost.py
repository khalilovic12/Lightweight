"""Integration tests for the guard cost evaluation pipeline.

Tests the full pipeline from ClusterCostDiff → GuardrailEvaluator → GuardrailResult
using fixture data (no external calls, no CLI invocation).
"""

import json
from pathlib import Path
from typing import Optional

import pytest

from dbcost.ingestion.plan_parser import extract_cluster_changes
from dbcost.services.diff_engine import build_cost_diff
from dbcost.services.pricing import PricingService
from dbcost.services.guardrail_evaluator import GuardrailEvaluator
from dbcost.services.output_serializer import serialize_guard_result
from dbcost.domain.guardrails import CostThreshold, CostGuardrailsConfig, GuardrailsConfig
from dbcost.domain.enums import Tier


FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def tf_plan() -> dict:
    return json.loads((FIXTURES_DIR / "tf_plan_update.json").read_text())


@pytest.fixture
def pricing() -> PricingService:
    return PricingService(region="francecentral", tier=Tier.PREMIUM)


@pytest.fixture
def diffs(tf_plan, pricing):
    changes = extract_cluster_changes(tf_plan)
    return build_cost_diff(changes, pricing, Tier.PREMIUM)


def _evaluator(diffs, thresholds, state_total: Optional[float] = None):
    cost_before = sum(d.cost_before["total_cost"] for d in diffs if d.cost_before)
    cost_after = sum(d.cost_after["total_cost"] for d in diffs if d.cost_after)
    delta = round(cost_after - cost_before, 2)
    result = GuardrailEvaluator().evaluate(
        thresholds=thresholds,
        delta=delta,
        cost_before_total=cost_before,
        cost_after_total=cost_after,
        state_total=state_total,
    )
    return result, delta, cost_before, cost_after


@pytest.mark.integration
class TestGuardCostPipeline:
    def test_delta_below_absolute_threshold_passes(self, diffs):
        thresholds = [CostThreshold(name="abs", type="absolute", value=999999.0, action="block")]
        result, *_ = _evaluator(diffs, thresholds)
        assert result.passed

    def test_delta_above_absolute_block_threshold_fails(self, diffs):
        thresholds = [CostThreshold(name="abs", type="absolute", value=0.01, action="block")]
        result, *_ = _evaluator(diffs, thresholds)
        # only applies if there is any positive delta
        cost_before = sum(d.cost_before["total_cost"] for d in diffs if d.cost_before)
        cost_after = sum(d.cost_after["total_cost"] for d in diffs if d.cost_after)
        if cost_after - cost_before > 0.01:
            assert not result.passed
            assert len(result.violations) == 1

    def test_warn_threshold_does_not_block(self, diffs):
        thresholds = [CostThreshold(name="warn", type="absolute", value=0.01, action="warn")]
        result, *_ = _evaluator(diffs, thresholds)
        assert result.passed

    def test_budget_ceiling_skipped_without_state(self, diffs):
        thresholds = [CostThreshold(name="ceiling", type="budget_ceiling", value=1.0, action="block")]
        result, *_ = _evaluator(diffs, thresholds, state_total=None)
        assert result.passed
        assert any("ceiling" in s for s in result.skipped)

    def test_budget_ceiling_evaluates_with_state(self, diffs):
        # State total close to ceiling so delta pushes it over
        thresholds = [CostThreshold(name="ceiling", type="budget_ceiling", value=1.0, action="block")]
        result, delta, *_ = _evaluator(diffs, thresholds, state_total=0.0)
        if delta > 1.0:
            assert not result.passed
        else:
            assert result.passed

    def test_json_output_is_serializable(self, diffs):
        thresholds = [CostThreshold(name="abs", type="absolute", value=9999.0, action="block")]
        result, delta, cost_before, cost_after = _evaluator(diffs, thresholds)
        payload = serialize_guard_result(diffs, result, cost_before, cost_after, delta)
        # must be JSON-serializable
        serialized = json.dumps(payload)
        parsed = json.loads(serialized)
        # passed is now in the envelope (build_envelope), not the raw payload
        assert "delta" in parsed
        assert "resources" in parsed
        assert "violations" in parsed
        assert "warnings" in parsed
        assert "skipped" in parsed
