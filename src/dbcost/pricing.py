"""Pricing module for Azure Databricks cost estimation.

This module provides pricing data for Azure Databricks workloads including
DBU rates, VM prices, and baseline infrastructure costs.

Pricing data is loaded from pricing_data.json file.
Currency: EUR
Region: France Central (default)
"""

import json
from pathlib import Path
from typing import Optional, Dict, Any
from enum import Enum


class Tier(str, Enum):
    """Databricks pricing tier."""
    STANDARD = "standard"
    PREMIUM = "premium"


class DLTEdition(str, Enum):
    """Delta Live Tables edition."""
    CORE = "core"
    PRO = "pro"
    ADVANCED = "advanced"


class WorkloadType(str, Enum):
    """Databricks workload types."""
    INTERACTIVE_SERVERLESS = "interactive_serverless"
    ALL_PURPOSE = "all_purpose"
    AUTOMATED_SERVERLESS = "automated_serverless"
    JOBS = "jobs"
    JOBS_LIGHT = "jobs_light"
    SQL = "sql"
    SQL_PRO = "sql_pro"
    SERVERLESS_SQL = "serverless_sql"
    SERVERLESS_REALTIME_INFERENCE = "serverless_realtime_inference"
    MODEL_SERVING_ANTHROPIC = "model_serving_anthropic"
    MODEL_TRAINING = "model_training"
    DATABASE_SERVERLESS = "database_serverless"
    DLT = "dlt"


def _load_pricing_data() -> Dict[str, Any]:
    """Load pricing data from JSON file.

    Returns:
        Dictionary containing all pricing data

    Raises:
        FileNotFoundError: If pricing_data.json not found
        json.JSONDecodeError: If JSON is invalid
    """
    pricing_file = Path(__file__).parent / "pricing_data.json"

    if not pricing_file.exists():
        raise FileNotFoundError(
            f"Pricing data file not found: {pricing_file}. "
            "Please ensure pricing_data.json exists in the dbcost package."
        )

    with open(pricing_file, "r", encoding="utf-8") as f:
        return json.load(f)


# Load pricing data once at module import
_PRICING_DATA = _load_pricing_data()


# Photon DBU multiplier (from pricing data)
PHOTON_DBU_MULTIPLIER = _PRICING_DATA["other"]["photon_dbu_multiplier"]


class PricingService:
    """Service for retrieving Databricks pricing information."""

    def __init__(self, region: str = "francecentral", tier: Tier = Tier.PREMIUM):
        """Initialize pricing service.

        Args:
            region: Azure region (defaults to France Central)
            tier: Databricks tier (standard or premium)
        """
        self.region = region
        self.tier = tier
        self._pricing_data = _PRICING_DATA

    def get_dbu_rate(
        self,
        workload_type: str,
        tier: Optional[Tier] = None,
        photon: bool = False
    ) -> float:
        """Get DBU rate for a workload type.

        For Photon-enabled workloads, the DBU rate is DOUBLED (not the consumption).

        Args:
            workload_type: Type of workload ('jobs', 'all_purpose', 'dlt', etc.)
            tier: Pricing tier (uses instance tier if not specified)
            photon: Whether Photon is enabled

        Returns:
            Price in EUR per DBU-hour

        Raises:
            ValueError: If workload type not available for the specified tier
        """
        if tier is None:
            tier = self.tier

        # Get base DBU rate from pricing data
        rates = self._pricing_data["dbu_rates"].get(workload_type)
        if not rates:
            raise ValueError(f"Workload type '{workload_type}' not found in pricing data")

        rate = rates.get(tier.value)
        if rate is None:
            available_tier = "premium" if tier == Tier.STANDARD else "standard"
            if rates.get(available_tier):
                raise ValueError(
                    f"Workload type '{workload_type}' is not available in "
                    f"{tier.value} tier. Available in: {available_tier} tier only."
                )
            raise ValueError(
                f"Workload type '{workload_type}' not found for tier '{tier.value}'"
            )

        # For Photon-enabled workloads (all-purpose or jobs), DOUBLE the DBU rate
        if photon and workload_type in ["all_purpose", "jobs"]:
            rate = rate * 2

        return rate

    def get_dlt_rate(
        self,
        edition: DLTEdition,
        photon: bool = False
    ) -> float:
        """Get DLT rate for a specific edition.

        Args:
            edition: DLT edition (core, pro, advanced)
            photon: Whether Photon is enabled

        Returns:
            Price in EUR per DBU-hour
        """
        rates = self._pricing_data["dlt_rates"]
        rate = rates.get(edition.value)

        if rate is None:
            raise ValueError(f"DLT edition '{edition.value}' not found in pricing data")

        # For Photon-enabled DLT, double the DBU rate
        if photon:
            rate = rate * 2

        return rate

    def get_instance_pricing(
        self,
        instance_name: str,
        workload_type: str = "jobs_compute"
    ) -> Dict[str, Any]:
        """Get instance pricing information.

        Args:
            instance_name: Azure VM instance name (e.g., 'Standard_DS3_v2')
            workload_type: Workload type ('all_purpose_compute' or 'jobs_compute')

        Returns:
            Dictionary containing instance specifications and pricing

        Raises:
            ValueError: If instance or workload type not found
        """
        instances = self._pricing_data["instances"].get(workload_type)
        if not instances:
            raise ValueError(f"Workload type '{workload_type}' not found in instance pricing data")

        instance = instances.get(instance_name)
        if not instance:
            raise ValueError(
                f"Instance '{instance_name}' not found in {workload_type} pricing. "
                f"Available instances: {', '.join(list(instances.keys())[:5])}..."
            )

        return instance

    def calculate_cluster_cost(
        self,
        instance_name: str,
        num_workers: int,
        workload_type: str = "jobs",
        tier: Tier = None,
        photon: bool = False,
        monthly_hours: float = 730.0,
        pricing_model: str = "pay_as_you_go",
        driver_node_type: Optional[str] = None
    ) -> Dict[str, float]:
        """Calculate monthly cost for a cluster.

        Args:
            instance_name: Azure VM instance name for worker nodes
            num_workers: Number of worker nodes
            workload_type: Workload type ('jobs' or 'all_purpose')
            tier: Pricing tier (uses service tier if not specified)
            photon: Whether Photon is enabled
            monthly_hours: Hours per month the cluster runs (730 = continuous)
            pricing_model: 'pay_as_you_go', '1_year_reserved', '3_year_reserved', 'spot'
            driver_node_type: Optional separate driver node type (defaults to instance_name)

        Returns:
            Dictionary with cost breakdown:
                - vm_cost: Monthly VM infrastructure cost
                - dbu_cost: Monthly DBU consumption cost
                - total_cost: Total monthly cost
                - hourly_rate: Cost per hour
        """
        if tier is None:
            tier = self.tier

        # Determine which instance pricing to use
        instance_workload = "jobs_compute" if workload_type == "jobs" else "all_purpose_compute"

        # Get worker node pricing
        worker_instance = self.get_instance_pricing(instance_name, instance_workload)
        worker_vm_price = worker_instance["vm_prices"][pricing_model]
        worker_dbu_count = worker_instance["dbu_count"]

        # Get driver node pricing (may differ from worker)
        driver_instance_name = driver_node_type or instance_name
        driver_instance = self.get_instance_pricing(driver_instance_name, instance_workload)
        driver_vm_price = driver_instance["vm_prices"][pricing_model]
        driver_dbu_count = driver_instance["dbu_count"]

        # Get DBU rate
        dbu_rate = self.get_dbu_rate(workload_type, tier, photon)

        # Calculate separate driver and worker costs
        driver_vm_cost_hourly = driver_vm_price
        driver_dbu_cost_hourly = driver_dbu_count * dbu_rate

        worker_vm_cost_hourly = worker_vm_price * num_workers
        worker_dbu_cost_hourly = worker_dbu_count * dbu_rate * num_workers

        # Total hourly costs
        vm_cost_hourly = driver_vm_cost_hourly + worker_vm_cost_hourly
        dbu_cost_hourly = driver_dbu_cost_hourly + worker_dbu_cost_hourly

        # Calculate monthly costs
        vm_cost_monthly = vm_cost_hourly * monthly_hours
        dbu_cost_monthly = dbu_cost_hourly * monthly_hours
        total_cost_monthly = vm_cost_monthly + dbu_cost_monthly

        return {
            "vm_cost": round(vm_cost_monthly, 2),
            "dbu_cost": round(dbu_cost_monthly, 2),
            "total_cost": round(total_cost_monthly, 2),
            "hourly_rate": round(vm_cost_hourly + dbu_cost_hourly, 3),
            "monthly_hours": monthly_hours,
            "breakdown": {
                "instance_name": instance_name,
                "driver_node_type": driver_instance_name,
                "num_workers": num_workers,
                "total_nodes": 1 + num_workers,
                "driver_vcpu": driver_instance["vcpu"],
                "driver_ram_gib": driver_instance["ram_gib"],
                "worker_vcpu": worker_instance["vcpu"],
                "worker_ram_gib": worker_instance["ram_gib"],
                "driver_dbu_count": driver_dbu_count,
                "worker_dbu_count": worker_dbu_count,
                "dbu_rate": dbu_rate,
                "driver_vm_price_hourly": driver_vm_price,
                "worker_vm_price_hourly": worker_vm_price,
                "photon_enabled": photon,
                "pricing_model": pricing_model
            }
        }

    def calculate_warehouse_cost(
        self,
        cluster_size: str,
        serverless: bool = True,
        monthly_hours: float = 730.0,
        auto_stop_mins: int = 10
    ) -> Dict[str, float]:
        """Calculate monthly cost for a SQL warehouse.

        Args:
            cluster_size: Size ('Small', 'Medium', 'Large', etc.)
            serverless: Whether serverless is enabled
            monthly_hours: Hours per month the warehouse runs
            auto_stop_mins: Auto-stop timeout in minutes

        Returns:
            Dictionary with cost breakdown
        """
        # Simplified warehouse sizing (based on typical patterns)
        # Serverless: billed by DBU only
        # Classic: VM + DBU

        if serverless:
            # Serverless SQL pricing - use DBU counts from pricing data
            serverless_sizes = self._pricing_data.get("serverless_sql_sizes", {})

            size_config = serverless_sizes.get(cluster_size)
            if not size_config:
                raise ValueError(
                    f"Serverless SQL cluster size '{cluster_size}' not found in pricing data. "
                    f"Available sizes: {', '.join(serverless_sizes.keys())}"
                )

            dbu_count = size_config["dbu_count"]
            dbu_rate = self.get_dbu_rate("serverless_sql", Tier.PREMIUM)

            # Calculate costs using actual DBU count
            dbu_cost_hourly = dbu_count * dbu_rate
            dbu_cost_monthly = dbu_cost_hourly * monthly_hours

            return {
                "vm_cost": 0.0,
                "dbu_cost": round(dbu_cost_monthly, 2),
                "total_cost": round(dbu_cost_monthly, 2),
                "hourly_rate": round(dbu_cost_hourly, 3),
                "monthly_hours": monthly_hours,
                "serverless": True,
                "cluster_size": cluster_size,
                "dbu_count": dbu_count,
                "dbu_rate": dbu_rate
            }
        else:
            # Classic SQL warehouse (non-serverless) - use SQL classic sizes
            classic_sizes = self._pricing_data.get("sql_classic_sizes", {})

            size_config = classic_sizes.get(cluster_size)
            if not size_config:
                raise ValueError(
                    f"Classic SQL warehouse size '{cluster_size}' not found in pricing data. "
                    f"Available sizes: {', '.join(classic_sizes.keys())}"
                )

            # Classic warehouses have pre-calculated DBU and VM costs
            dbu_cost_hourly = size_config["dbu_cost"]
            vm_cost_hourly = size_config["vm_cost"]
            total_hourly = size_config["hourly_cost"]

            # Calculate monthly costs
            dbu_cost_monthly = dbu_cost_hourly * monthly_hours
            vm_cost_monthly = vm_cost_hourly * monthly_hours
            total_cost_monthly = total_hourly * monthly_hours

            return {
                "vm_cost": round(vm_cost_monthly, 2),
                "dbu_cost": round(dbu_cost_monthly, 2),
                "total_cost": round(total_cost_monthly, 2),
                "hourly_rate": round(total_hourly, 3),
                "monthly_hours": monthly_hours,
                "serverless": False,
                "cluster_size": cluster_size,
                "dbu_count": size_config["dbu_count"]
            }

    def estimate_baseline_cost(
        self,
        include_storage: bool = True,
        storage_dsu: float = 1000.0
    ) -> float:
        """Estimate baseline monthly infrastructure costs.

        Baseline includes:
        - Managed disk
        - Blob storage
        - Public IP Address
        - Databricks Storage Units (if included)

        Args:
            include_storage: Whether to include storage costs
            storage_dsu: Databricks Storage Units per month

        Returns:
            Estimated baseline cost in EUR per month
        """
        baseline = 0.0

        # Storage (if included)
        if include_storage:
            storage_price = self._pricing_data["storage"]["databricks_storage_unit"]
            baseline += storage_dsu * storage_price

        # Managed disk, blob storage, Public IP: ~€50-100/month (rough estimate)
        baseline += 75.0

        return round(baseline, 2)


# Convenience functions for direct access

def get_dbu_rate(
    workload_type: str,
    tier: Tier = Tier.PREMIUM,
    photon: bool = False
) -> float:
    """Get DBU rate (convenience function).

    Args:
        workload_type: Type of workload
        tier: Pricing tier
        photon: Whether Photon is enabled (doubles the rate for all-purpose/jobs)

    Returns:
        Price in EUR per DBU-hour
    """
    service = PricingService(tier=tier)
    return service.get_dbu_rate(workload_type, tier, photon)


def calculate_cluster_cost(
    instance_name: str,
    num_workers: int,
    workload_type: str = "jobs",
    tier: Tier = Tier.PREMIUM,
    photon: bool = False,
    monthly_hours: float = 730.0,
    pricing_model: str = "pay_as_you_go"
) -> Dict[str, float]:
    """Calculate cluster cost (convenience function).

    Args:
        instance_name: Azure VM instance name
        num_workers: Number of worker nodes
        workload_type: 'jobs' or 'all_purpose'
        tier: Pricing tier
        photon: Whether Photon is enabled
        monthly_hours: Hours per month
        pricing_model: Pricing model

    Returns:
        Dictionary with cost breakdown
    """
    service = PricingService(tier=tier)
    return service.calculate_cluster_cost(
        instance_name, num_workers, workload_type, tier,
        photon, monthly_hours, pricing_model
    )
