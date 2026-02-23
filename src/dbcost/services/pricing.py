"""Pricing service for Azure Databricks cost estimation.

Provides VM and DBU pricing calculations loaded from pricing_data.json.
Currency: EUR  |  Region: France Central (default)
"""

import json
from pathlib import Path
from typing import Optional, Dict, Any

from dbcost.domain.enums import Tier, DLTEdition


def _load_pricing_data() -> Dict[str, Any]:
    """Load pricing data from JSON file at the package root."""
    pricing_file = Path(__file__).parent.parent / "pricing_data.json"

    if not pricing_file.exists():
        raise FileNotFoundError(
            f"Pricing data file not found: {pricing_file}. "
            "Please ensure pricing_data.json exists in the dbcost package."
        )

    with open(pricing_file, "r", encoding="utf-8") as f:
        return json.load(f)


# Load pricing data once at module import
_PRICING_DATA = _load_pricing_data()


def _resolve_vm_price(vm_prices: Dict[str, float], pricing_model: str) -> float:
    """Resolve effective hourly VM price, handling spot_with_fallback as average."""
    if pricing_model == "spot_with_fallback":
        return (vm_prices["spot"] + vm_prices["pay_as_you_go"]) / 2
    price = vm_prices.get(pricing_model)
    if price is None:
        raise ValueError(f"Pricing model '{pricing_model}' not found in vm_prices")
    return price


class PricingService:
    """Service for retrieving Databricks pricing information."""

    def __init__(self, region: str = "francecentral", tier: Tier = Tier.PREMIUM):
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
        """
        if tier is None:
            tier = self.tier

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

        if photon and workload_type in ["all_purpose", "jobs"]:
            rate = rate * 2

        return rate

    def get_dlt_rate(self, edition: DLTEdition, photon: bool = False) -> float:
        """Get DLT rate for a specific edition."""
        rates = self._pricing_data["dlt_rates"]
        rate = rates.get(edition.value)

        if rate is None:
            raise ValueError(f"DLT edition '{edition.value}' not found in pricing data")

        if photon:
            rate = rate * 2

        return rate

    def get_vm_price(
        self,
        instance_name: str,
        pricing_model: str,
        workload_type: str = "jobs_compute"
    ) -> float:
        """Get effective hourly VM price for an instance and pricing model."""
        instance = self.get_instance_pricing(instance_name, workload_type)
        return _resolve_vm_price(instance["vm_prices"], pricing_model)

    def get_instance_pricing(
        self,
        instance_name: str,
        workload_type: str = "jobs_compute"
    ) -> Dict[str, Any]:
        """Get instance pricing information."""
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
        driver_node_type: Optional[str] = None,
        first_on_demand: Optional[int] = None,
    ) -> Dict[str, float]:
        """Calculate monthly cost for a cluster."""
        if tier is None:
            tier = self.tier

        instance_workload = "jobs_compute" if workload_type == "jobs" else "all_purpose_compute"

        worker_instance = self.get_instance_pricing(instance_name, instance_workload)
        worker_dbu_count = worker_instance["dbu_count"]

        driver_instance_name = driver_node_type or instance_name
        driver_instance = self.get_instance_pricing(driver_instance_name, instance_workload)
        driver_dbu_count = driver_instance["dbu_count"]

        dbu_rate = self.get_dbu_rate(workload_type, tier, photon)

        if first_on_demand is not None and first_on_demand >= 1:
            driver_vm_price = _resolve_vm_price(driver_instance["vm_prices"], "pay_as_you_go")
        else:
            driver_vm_price = _resolve_vm_price(driver_instance["vm_prices"], pricing_model)

        if first_on_demand is not None and first_on_demand >= 1 and num_workers > 0:
            on_demand_worker_count = max(0, min(num_workers, first_on_demand - 1))
            spot_worker_count = num_workers - on_demand_worker_count
            on_demand_worker_price = _resolve_vm_price(worker_instance["vm_prices"], "pay_as_you_go")
            spot_worker_price = _resolve_vm_price(worker_instance["vm_prices"], pricing_model)
            worker_vm_cost_hourly = (
                on_demand_worker_count * on_demand_worker_price
                + spot_worker_count * spot_worker_price
            )
            worker_vm_price = worker_vm_cost_hourly / num_workers if num_workers > 0 else on_demand_worker_price
        else:
            worker_vm_price = _resolve_vm_price(worker_instance["vm_prices"], pricing_model)
            worker_vm_cost_hourly = worker_vm_price * num_workers

        driver_vm_cost_hourly = driver_vm_price
        driver_dbu_cost_hourly = driver_dbu_count * dbu_rate
        worker_dbu_cost_hourly = worker_dbu_count * dbu_rate * num_workers

        vm_cost_hourly = driver_vm_cost_hourly + worker_vm_cost_hourly
        dbu_cost_hourly = driver_dbu_cost_hourly + worker_dbu_cost_hourly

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
                "pricing_model": pricing_model,
                "first_on_demand": first_on_demand,
            }
        }

    def calculate_warehouse_cost(
        self,
        cluster_size: str,
        serverless: bool = True,
        monthly_hours: float = 730.0,
        auto_stop_mins: int = 10
    ) -> Dict[str, float]:
        """Calculate monthly cost for a SQL warehouse."""
        if serverless:
            serverless_sizes = self._pricing_data.get("serverless_sql_sizes", {})
            size_config = serverless_sizes.get(cluster_size)
            if not size_config:
                raise ValueError(
                    f"Serverless SQL cluster size '{cluster_size}' not found in pricing data. "
                    f"Available sizes: {', '.join(serverless_sizes.keys())}"
                )

            dbu_count = size_config["dbu_count"]
            dbu_rate = self.get_dbu_rate("serverless_sql", Tier.PREMIUM)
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
            classic_sizes = self._pricing_data.get("sql_classic_sizes", {})
            size_config = classic_sizes.get(cluster_size)
            if not size_config:
                raise ValueError(
                    f"Classic SQL warehouse size '{cluster_size}' not found in pricing data. "
                    f"Available sizes: {', '.join(classic_sizes.keys())}"
                )

            dbu_cost_hourly = size_config["dbu_cost"]
            vm_cost_hourly = size_config["vm_cost"]
            total_hourly = size_config["hourly_cost"]

            return {
                "vm_cost": round(vm_cost_hourly * monthly_hours, 2),
                "dbu_cost": round(dbu_cost_hourly * monthly_hours, 2),
                "total_cost": round(total_hourly * monthly_hours, 2),
                "hourly_rate": round(total_hourly, 3),
                "monthly_hours": monthly_hours,
                "serverless": False,
                "cluster_size": cluster_size,
                "dbu_count": size_config["dbu_count"]
            }
