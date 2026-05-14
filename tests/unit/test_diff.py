"""Unit tests for diff.py — build_cost_diff() and helpers."""

import pytest
from pathlib import Path
from unittest.mock import MagicMock

from finowl.ingestion.plan_parser import ClusterChange, ResourceChange
from finowl.services.diff_engine import build_cost_diff, ClusterCostDiff, build_resource_hours_map
from finowl.services.pricing import PricingService
from finowl.domain.enums import Tier
from finowl.domain.models import ClusterConfig, AutoscaleConfig


@pytest.fixture
def pricing():
    return PricingService(region="francecentral", tier=Tier.PREMIUM)


def make_job_cluster_change(
    before_workers=None,
    before_autoscale=None,   # dict: {min_workers, max_workers}
    after_workers=None,
    after_autoscale=None,
    node_type="Standard_D4s_v3",
    action="update",
    photon_before=False,
    photon_after=False,
):
    """Factory for ClusterChange with job cluster attrs."""
    def _cluster(workers, autoscale, photon):
        return ClusterConfig(
            node_type_id=node_type,
            num_workers=workers,
            autoscale=AutoscaleConfig(**autoscale) if autoscale else None,
            enable_photon=photon,
            runtime_engine=None,
            driver_node_type_id=None,
            spark_version="14.3.x-scala2.12",
        )

    return ClusterChange(
        resource_type="databricks_job",
        resource_name="test_job",
        cluster_key="main_cluster",
        action=action,
        before=_cluster(before_workers, before_autoscale, photon_before) if action != "create" else None,
        after=_cluster(after_workers, after_autoscale, photon_after) if action != "delete" else None,
    )


class TestBuildCostDiffUpdate:
    def test_returns_one_diff_per_change(self, pricing):
        change = make_job_cluster_change(before_workers=2, after_workers=4)
        diffs = build_cost_diff([change], pricing, Tier.PREMIUM)
        assert len(diffs) == 1

    def test_fixed_to_fixed_workers_delta_is_positive(self, pricing):
        """Doubling worker count should increase cost."""
        change = make_job_cluster_change(before_workers=2, after_workers=4)
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.delta > 0
        assert d.cost_after["total_cost"] > d.cost_before["total_cost"]

    def test_delta_equals_after_minus_before(self, pricing):
        change = make_job_cluster_change(before_workers=2, after_workers=4)
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        expected_delta = round(d.cost_after["total_cost"] - d.cost_before["total_cost"], 2)
        assert d.delta == expected_delta

    def test_fixed_to_autoscale_higher_avg_is_positive_delta(self, pricing):
        """Fixed 2 → autoscale (2,4) → avg workers 3 → cost increase."""
        change = make_job_cluster_change(
            before_workers=2,
            after_autoscale={"min_workers": 2, "max_workers": 4},
        )
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.workers_before == 2.0
        assert d.workers_after == 3.0  # (2+4)/2
        assert d.delta > 0

    def test_same_config_delta_is_zero(self, pricing):
        change = make_job_cluster_change(before_workers=2, after_workers=2)
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.delta == 0.0

    def test_autoscale_fields_populated(self, pricing):
        change = make_job_cluster_change(
            before_workers=2,
            after_autoscale={"min_workers": 1, "max_workers": 4},
        )
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.autoscale_before is None
        assert d.autoscale_after == (1, 4)

    def test_photon_fields_populated(self, pricing):
        change = make_job_cluster_change(
            before_workers=2, after_workers=2,
            photon_before=False, photon_after=True,
        )
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.photon_before is False
        assert d.photon_after is True

    def test_photon_increases_cost(self, pricing):
        """Enabling Photon doubles the DBU rate → higher cost."""
        change = make_job_cluster_change(
            before_workers=2, after_workers=2,
            photon_before=False, photon_after=True,
        )
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.delta > 0

    def test_monthly_hours_scales_both_sides(self, pricing):
        """Half the monthly hours should halve both costs, keeping delta proportional."""
        change = make_job_cluster_change(before_workers=2, after_workers=4)
        d_full = build_cost_diff([change], pricing, Tier.PREMIUM, monthly_hours=730.0)[0]
        d_half = build_cost_diff([change], pricing, Tier.PREMIUM, monthly_hours=365.0)[0]
        assert abs(d_full.cost_before["total_cost"] / 2 - d_half.cost_before["total_cost"]) < 0.05


class TestBuildCostDiffCreate:
    def test_create_before_is_none(self, pricing):
        change = make_job_cluster_change(after_workers=2, action="create")
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.cost_before is None
        assert d.instance_before is None
        assert d.workers_before is None

    def test_create_delta_equals_full_after_cost(self, pricing):
        change = make_job_cluster_change(after_workers=2, action="create")
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.delta == d.cost_after["total_cost"]

    def test_create_delta_is_positive(self, pricing):
        change = make_job_cluster_change(after_workers=2, action="create")
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.delta > 0


class TestBuildCostDiffDelete:
    def test_delete_after_is_none(self, pricing):
        change = make_job_cluster_change(before_workers=2, action="delete")
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.cost_after is None
        assert d.instance_after is None
        assert d.workers_after is None

    def test_delete_delta_is_negative(self, pricing):
        change = make_job_cluster_change(before_workers=2, action="delete")
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.delta < 0

    def test_delete_delta_equals_negative_before_cost(self, pricing):
        change = make_job_cluster_change(before_workers=2, action="delete")
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.delta == -d.cost_before["total_cost"]


class TestBuildCostDiffPipeline:
    def test_pipeline_resource_type_uses_dlt_rates(self, pricing):
        """Pipeline cost should differ from equivalent job cluster cost (different DBU rates)."""
        job_change = ClusterChange(
            resource_type="databricks_job",
            resource_name="job",
            cluster_key="c",
            action="update",
            before=ClusterConfig(node_type_id="Standard_D4s_v3", num_workers=2),
            after=ClusterConfig(node_type_id="Standard_D4s_v3", num_workers=4),
        )
        pipeline_change = ClusterChange(
            resource_type="databricks_pipeline",
            resource_name="pipeline",
            cluster_key="default",
            action="update",
            before=ClusterConfig(node_type_id="Standard_D4s_v3", num_workers=2),
            after=ClusterConfig(node_type_id="Standard_D4s_v3", num_workers=4),
            pipeline_edition="PRO",
        )

        job_d = build_cost_diff([job_change], pricing, Tier.PREMIUM)[0]
        pipeline_d = build_cost_diff([pipeline_change], pricing, Tier.PREMIUM)[0]

        # Same VM cost, different DBU cost — totals should differ
        assert job_d.cost_before["total_cost"] != pipeline_d.cost_before["total_cost"]

    def test_pipeline_edition_defaults_to_pro(self, pricing):
        """Missing edition should default to PRO without raising."""
        change = ClusterChange(
            resource_type="databricks_pipeline",
            resource_name="pipe",
            cluster_key="default",
            action="update",
            before=ClusterConfig(node_type_id="Standard_D4s_v3", num_workers=2),
            after=ClusterConfig(node_type_id="Standard_D4s_v3", num_workers=2),
            pipeline_edition=None,
        )
        diffs = build_cost_diff([change], pricing, Tier.PREMIUM)
        assert len(diffs) == 1
        assert diffs[0].cost_before is not None

    def test_multiple_changes_produces_multiple_diffs(self, pricing):
        changes = [
            make_job_cluster_change(before_workers=2, after_workers=4),
            make_job_cluster_change(before_workers=1, after_workers=1),
        ]
        diffs = build_cost_diff(changes, pricing, Tier.PREMIUM)
        assert len(diffs) == 2

    def test_pipeline_photon_toggle_changes_cost(self, pricing):
        """Toggling photon on a DLT pipeline must produce a different cost (2× DBU multiplier)."""
        photon_off = ClusterChange(
            resource_type="databricks_pipeline",
            resource_name="pipe",
            cluster_key="default",
            action="update",
            before=ClusterConfig(node_type_id="Standard_D4s_v3", num_workers=2, enable_photon=False),
            after=ClusterConfig(node_type_id="Standard_D4s_v3", num_workers=2, enable_photon=False),
            pipeline_edition="PRO",
        )
        photon_on = ClusterChange(
            resource_type="databricks_pipeline",
            resource_name="pipe",
            cluster_key="default",
            action="update",
            before=ClusterConfig(node_type_id="Standard_D4s_v3", num_workers=2, enable_photon=True),
            after=ClusterConfig(node_type_id="Standard_D4s_v3", num_workers=2, enable_photon=True),
            pipeline_edition="PRO",
        )
        d_off = build_cost_diff([photon_off], pricing, Tier.PREMIUM)[0]
        d_on = build_cost_diff([photon_on], pricing, Tier.PREMIUM)[0]
        assert d_on.cost_before["total_cost"] > d_off.cost_before["total_cost"]

    def test_pipeline_photon_disable_reduces_cost_delta(self, pricing):
        """Disabling photon (before=True, after=False) must produce a negative delta."""
        change = ClusterChange(
            resource_type="databricks_pipeline",
            resource_name="pipe",
            cluster_key="default",
            action="update",
            before=ClusterConfig(node_type_id="Standard_D4s_v3", num_workers=2, enable_photon=True),
            after=ClusterConfig(node_type_id="Standard_D4s_v3", num_workers=2, enable_photon=False),
            pipeline_edition="PRO",
        )
        d = build_cost_diff([change], pricing, Tier.PREMIUM)[0]
        assert d.delta < 0


# ─── build_resource_hours_map: continuous pipelines ───────────────────────────

def _make_pipeline_resource_change(resource_name, is_continuous, cron=None):
    return ResourceChange(
        resource_type="databricks_pipeline",
        resource_name=resource_name,
        action="update",
        is_continuous=is_continuous,
        cron_expression=cron,
        task_keys=[],
    )


class TestBuildResourceHoursMapContinuous:
    def _make_cache(self):
        cache = MagicMock()
        cache.get_all_for_resource.return_value = {}
        cache.get.return_value = None
        cache.delete_resource.return_value = 0
        return cache

    def test_continuous_pipeline_gets_730h(self):
        rc = _make_pipeline_resource_change("bronze_pipeline", is_continuous=True)
        cache = self._make_cache()
        hours_map, _, dirty = build_resource_hours_map([rc], cache)
        assert hours_map["databricks_pipeline:bronze_pipeline"] == 730.0

    def test_continuous_pipeline_cache_is_not_dirty(self):
        rc = _make_pipeline_resource_change("bronze_pipeline", is_continuous=True)
        cache = self._make_cache()
        _, _, dirty = build_resource_hours_map([rc], cache)
        assert dirty is False

    def test_non_continuous_no_schedule_gets_0h(self):
        """Non-continuous pipeline with no schedule → 0h (no cost basis)."""
        rc = _make_pipeline_resource_change("manual_pipeline", is_continuous=False, cron=None)
        cache = self._make_cache()
        hours_map, _, _ = build_resource_hours_map([rc], cache)
        assert hours_map["databricks_pipeline:manual_pipeline"] == 0.0

    def test_monthly_hours_override_beats_continuous_flag(self):
        """When monthly_hours_override is set it applies to all resources."""
        rc = _make_pipeline_resource_change("cp", is_continuous=True)
        cache = self._make_cache()
        hours_map, _, _ = build_resource_hours_map([rc], cache, monthly_hours_override=500.0)
        assert hours_map["databricks_pipeline:cp"] == 500.0
