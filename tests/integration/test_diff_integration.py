"""Integration tests for dbcost diff — build_cost_diff() end-to-end.

Uses a pre-computed tf_plan_update.json fixture to avoid invoking terraform.
Tests the full pipeline: JSON parsing → ClusterChange extraction →
cost computation → ClusterCostDiff structure.
"""

import json
from pathlib import Path

import pytest

from dbcost.ingestion.plan_parser import extract_cluster_changes
from dbcost.services.diff_engine import build_cost_diff
from dbcost.services.pricing import PricingService
from dbcost.domain.enums import Tier


FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def tf_plan() -> dict:
    return json.loads((FIXTURES_DIR / "tf_plan_update.json").read_text())


@pytest.fixture
def pricing() -> PricingService:
    return PricingService(region="francecentral", tier=Tier.PREMIUM)


@pytest.mark.integration
class TestDiffIntegration:
    def test_fixture_loads(self, tf_plan):
        assert "resource_changes" in tf_plan
        assert len(tf_plan["resource_changes"]) == 3

    def test_extract_skips_noop(self, tf_plan):
        changes = extract_cluster_changes(tf_plan)
        names = [c.resource_name for c in changes]
        assert "unchanged_job" not in names

    def test_extract_returns_two_cluster_changes(self, tf_plan):
        changes = extract_cluster_changes(tf_plan)
        assert len(changes) == 2

    def test_extract_job_cluster_change(self, tf_plan):
        changes = extract_cluster_changes(tf_plan)
        job_changes = [c for c in changes if c.resource_type == "databricks_job"]
        assert len(job_changes) == 1
        jc = job_changes[0]
        assert jc.resource_name == "data_ingestion_job"
        assert jc.cluster_key == "shared_etl_cluster"
        assert jc.action == "update"
        assert jc.before.num_workers == 2
        assert jc.after.autoscale is not None
        assert jc.after.autoscale.min_workers == 2
        assert jc.after.autoscale.max_workers == 6

    def test_extract_pipeline_cluster_change(self, tf_plan):
        changes = extract_cluster_changes(tf_plan)
        pipe_changes = [c for c in changes if c.resource_type == "databricks_pipeline"]
        assert len(pipe_changes) == 1
        pc = pipe_changes[0]
        assert pc.resource_name == "etl_pipeline"
        assert pc.pipeline_edition == "PRO"
        assert pc.before.num_workers == 2
        assert pc.after.num_workers == 4

    def test_build_cost_diff_returns_two_diffs(self, tf_plan, pricing):
        changes = extract_cluster_changes(tf_plan)
        diffs = build_cost_diff(changes, pricing, Tier.PREMIUM)
        assert len(diffs) == 2

    def test_job_diff_has_costs(self, tf_plan, pricing):
        changes = extract_cluster_changes(tf_plan)
        diffs = build_cost_diff(changes, pricing, Tier.PREMIUM)
        job_diffs = [d for d in diffs if d.resource_type == "databricks_job"]
        jd = job_diffs[0]
        assert jd.cost_before is not None
        assert jd.cost_after is not None
        assert jd.cost_before["total_cost"] > 0
        assert jd.cost_after["total_cost"] > 0

    def test_job_diff_autoscale_increases_cost(self, tf_plan, pricing):
        """Fixed 2 → autoscale(2,6) → avg 4 workers → cost increase."""
        changes = extract_cluster_changes(tf_plan)
        diffs = build_cost_diff(changes, pricing, Tier.PREMIUM)
        job_diffs = [d for d in diffs if d.resource_type == "databricks_job"]
        jd = job_diffs[0]
        assert jd.workers_before == 2.0
        assert jd.workers_after == 4.0  # (2+6)/2
        assert jd.delta > 0

    def test_pipeline_diff_has_dlt_costs(self, tf_plan, pricing):
        changes = extract_cluster_changes(tf_plan)
        diffs = build_cost_diff(changes, pricing, Tier.PREMIUM)
        pipe_diffs = [d for d in diffs if d.resource_type == "databricks_pipeline"]
        pd = pipe_diffs[0]
        assert pd.cost_before is not None
        assert pd.cost_after is not None
        # DLT pipeline cost should include both vm_cost and dbu_cost
        assert pd.cost_before["vm_cost"] >= 0
        assert pd.cost_before["dbu_cost"] > 0

    def test_pipeline_diff_more_workers_increases_delta(self, tf_plan, pricing):
        """Pipeline going from 2 to 4 workers should have positive delta."""
        changes = extract_cluster_changes(tf_plan)
        diffs = build_cost_diff(changes, pricing, Tier.PREMIUM)
        pipe_diffs = [d for d in diffs if d.resource_type == "databricks_pipeline"]
        pd = pipe_diffs[0]
        assert pd.delta > 0

    def test_delta_equals_after_minus_before_for_each_diff(self, tf_plan, pricing):
        changes = extract_cluster_changes(tf_plan)
        diffs = build_cost_diff(changes, pricing, Tier.PREMIUM)
        for d in diffs:
            before_total = d.cost_before["total_cost"] if d.cost_before else 0.0
            after_total = d.cost_after["total_cost"] if d.cost_after else 0.0
            assert d.delta == round(after_total - before_total, 2)

    def test_spot_with_fallback_azure_attributes_preserved(self, tf_plan, pricing):
        """Azure spot attributes from the fixture should flow through to pricing_model."""
        changes = extract_cluster_changes(tf_plan)
        diffs = build_cost_diff(changes, pricing, Tier.PREMIUM)
        job_diffs = [d for d in diffs if d.resource_type == "databricks_job"]
        jd = job_diffs[0]
        assert jd.pricing_model_before == "spot_with_fallback"
        assert jd.pricing_model_after == "spot_with_fallback"
