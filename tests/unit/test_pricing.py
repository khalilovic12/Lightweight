"""Tests for pricing module."""

import pytest

from finowl.services.pricing import PricingService
from finowl.domain.enums import Tier, DLTEdition


@pytest.fixture
def pricing():
    return PricingService(region="francecentral", tier=Tier.PREMIUM)


@pytest.fixture
def pricing_standard():
    return PricingService(region="francecentral", tier=Tier.STANDARD)


class TestGetDBURate:
    """Tests for PricingService.get_dbu_rate()."""

    def test_jobs_premium(self, pricing):
        rate = pricing.get_dbu_rate("jobs")
        assert rate > 0
        assert isinstance(rate, float)

    def test_jobs_standard(self, pricing_standard):
        rate = pricing_standard.get_dbu_rate("jobs")
        assert rate > 0

    def test_all_purpose_premium(self, pricing):
        rate = pricing.get_dbu_rate("all_purpose")
        assert rate > 0

    def test_jobs_rate_less_than_all_purpose(self, pricing):
        jobs_rate = pricing.get_dbu_rate("jobs")
        all_purpose_rate = pricing.get_dbu_rate("all_purpose")
        assert jobs_rate < all_purpose_rate

    def test_photon_doubles_jobs_rate(self, pricing):
        base = pricing.get_dbu_rate("jobs", photon=False)
        photon = pricing.get_dbu_rate("jobs", photon=True)
        assert photon == base * 2

    def test_photon_doubles_all_purpose_rate(self, pricing):
        base = pricing.get_dbu_rate("all_purpose", photon=False)
        photon = pricing.get_dbu_rate("all_purpose", photon=True)
        assert photon == base * 2

    def test_invalid_workload_type_raises(self, pricing):
        with pytest.raises(ValueError, match="not found"):
            pricing.get_dbu_rate("nonexistent")

    def test_explicit_tier_override(self, pricing):
        standard_rate = pricing.get_dbu_rate("jobs", tier=Tier.STANDARD)
        premium_rate = pricing.get_dbu_rate("jobs", tier=Tier.PREMIUM)
        # Standard and premium may differ
        assert standard_rate > 0
        assert premium_rate > 0


class TestGetDLTRate:
    """Tests for PricingService.get_dlt_rate()."""

    def test_core_edition(self, pricing):
        rate = pricing.get_dlt_rate(DLTEdition.CORE)
        assert rate > 0

    def test_pro_edition(self, pricing):
        rate = pricing.get_dlt_rate(DLTEdition.PRO)
        assert rate > 0

    def test_advanced_edition(self, pricing):
        rate = pricing.get_dlt_rate(DLTEdition.ADVANCED)
        assert rate > 0

    def test_core_cheapest_advanced_most_expensive(self, pricing):
        core = pricing.get_dlt_rate(DLTEdition.CORE)
        pro = pricing.get_dlt_rate(DLTEdition.PRO)
        advanced = pricing.get_dlt_rate(DLTEdition.ADVANCED)
        assert core <= pro <= advanced

    def test_photon_doubles_dlt_rate(self, pricing):
        base = pricing.get_dlt_rate(DLTEdition.PRO, photon=False)
        photon = pricing.get_dlt_rate(DLTEdition.PRO, photon=True)
        assert photon == base * 2


class TestGetInstancePricing:
    """Tests for PricingService.get_instance_pricing()."""

    def test_valid_instance(self, pricing):
        info = pricing.get_instance_pricing("Standard_D4s_v3", "jobs_compute")
        assert "vm_prices" in info
        assert "dbu_count" in info
        assert "vcpu" in info
        assert "ram_gib" in info

    def test_invalid_instance_raises(self, pricing):
        with pytest.raises(ValueError, match="not found"):
            pricing.get_instance_pricing("NonExistent_VM")

    def test_invalid_workload_type_raises(self, pricing):
        with pytest.raises(ValueError, match="not found"):
            pricing.get_instance_pricing("Standard_D4s_v3", "fake_workload")


class TestCalculateClusterCost:
    """Tests for PricingService.calculate_cluster_cost()."""

    def test_basic_job_cluster(self, pricing):
        cost = pricing.calculate_cluster_cost(
            instance_name="Standard_D4s_v3",
            num_workers=4,
            workload_type="jobs",
        )
        assert cost["vm_cost"] > 0
        assert cost["dbu_cost"] > 0
        assert cost["total_cost"] == cost["vm_cost"] + cost["dbu_cost"]
        assert cost["monthly_hours"] == 730.0

    def test_zero_workers(self, pricing):
        cost = pricing.calculate_cluster_cost(
            instance_name="Standard_D4s_v3",
            num_workers=0,
            workload_type="jobs",
        )
        # Driver-only cluster should still have cost
        assert cost["vm_cost"] > 0
        assert cost["dbu_cost"] > 0

    def test_more_workers_costs_more(self, pricing):
        cost_2 = pricing.calculate_cluster_cost("Standard_D4s_v3", num_workers=2, workload_type="jobs")
        cost_8 = pricing.calculate_cluster_cost("Standard_D4s_v3", num_workers=8, workload_type="jobs")
        assert cost_8["total_cost"] > cost_2["total_cost"]

    def test_photon_costs_more(self, pricing):
        base = pricing.calculate_cluster_cost("Standard_D4s_v3", num_workers=4, workload_type="jobs", photon=False)
        photon = pricing.calculate_cluster_cost("Standard_D4s_v3", num_workers=4, workload_type="jobs", photon=True)
        assert photon["dbu_cost"] > base["dbu_cost"]
        # VM cost unchanged
        assert photon["vm_cost"] == base["vm_cost"]

    def test_custom_monthly_hours(self, pricing):
        full = pricing.calculate_cluster_cost("Standard_D4s_v3", num_workers=2, workload_type="jobs", monthly_hours=730)
        half = pricing.calculate_cluster_cost("Standard_D4s_v3", num_workers=2, workload_type="jobs", monthly_hours=365)
        assert abs(full["total_cost"] - half["total_cost"] * 2) < 0.02

    def test_driver_node_type_separate(self, pricing):
        cost_same = pricing.calculate_cluster_cost(
            instance_name="Standard_D4s_v3", num_workers=4, workload_type="jobs"
        )
        cost_diff = pricing.calculate_cluster_cost(
            instance_name="Standard_D4s_v3", num_workers=4, workload_type="jobs",
            driver_node_type="Standard_D16s_v3"
        )
        assert cost_diff["total_cost"] > cost_same["total_cost"]
        assert cost_diff["breakdown"]["driver_node_type"] == "Standard_D16s_v3"
        assert cost_same["breakdown"]["driver_node_type"] == "Standard_D4s_v3"

    def test_breakdown_fields(self, pricing):
        cost = pricing.calculate_cluster_cost("Standard_D4s_v3", num_workers=4, workload_type="jobs")
        bd = cost["breakdown"]
        assert bd["instance_name"] == "Standard_D4s_v3"
        assert bd["num_workers"] == 4
        assert bd["total_nodes"] == 5
        assert bd["photon_enabled"] is False
        assert bd["pricing_model"] == "pay_as_you_go"


class TestCalculateWarehouseCost:
    """Tests for PricingService.calculate_warehouse_cost()."""

    def test_serverless_warehouse(self, pricing):
        cost = pricing.calculate_warehouse_cost(cluster_size="Medium", serverless=True)
        assert cost["vm_cost"] == 0.0
        assert cost["dbu_cost"] > 0
        assert cost["total_cost"] == cost["dbu_cost"]
        assert cost["serverless"] is True

    def test_classic_warehouse(self, pricing):
        cost = pricing.calculate_warehouse_cost(cluster_size="Medium", serverless=False)
        assert cost["vm_cost"] > 0
        assert cost["dbu_cost"] > 0
        assert cost["serverless"] is False

    def test_invalid_size_raises(self, pricing):
        with pytest.raises(ValueError, match="not found"):
            pricing.calculate_warehouse_cost(cluster_size="Gigantic", serverless=True)

    def test_larger_warehouse_costs_more(self, pricing):
        small = pricing.calculate_warehouse_cost(cluster_size="Small", serverless=True)
        large = pricing.calculate_warehouse_cost(cluster_size="Large", serverless=True)
        assert large["total_cost"] > small["total_cost"]
