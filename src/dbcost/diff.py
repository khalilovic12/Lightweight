"""Cost delta computation for dbcost diff.

Pure business logic — no CLI code, no Rich output.
Reuses extract_worker_count(), detect_photon_job(), and resolve_pricing_model()
from cost.py so autoscale averaging and azure_attributes mapping stay in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Dict

from dbcost.models import ClusterConfig
from dbcost.pricing import PricingService, DLTEdition, Tier
from dbcost.tf_parser import ClusterChange
from dbcost.cost import extract_worker_count, detect_photon_job, resolve_pricing_model


@dataclass
class ClusterCostDiff:
    """Cost delta for a single changed cluster."""

    resource_type: str             # "databricks_job" | "databricks_pipeline"
    resource_name: str
    cluster_key: str
    action: str                    # "create" | "update" | "delete"
    instance_before: Optional[str]
    instance_after: Optional[str]
    workers_before: Optional[float]    # avg if autoscale
    workers_after: Optional[float]
    autoscale_before: Optional[tuple]  # (min, max) or None for fixed
    autoscale_after: Optional[tuple]
    photon_before: bool
    photon_after: bool
    pricing_model_before: str
    pricing_model_after: str
    monthly_hours: float
    cost_before: Optional[dict]    # {vm_cost, dbu_cost, total_cost} or None
    cost_after: Optional[dict]
    delta: float                   # cost_after.total_cost - cost_before.total_cost


# ─── Cost calculation helpers ─────────────────────────────────────────────────

def _compute_job_cluster_cost(
    cluster: ClusterConfig,
    pricing_service: PricingService,
    monthly_hours: float,
    pricing_model: str,
) -> dict:
    """Compute monthly cost for a job cluster using the jobs-compute DBU path."""
    num_workers = extract_worker_count(cluster)
    photon = detect_photon_job(cluster)
    driver_node_type = cluster.driver_node_type_id
    first_on_demand = cluster.azure_attributes.first_on_demand if cluster.azure_attributes else None

    return pricing_service.calculate_cluster_cost(
        instance_name=cluster.node_type_id,
        num_workers=num_workers,
        workload_type="jobs",
        photon=photon,
        monthly_hours=monthly_hours,
        pricing_model=pricing_model,
        driver_node_type=driver_node_type,
        first_on_demand=first_on_demand,
    )


def _compute_pipeline_cluster_cost(
    cluster: ClusterConfig,
    pricing_service: PricingService,
    edition: DLTEdition,
    monthly_hours: float,
    pricing_model: str,
) -> dict:
    """Compute monthly cost for a DLT pipeline cluster using DLT-specific rates.

    Replicates the math from cost.calculate_pipeline_cost() for before/after
    snapshots, using get_dlt_rate() instead of the jobs DBU rate.
    """
    num_workers = extract_worker_count(cluster)
    photon = detect_photon_job(cluster)
    instance_name = cluster.node_type_id
    driver_node_type = cluster.driver_node_type_id
    driver_instance_name = driver_node_type or instance_name
    first_on_demand = cluster.azure_attributes.first_on_demand if cluster.azure_attributes else None

    # DBU cost — DLT edition rates, not jobs rates
    if driver_node_type and driver_node_type != instance_name:
        driver_dbu = pricing_service.get_instance_pricing(driver_node_type)["dbu_count"]
        worker_dbu = pricing_service.get_instance_pricing(instance_name)["dbu_count"]
        dbu_hourly = (
            driver_dbu + worker_dbu * num_workers * 2
            if photon
            else driver_dbu + worker_dbu * num_workers
        )
    else:
        dbu_count = pricing_service.get_instance_pricing(instance_name)["dbu_count"]
        dbu_hourly = (
            dbu_count * (num_workers * 2 + 1)
            if photon
            else dbu_count * (num_workers + 1)
        )

    dlt_rate = pricing_service.get_dlt_rate(edition, photon=False)
    dbu_cost = round(dbu_hourly * dlt_rate * monthly_hours, 2)

    # VM cost
    if first_on_demand is not None and first_on_demand >= 1:
        driver_vm_hourly = pricing_service.get_vm_price(driver_instance_name, "pay_as_you_go")
    else:
        driver_vm_hourly = pricing_service.get_vm_price(driver_instance_name, pricing_model)

    if first_on_demand is not None and first_on_demand >= 1 and num_workers > 0:
        on_demand_w = max(0, min(num_workers, first_on_demand - 1))
        spot_w = num_workers - on_demand_w
        worker_vm_hourly = (
            on_demand_w * pricing_service.get_vm_price(instance_name, "pay_as_you_go")
            + spot_w * pricing_service.get_vm_price(instance_name, pricing_model)
        )
    else:
        worker_vm_hourly = pricing_service.get_vm_price(instance_name, pricing_model) * num_workers

    vm_cost = round((driver_vm_hourly + worker_vm_hourly) * monthly_hours, 2)
    total = round(dbu_cost + vm_cost, 2)

    return {"vm_cost": vm_cost, "dbu_cost": dbu_cost, "total_cost": total}


def _resolve_edition(edition_str: Optional[str]) -> DLTEdition:
    """Map a raw edition string to DLTEdition, defaulting to PRO."""
    if not edition_str:
        return DLTEdition.PRO
    try:
        return DLTEdition(edition_str.lower())
    except ValueError:
        return DLTEdition.PRO


def _get_autoscale_tuple(cluster: Optional[ClusterConfig]) -> Optional[tuple]:
    """Return (min, max) if cluster uses autoscale, else None."""
    if cluster is None or cluster.autoscale is None:
        return None
    return (cluster.autoscale.min_workers, cluster.autoscale.max_workers)


# ─── Public API ───────────────────────────────────────────────────────────────

def build_cost_diff(
    cluster_changes: list[ClusterChange],
    pricing_service: PricingService,
    tier: Tier,
    monthly_hours: float = 730.0,
    resource_hours: Optional[Dict[str, float]] = None,
) -> list[ClusterCostDiff]:
    """Compute a cost delta for each ClusterChange.

    For databricks_job clusters: uses jobs-compute DBU rates.
    For databricks_pipeline clusters: uses DLT edition rates.

    Args:
        cluster_changes: Output of tf_parser.extract_cluster_changes().
        pricing_service: Initialised PricingService (region + tier).
        tier: Pricing tier (passed through for context; PricingService already holds it).
        monthly_hours: Flat monthly runtime hours applied to all resources when
                       resource_hours is not provided. Default 730h = continuous.
        resource_hours: Optional per-resource hours map keyed by
                        "resource_type:resource_name" (e.g. "databricks_job:daily_etl").
                        When provided, overrides monthly_hours on a per-resource basis.
                        Resources absent from the map fall back to monthly_hours.

    Returns:
        List of ClusterCostDiff, one per changed cluster.
    """

    def _get_hours(change: ClusterChange) -> float:
        if resource_hours:
            key = f"{change.resource_type}:{change.resource_name}"
            return resource_hours.get(key, monthly_hours)
        return monthly_hours

    results: list[ClusterCostDiff] = []

    for change in cluster_changes:
        before_cluster = (
            ClusterConfig.from_tf_attributes(change.before) if change.before else None
        )
        after_cluster = (
            ClusterConfig.from_tf_attributes(change.after) if change.after else None
        )

        instance_before = before_cluster.node_type_id if before_cluster else None
        instance_after = after_cluster.node_type_id if after_cluster else None

        workers_before = extract_worker_count(before_cluster) if before_cluster else None
        workers_after = extract_worker_count(after_cluster) if after_cluster else None

        autoscale_before = _get_autoscale_tuple(before_cluster)
        autoscale_after = _get_autoscale_tuple(after_cluster)

        photon_before = detect_photon_job(before_cluster) if before_cluster else False
        photon_after = detect_photon_job(after_cluster) if after_cluster else False

        pricing_model_before = (
            resolve_pricing_model(before_cluster.azure_attributes) if before_cluster else "pay_as_you_go"
        )
        pricing_model_after = (
            resolve_pricing_model(after_cluster.azure_attributes) if after_cluster else "pay_as_you_go"
        )

        cost_before: Optional[dict] = None
        cost_after: Optional[dict] = None

        hours = _get_hours(change)

        try:
            if before_cluster:
                if change.resource_type == "databricks_job":
                    cost_before = _compute_job_cluster_cost(
                        before_cluster, pricing_service, hours, pricing_model_before
                    )
                else:
                    edition = _resolve_edition(change.pipeline_edition)
                    cost_before = _compute_pipeline_cluster_cost(
                        before_cluster, pricing_service, edition, hours, pricing_model_before
                    )
        except (ValueError, KeyError):
            pass  # cost_before stays None — instance not in pricing data

        try:
            if after_cluster:
                if change.resource_type == "databricks_job":
                    cost_after = _compute_job_cluster_cost(
                        after_cluster, pricing_service, hours, pricing_model_after
                    )
                else:
                    edition = _resolve_edition(change.pipeline_edition)
                    cost_after = _compute_pipeline_cluster_cost(
                        after_cluster, pricing_service, edition, hours, pricing_model_after
                    )
        except (ValueError, KeyError):
            pass  # cost_after stays None — instance not in pricing data

        before_total = cost_before["total_cost"] if cost_before else 0.0
        after_total = cost_after["total_cost"] if cost_after else 0.0
        delta = round(after_total - before_total, 2)

        results.append(ClusterCostDiff(
            resource_type=change.resource_type,
            resource_name=change.resource_name,
            cluster_key=change.cluster_key,
            action=change.action,
            instance_before=instance_before,
            instance_after=instance_after,
            workers_before=workers_before,
            workers_after=workers_after,
            autoscale_before=autoscale_before,
            autoscale_after=autoscale_after,
            photon_before=photon_before,
            photon_after=photon_after,
            pricing_model_before=pricing_model_before,
            pricing_model_after=pricing_model_after,
            monthly_hours=hours,
            cost_before=cost_before,
            cost_after=cost_after,
            delta=delta,
        ))

    return results
