"""Unit tests for GuardrailEvaluator."""

import pytest
from dbcost.domain.guardrails import CostThreshold
from dbcost.services.guardrail_evaluator import GuardrailEvaluator, GuardrailResult


def _threshold(name, type_, value, action):
    return CostThreshold(name=name, type=type_, value=value, action=action)


class TestAbsoluteThreshold:
    def test_triggers_when_delta_exceeds_value(self):
        t = _threshold("max-delta", "absolute", 100.0, "block")
        result = GuardrailEvaluator().evaluate([t], delta=150.0, cost_before_total=1000.0, cost_after_total=1150.0, state_total=None)
        assert not result.passed
        assert len(result.violations) == 1
        assert result.violations[0].actual == 150.0

    def test_passes_when_delta_at_limit(self):
        t = _threshold("max-delta", "absolute", 100.0, "block")
        result = GuardrailEvaluator().evaluate([t], delta=100.0, cost_before_total=1000.0, cost_after_total=1100.0, state_total=None)
        assert result.passed
        assert result.violations == []

    def test_warn_action_does_not_block(self):
        t = _threshold("warn-delta", "absolute", 50.0, "warn")
        result = GuardrailEvaluator().evaluate([t], delta=80.0, cost_before_total=500.0, cost_after_total=580.0, state_total=None)
        assert result.passed
        assert result.violations == []
        assert len(result.warnings) == 1


class TestPercentageThreshold:
    def test_triggers_when_percentage_exceeds_value(self):
        t = _threshold("pct-20", "percentage", 20.0, "block")
        result = GuardrailEvaluator().evaluate([t], delta=300.0, cost_before_total=1000.0, cost_after_total=1300.0, state_total=None)
        assert not result.passed
        assert result.violations[0].actual == 30.0  # 300/1000 * 100

    def test_skips_when_cost_before_is_zero(self):
        t = _threshold("pct-20", "percentage", 20.0, "block")
        result = GuardrailEvaluator().evaluate([t], delta=100.0, cost_before_total=0.0, cost_after_total=100.0, state_total=None)
        assert result.passed
        assert len(result.skipped) == 1
        assert "pct-20" in result.skipped[0]

    def test_passes_when_percentage_at_limit(self):
        t = _threshold("pct-20", "percentage", 20.0, "block")
        result = GuardrailEvaluator().evaluate([t], delta=200.0, cost_before_total=1000.0, cost_after_total=1200.0, state_total=None)
        assert result.passed


class TestBudgetCeilingThreshold:
    def test_triggers_when_state_plus_delta_exceeds_ceiling(self):
        t = _threshold("ceiling", "budget_ceiling", 5000.0, "block")
        result = GuardrailEvaluator().evaluate([t], delta=500.0, cost_before_total=4000.0, cost_after_total=4500.0, state_total=4600.0)
        assert not result.passed
        assert result.violations[0].actual == 5100.0  # 4600 + 500

    def test_skips_when_state_total_is_none(self):
        t = _threshold("ceiling", "budget_ceiling", 5000.0, "block")
        result = GuardrailEvaluator().evaluate([t], delta=500.0, cost_before_total=4000.0, cost_after_total=4500.0, state_total=None)
        assert result.passed
        assert len(result.skipped) == 1

    def test_passes_when_state_plus_delta_at_ceiling(self):
        t = _threshold("ceiling", "budget_ceiling", 5000.0, "block")
        result = GuardrailEvaluator().evaluate([t], delta=400.0, cost_before_total=4000.0, cost_after_total=4400.0, state_total=4600.0)
        # 4600 + 400 = 5000 — NOT > 5000, should pass
        assert result.passed


class TestMixedThresholds:
    def test_block_and_warn_both_triggered(self):
        thresholds = [
            _threshold("absolute-block", "absolute", 50.0, "block"),
            _threshold("pct-warn", "percentage", 5.0, "warn"),
        ]
        result = GuardrailEvaluator().evaluate(
            thresholds, delta=100.0, cost_before_total=1000.0, cost_after_total=1100.0, state_total=None
        )
        assert not result.passed
        assert len(result.violations) == 1
        assert len(result.warnings) == 1

    def test_all_pass(self):
        thresholds = [
            _threshold("abs", "absolute", 200.0, "block"),
            _threshold("pct", "percentage", 20.0, "warn"),
        ]
        result = GuardrailEvaluator().evaluate(
            thresholds, delta=100.0, cost_before_total=1000.0, cost_after_total=1100.0, state_total=None
        )
        assert result.passed
        assert result.violations == []
        assert result.warnings == []
