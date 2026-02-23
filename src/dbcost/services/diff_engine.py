"""Cost delta computation for dbcost diff.

Pure business logic — no CLI code, no Rich output.
The _build_resource_hours_map function accepts a prompt_fn callback
so interactive prompting stays in the CLI layer.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Dict, Callable, List

from dbcost.domain.models import ClusterConfig
from dbcost.domain.enums import DLTEdition, Tier
from dbcost.ingestion.plan_parser import ClusterChange, ResourceChange
from dbcost.services.pricing import PricingService
from dbcost.services.runtime import RuntimeCalculator
from dbcost.services.duration_cache import DurationCache
from dbcost.services.cost_engine import extract_worker_count, detect_photon_job, resolve_pricing_model
from dbcost.ingestion.schedule_parser import estimate_monthly_runs_from_trigger_type


@dataclass
class ClusterCostDiff:
    """Cost delta for a single changed cluster."""

    resource_type: str
    resource_name: str
    cluster_key: str
    action: str
    instance_before: Optional[str]
    instance_after: Optional[str]
    workers_before: Optional[float]
    workers_after: Optional[float]
    autoscale_before: Optional[tuple]
    autoscale_after: Optional[tuple]
    photon_before: bool
    photon_after: bool
    pricing_model_before: str
    pricing_model_after: str
    monthly_hours: float
    cost_before: Optional[dict]
    cost_after: Optional[dict]
    delta: float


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
    """Compute monthly cost for a DLT pipeline cluster using DLT-specific rates."""
    num_workers = extract_worker_count(cluster)
    photon = detect_photon_job(cluster)
    instance_name = cluster.node_type_id
    driver_node_type = cluster.driver_node_type_id
    driver_instance_name = driver_node_type or instance_name
    first_on_demand = cluster.azure_attributes.first_on_demand if cluster.azure_attributes else None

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


# ─── Hours map builder ────────────────────────────────────────────────────────

def build_resource_hours_map(
    resource_changes: List[ResourceChange],
    cache: DurationCache,
    monthly_hours_override: Optional[float] = None,
    default_duration: float = 30.0,
    prompt_fn: Optional[Callable[[str, str, str], float]] = None,
) -> tuple:
    """Compute per-resource monthly_hours for the diff command.

    Args:
        resource_changes: List of ResourceChange from plan_parser.
        cache: DurationCache instance for reading/writing cached durations.
        monthly_hours_override: When set, apply flat to all resources (skip cache).
        default_duration: Fallback duration in minutes for updated resources without cache.
        prompt_fn: Optional callback for interactive prompting when a new triggered
                   resource has no cached duration. Signature: (label, resource_type, schedule) -> float.
                   When None, default_duration is used instead of prompting.

    Returns:
        (hours_map, task_durations, cache_dirty) where:
        - hours_map keys are "resource_type:resource_name"
        - task_durations keys are ("job"|"pipeline", resource_name, task_key|None)
        - cache_dirty signals the cache was mutated and must be saved
    """
    task_durations: Dict[tuple, float] = {}

    if monthly_hours_override is not None:
        hours_map = {
            f"{rc.resource_type}:{rc.resource_name}": monthly_hours_override
            for rc in resource_changes
        }
        return hours_map, task_durations, False

    calc = RuntimeCalculator()
    hours_map: Dict[str, float] = {}
    cache_dirty = False

    for rc in resource_changes:
        rkey = f"{rc.resource_type}:{rc.resource_name}"
        rtype_short = "job" if rc.resource_type == "databricks_job" else "pipeline"

        if rc.is_continuous:
            hours_map[rkey] = 730.0
            continue

        if rc.action == "delete":
            all_durations = cache.get_all_for_resource(rtype_short, rc.resource_name)
            if all_durations and rc.cron_expression:
                total_minutes = sum(all_durations.values())
                runtime = calc.calculate_triggered(rc.cron_expression, total_minutes)
                hours_map[rkey] = runtime.monthly_hours
                for tk, dur in all_durations.items():
                    task_durations[(rtype_short, rc.resource_name, tk)] = dur
            else:
                hours_map[rkey] = 730.0
            removed = cache.delete_resource(rtype_short, rc.resource_name)
            if removed:
                cache_dirty = True
            continue

        if rc.cron_expression is None and rc.periodic_interval is None:
            hours_map[rkey] = 0.0
            continue

        if rc.cron_expression:
            schedule_label = rc.cron_expression

            def _monthly_hours(total_minutes: float, cron=rc.cron_expression) -> float:
                return calc.calculate_triggered(cron, total_minutes).monthly_hours
        else:
            runs_pm = estimate_monthly_runs_from_trigger_type(
                {"periodic": {"interval": rc.periodic_interval, "unit": rc.periodic_unit}}
            )
            schedule_label = f"Every {rc.periodic_interval} {rc.periodic_unit}"

            def _monthly_hours(total_minutes: float, runs=runs_pm) -> float:
                return calc.calculate_triggered_with_runs(runs, total_minutes).monthly_hours

        if rtype_short == "pipeline":
            cached = cache.get("pipeline", rc.resource_name, None)
            if cached is not None:
                dur = cached
            elif rc.action == "create" and prompt_fn is not None:
                dur = prompt_fn(rc.resource_name, "pipeline", schedule_label)
                cache.set("pipeline", rc.resource_name, None, dur, source="diff")
                cache_dirty = True
            else:
                dur = default_duration
            task_durations[("pipeline", rc.resource_name, None)] = dur
            hours_map[rkey] = _monthly_hours(dur)
        else:
            if rc.task_keys:
                durations: List[float] = []
                for tk in rc.task_keys:
                    cached_tk = cache.get("job", rc.resource_name, tk)
                    if cached_tk is not None:
                        dur = cached_tk
                    elif rc.action == "create" and prompt_fn is not None:
                        dur = prompt_fn(f"{rc.resource_name} / {tk}", "job", schedule_label)
                        cache.set("job", rc.resource_name, tk, dur, source="diff")
                        cache_dirty = True
                    else:
                        dur = default_duration
                    task_durations[("job", rc.resource_name, tk)] = dur
                    durations.append(dur)
                hours_map[rkey] = _monthly_hours(sum(durations))
            else:
                hours_map[rkey] = 730.0

    return hours_map, task_durations, cache_dirty


# ─── Public API ───────────────────────────────────────────────────────────────

def build_cost_diff(
    cluster_changes: List[ClusterChange],
    pricing_service: PricingService,
    tier: Tier,
    monthly_hours: float = 730.0,
    resource_hours: Optional[Dict[str, float]] = None,
) -> List[ClusterCostDiff]:
    """Compute a cost delta for each ClusterChange.

    Args:
        cluster_changes: Output of plan_parser.extract_cluster_changes().
        pricing_service: Initialised PricingService (region + tier).
        tier: Pricing tier (passed through for context).
        monthly_hours: Flat monthly runtime hours when resource_hours not provided.
        resource_hours: Optional per-resource hours map keyed by "resource_type:resource_name".
    """

    def _get_hours(change: ClusterChange) -> float:
        if resource_hours:
            key = f"{change.resource_type}:{change.resource_name}"
            return resource_hours.get(key, monthly_hours)
        return monthly_hours

    results: List[ClusterCostDiff] = []

    for change in cluster_changes:
        before_cluster = change.before
        after_cluster = change.after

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
            pass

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
            pass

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
