"""Cost calculation engine for Databricks workloads.

Separates business logic (cost calculation, serverless detection, cluster resolution)
from CLI presentation (Rich tables, prompts).
"""

import re
from typing import Optional, Dict, Tuple, Any, List
from dataclasses import dataclass, field

from dbcost.models import (
    Job, Pipeline, Warehouse, BundleResources,
    ClusterConfig, JobCluster, TaskConfig, PipelineClusterConfig,
)
from dbcost.runtime import RuntimeCalculator
from dbcost.pricing import PricingService, DLTEdition


@dataclass
class ResourceCost:
    """Cost result for a single resource or task."""
    name: str
    resource_type: str  # "job", "pipeline", "warehouse"
    task_key: Optional[str] = None  # set for task-level entries; None for pipelines/warehouses
    monthly_hours: float = 0.0
    vm_cost: float = 0.0
    dbu_cost: float = 0.0
    total_cost: float = 0.0
    instance_name: Optional[str] = None
    num_workers: float = 0
    photon: bool = False
    edition: Optional[str] = None  # DLT edition
    availability_type: Optional[str] = None  # "SPOT", "SPOT_WITH_FALLBACK", "ON_DEMAND"
    status: str = "ok"  # "ok", "serverless", "existing_cluster", "error", "manual", "disabled"
    error_message: Optional[str] = None


@dataclass
class BreakdownResult:
    """Full breakdown result for all resources."""
    jobs: List[ResourceCost] = field(default_factory=list)
    pipelines: List[ResourceCost] = field(default_factory=list)
    warehouses: List[ResourceCost] = field(default_factory=list)
    serverless_jobs: List[str] = field(default_factory=list)
    serverless_pipelines: List[str] = field(default_factory=list)

    @property
    def total_cost(self) -> float:
        return sum(r.total_cost for r in self.jobs + self.pipelines + self.warehouses)

    @property
    def jobs_total(self) -> float:
        return sum(r.total_cost for r in self.jobs)

    @property
    def pipelines_total(self) -> float:
        return sum(r.total_cost for r in self.pipelines)

    @property
    def warehouses_total(self) -> float:
        return sum(r.total_cost for r in self.warehouses)


_AVAILABILITY_TO_PRICING = {
    "SPOT_AZURE": "spot",
    "ON_DEMAND_AZURE": "pay_as_you_go",
    "SPOT_WITH_FALLBACK_AZURE": "spot_with_fallback",
}

_AVAILABILITY_LABELS = {
    "SPOT_AZURE": "SPOT",
    "ON_DEMAND_AZURE": "ON_DEMAND",
    "SPOT_WITH_FALLBACK_AZURE": "SPOT_WITH_FALLBACK",
}


def resolve_pricing_model(azure_attributes) -> str:
    """Resolve VM pricing model key from cluster azure_attributes.

    Defaults to pay_as_you_go when azure_attributes is absent or availability is unset.
    """
    if azure_attributes is None or azure_attributes.availability is None:
        return "pay_as_you_go"
    return _AVAILABILITY_TO_PRICING.get(azure_attributes.availability, "pay_as_you_go")


def get_availability_label(azure_attributes) -> Optional[str]:
    """Return a short display label for the cluster availability type, or None."""
    if azure_attributes is None or azure_attributes.availability is None:
        return None
    return _AVAILABILITY_LABELS.get(azure_attributes.availability)


def is_serverless_job(job: Job) -> bool:
    """Check if a job uses serverless compute (no cluster, no warehouse, no pipeline_task config)."""
    return (
        not job.tasks or
        all(
            not task.new_cluster and not task.job_cluster_key
            and not task.existing_cluster_id and not task.warehouse_id
            and not task.pipeline_task
            for task in job.tasks
        )
    )


def is_serverless_pipeline(pipeline: Pipeline) -> bool:
    """Check if a pipeline uses serverless compute."""
    return (
        pipeline.serverless is True or
        pipeline.configuration.get("serverless", False) or
        not pipeline.clusters or len(pipeline.clusters) == 0
    )


def resolve_warehouse_from_ref(
    warehouse_id: str,
    warehouses: Dict[str, Warehouse],
) -> Optional[Warehouse]:
    """Resolve a bundle variable reference like ${resources.sql_warehouses.KEY.id}
    to the corresponding Warehouse model, or None if unresolvable."""
    match = re.match(r'^\$\{resources\.sql_warehouses\.([^.]+)\.id\}$', warehouse_id)
    if match:
        return warehouses.get(match.group(1))
    return None


def resolve_pipeline_key_from_ref(pipeline_id: str) -> Optional[str]:
    """Extract pipeline key from a bundle variable reference like ${resources.pipelines.KEY.id}.

    Returns the pipeline key string, or None if the reference does not match the pattern.
    """
    match = re.match(r'^\$\{resources\.pipelines\.([^.]+)\.id\}$', pipeline_id)
    if match:
        return match.group(1)
    return None


def resolve_task_cluster(
    task: TaskConfig,
    job_clusters: List[JobCluster]
) -> Tuple[Optional[ClusterConfig], Optional[str]]:
    """Resolve cluster configuration for a task.

    Resolution order:
    1. task.new_cluster (inline definition)
    2. task.job_cluster_key -> lookup in job_clusters
    3. task.existing_cluster_id -> return None with 'existing' flag
    4. task.warehouse_id -> return None with 'warehouse' flag
    5. task.pipeline_task -> return None with 'pipeline_task' flag (cost lives on the pipeline resource)

    Returns:
        Tuple of (ClusterConfig or None, status_flag)
        status_flag: None (resolved), 'existing', 'warehouse', 'pipeline_task', 'invalid'
    """
    if task.new_cluster:
        return (task.new_cluster, None)

    if task.job_cluster_key:
        for jc in job_clusters:
            if jc.job_cluster_key == task.job_cluster_key:
                return (jc.new_cluster, None)
        return (None, 'invalid')

    if task.existing_cluster_id:
        return (None, 'existing')

    if task.warehouse_id:
        return (None, 'warehouse')

    if task.pipeline_task:
        return (None, 'pipeline_task')

    return (None, None)


def extract_worker_count(cluster: Any) -> float:
    """Extract worker count from a cluster config (handles autoscale)."""
    if cluster.autoscale:
        min_w = cluster.autoscale.min_workers or 1
        max_w = cluster.autoscale.max_workers or 1
        return (min_w + max_w) / 2
    elif cluster.num_workers:
        return cluster.num_workers
    return 0


def detect_photon_job(cluster: ClusterConfig) -> bool:
    """Detect if Photon is enabled for a job cluster."""
    if cluster.enable_photon:
        return True
    if cluster.runtime_engine == "PHOTON":
        return True
    spark_conf = getattr(cluster, 'spark_conf', None)
    if spark_conf:
        return any(
            "photon" in k.lower() and str(v).lower() in ("true", "1", "yes")
            for k, v in spark_conf.items()
        )
    return False


def detect_photon_pipeline(pipeline: Pipeline, cluster: PipelineClusterConfig) -> bool:
    """Detect if Photon is enabled for a pipeline (multi-level check)."""
    # Priority 1: Cluster-level
    if cluster.enable_photon:
        return True
    # Priority 2: Configuration dict
    if (pipeline.configuration.get('enable_photon', False) or
            pipeline.configuration.get('photon_enabled', False)):
        return True
    # Priority 3: Pipeline-level field
    photon_value = pipeline.photon
    if photon_value is not None:
        return str(photon_value).lower() in ['true', '1', 'yes']
    return False


def resolve_dlt_edition(pipeline: Pipeline) -> DLTEdition:
    """Resolve DLT edition from pipeline fields.

    Priority: pipeline.edition (top-level field) > pipeline.configuration['edition'] > default 'pro'.
    Both the Databricks API format (edition at top level) and bundle configuration dict are supported.
    """
    edition_str = (pipeline.edition or pipeline.configuration.get('edition', 'pro')).lower()
    if edition_str == 'core':
        return DLTEdition.CORE
    elif edition_str == 'advanced':
        return DLTEdition.ADVANCED
    return DLTEdition.PRO


def calculate_monthly_hours(
    config_dict: Dict[str, Any],
    calc: RuntimeCalculator,
    resource_type: str,
    resource_name: str,
    default_duration: float,
    duration_overrides: Dict[Tuple[str, str, Optional[str]], float],
    task_key: Optional[str] = None,
) -> Optional[float]:
    """Calculate monthly hours for a resource or task. Returns None for manual-only resources."""
    if calc.is_continuous(config_dict):
        return RuntimeCalculator.CONTINUOUS_HOURS

    cron = calc.extract_cron(config_dict)
    if cron:
        duration = duration_overrides.get((resource_type, resource_name, task_key), default_duration)
        runtime = calc.calculate_from_config(config_dict, duration)
        return runtime.monthly_hours

    return None  # Manual trigger only


def calculate_job_costs(
    job_name: str,
    job: Job,
    calc: RuntimeCalculator,
    pricing_service: PricingService,
    default_duration: float,
    duration_overrides: Dict[Tuple[str, str, Optional[str]], float],
    warehouses: Optional[Dict[str, Warehouse]] = None,
    pipelines: Optional[Dict[str, "Pipeline"]] = None,
) -> List[ResourceCost]:
    """Calculate cost for each task in a job. Returns one ResourceCost per task."""
    job_dict = job.model_dump()

    # Determine job schedule mode once — applies to all tasks
    if calc.is_continuous(job_dict):
        job_is_continuous = True
        cron = None
    else:
        job_is_continuous = False
        cron = calc.extract_cron(job_dict)
        if not cron:
            return [ResourceCost(name=job_name, resource_type="job", status="manual")]

    if is_serverless_job(job):
        placeholder_hours = RuntimeCalculator.CONTINUOUS_HOURS if job_is_continuous else (
            calc.calculate_from_config(job_dict, default_duration).monthly_hours
        )
        return [ResourceCost(
            name=job_name, resource_type="job",
            monthly_hours=placeholder_hours, status="serverless"
        )]

    enabled_tasks = [task for task in job.tasks if not task.disabled]
    if not enabled_tasks:
        return [ResourceCost(name=job_name, resource_type="job", status="disabled")]

    results: List[ResourceCost] = []

    for task in enabled_tasks:
        cluster_config, status = resolve_task_cluster(task, job.job_clusters)

        if status == 'pipeline_task':
            task_duration = duration_overrides.get(("job", job_name, task.task_key), default_duration)
            task_monthly_hours = (
                RuntimeCalculator.CONTINUOUS_HOURS if job_is_continuous
                else calc.calculate_from_config(job_dict, task_duration).monthly_hours
            )
            pipeline_key = resolve_pipeline_key_from_ref(
                (task.pipeline_task or {}).get('pipeline_id', '')
            )
            if pipeline_key and pipelines and pipeline_key in pipelines:
                cost_result = calculate_pipeline_cost(
                    pipeline_key, pipelines[pipeline_key], calc, pricing_service,
                    default_duration, duration_overrides,
                    monthly_hours_override=task_monthly_hours,
                )
                results.append(ResourceCost(
                    name=job_name, resource_type="job", task_key=task.task_key,
                    monthly_hours=cost_result.monthly_hours,
                    vm_cost=cost_result.vm_cost,
                    dbu_cost=cost_result.dbu_cost,
                    total_cost=cost_result.total_cost,
                    instance_name=cost_result.instance_name,
                    num_workers=cost_result.num_workers,
                    photon=cost_result.photon,
                    availability_type=cost_result.availability_type,
                    edition=cost_result.edition,
                    status=cost_result.status,
                ))
            else:
                results.append(ResourceCost(
                    name=job_name, resource_type="job", task_key=task.task_key,
                    status="pipeline_task",
                    instance_name="DLT Pipeline",
                ))
            continue
        if status == 'existing':
            results.append(ResourceCost(
                name=job_name, resource_type="job", task_key=task.task_key,
                status="existing_cluster", error_message=task.existing_cluster_id
            ))
            continue
        if status == 'invalid':
            results.append(ResourceCost(
                name=job_name, resource_type="job", task_key=task.task_key,
                status="error", error_message=f"Invalid job_cluster_key: {task.job_cluster_key}"
            ))
            continue
        if status == 'warehouse':
            task_duration = duration_overrides.get(
                ("job", job_name, task.task_key), default_duration
            )
            task_monthly_hours = (
                RuntimeCalculator.CONTINUOUS_HOURS if job_is_continuous
                else calc.calculate_from_config(job_dict, task_duration).monthly_hours
            )
            wh = resolve_warehouse_from_ref(task.warehouse_id or "", warehouses or {})
            if wh:
                wh_type = "Serverless" if wh.enable_serverless_compute else "Classic"
                instance_label = f"{wh.cluster_size} SQL {wh_type}"
                try:
                    cost = pricing_service.calculate_warehouse_cost(
                        cluster_size=wh.cluster_size,
                        serverless=wh.enable_serverless_compute,
                        monthly_hours=task_monthly_hours,
                    )
                    results.append(ResourceCost(
                        name=job_name, resource_type="job", task_key=task.task_key,
                        monthly_hours=task_monthly_hours,
                        vm_cost=cost['vm_cost'],
                        dbu_cost=cost['dbu_cost'],
                        total_cost=cost['total_cost'],
                        instance_name=instance_label,
                        status="warehouse",
                    ))
                except (ValueError, KeyError) as e:
                    results.append(ResourceCost(
                        name=job_name, resource_type="job", task_key=task.task_key,
                        monthly_hours=task_monthly_hours,
                        instance_name=instance_label,
                        status="error",
                        error_message=str(e),
                    ))
            else:
                results.append(ResourceCost(
                    name=job_name, resource_type="job", task_key=task.task_key,
                    monthly_hours=task_monthly_hours,
                    instance_name="SQL Warehouse",
                    status="warehouse",
                ))
            continue

        if cluster_config is None:
            continue

        # Compute task-specific monthly hours using task-level duration override
        if job_is_continuous:
            task_monthly_hours = RuntimeCalculator.CONTINUOUS_HOURS
        else:
            task_duration = duration_overrides.get(
                ("job", job_name, task.task_key), default_duration
            )
            runtime = calc.calculate_from_config(job_dict, task_duration)
            task_monthly_hours = runtime.monthly_hours

        instance_name = cluster_config.node_type_id
        num_workers = extract_worker_count(cluster_config)
        photon_enabled = detect_photon_job(cluster_config)
        driver_node_type = getattr(cluster_config, 'driver_node_type_id', None)
        pricing_model = resolve_pricing_model(cluster_config.azure_attributes)
        first_on_demand = cluster_config.azure_attributes.first_on_demand if cluster_config.azure_attributes else None
        availability_label = get_availability_label(cluster_config.azure_attributes)

        try:
            cost = pricing_service.calculate_cluster_cost(
                instance_name=instance_name,
                num_workers=num_workers,
                workload_type="jobs",
                photon=photon_enabled,
                monthly_hours=task_monthly_hours,
                pricing_model=pricing_model,
                driver_node_type=driver_node_type,
                first_on_demand=first_on_demand,
            )
            results.append(ResourceCost(
                name=job_name, resource_type="job", task_key=task.task_key,
                monthly_hours=task_monthly_hours,
                vm_cost=cost['vm_cost'],
                dbu_cost=cost['dbu_cost'],
                total_cost=cost['total_cost'],
                instance_name=instance_name,
                num_workers=num_workers,
                photon=photon_enabled,
                availability_type=availability_label,
            ))
        except (ValueError, KeyError) as e:
            results.append(ResourceCost(
                name=job_name, resource_type="job", task_key=task.task_key,
                monthly_hours=task_monthly_hours,
                instance_name=instance_name,
                num_workers=num_workers,
                status="error",
                error_message=str(e),
            ))

    if not results:
        return [ResourceCost(name=job_name, resource_type="job", status="manual")]

    return results


def calculate_pipeline_cost(
    pipeline_name: str,
    pipeline: Pipeline,
    calc: RuntimeCalculator,
    pricing_service: PricingService,
    default_duration: float,
    duration_overrides: Dict[Tuple[str, str, Optional[str]], float],
    monthly_hours_override: Optional[float] = None,
) -> ResourceCost:
    """Calculate cost for a single pipeline.

    Args:
        monthly_hours_override: When set, skip schedule-based hour calculation and use this
            value directly. Used when a pipeline is triggered by a job (the job's schedule
            determines how many hours the pipeline runs per month).
    """
    pipeline_dict = pipeline.model_dump()

    if monthly_hours_override is not None:
        monthly_hours = monthly_hours_override
    else:
        monthly_hours = calculate_monthly_hours(
            pipeline_dict, calc, "pipeline", pipeline_name, default_duration, duration_overrides, task_key=None
        )
        if monthly_hours is None:
            return ResourceCost(name=pipeline_name, resource_type="pipeline", status="manual")

    if is_serverless_pipeline(pipeline):
        return ResourceCost(
            name=pipeline_name, resource_type="pipeline",
            monthly_hours=monthly_hours, status="serverless"
        )

    cluster = pipeline.clusters[0]
    num_workers = extract_worker_count(cluster)
    photon_enabled = detect_photon_pipeline(pipeline, cluster)
    edition = resolve_dlt_edition(pipeline)
    instance_name = cluster.node_type_id
    driver_node_type = getattr(cluster, 'driver_node_type_id', None)
    driver_instance_name = driver_node_type or instance_name
    pricing_model = resolve_pricing_model(cluster.azure_attributes)
    first_on_demand = cluster.azure_attributes.first_on_demand if cluster.azure_attributes else None
    availability_label = get_availability_label(cluster.azure_attributes)

    try:
        # DBU cost (DLT-specific rates)
        if driver_node_type and driver_node_type != instance_name:
            driver_instance = pricing_service.get_instance_pricing(driver_node_type)
            driver_dbu_count = driver_instance.get("dbu_count")
            worker_instance = pricing_service.get_instance_pricing(instance_name)
            worker_dbu_count = worker_instance.get("dbu_count")
            if driver_dbu_count is None or worker_dbu_count is None:
                raise ValueError(f"DBU count not found for driver {driver_node_type} or worker {instance_name}")
            if photon_enabled:
                dbu_hourly = driver_dbu_count + (worker_dbu_count * num_workers * 2)
            else:
                dbu_hourly = driver_dbu_count + (worker_dbu_count * num_workers)
        else:
            instance_pricing = pricing_service.get_instance_pricing(instance_name)
            dbu_count = instance_pricing.get("dbu_count")
            if dbu_count is None:
                raise ValueError(f"DBU count not found for instance {instance_name}")
            if photon_enabled:
                dbu_hourly = dbu_count * (num_workers * 2 + 1)
            else:
                dbu_hourly = dbu_count * (num_workers + 1)

        dlt_rate = pricing_service.get_dlt_rate(edition, photon=False)
        dbu_cost_monthly = dbu_hourly * dlt_rate * monthly_hours

        # VM cost — included for non-serverless DLT pipelines
        if first_on_demand is not None and first_on_demand >= 1:
            driver_vm_hourly = pricing_service.get_vm_price(driver_instance_name, "pay_as_you_go")
        else:
            driver_vm_hourly = pricing_service.get_vm_price(driver_instance_name, pricing_model)

        if first_on_demand is not None and first_on_demand >= 1 and num_workers > 0:
            on_demand_workers = max(0, min(num_workers, first_on_demand - 1))
            spot_workers = num_workers - on_demand_workers
            worker_vm_hourly = (
                on_demand_workers * pricing_service.get_vm_price(instance_name, "pay_as_you_go")
                + spot_workers * pricing_service.get_vm_price(instance_name, pricing_model)
            )
        else:
            worker_vm_hourly = pricing_service.get_vm_price(instance_name, pricing_model) * num_workers

        vm_cost_monthly = round((driver_vm_hourly + worker_vm_hourly) * monthly_hours, 2)
        total_cost_monthly = round(dbu_cost_monthly + vm_cost_monthly, 2)

        return ResourceCost(
            name=pipeline_name, resource_type="pipeline",
            monthly_hours=monthly_hours,
            vm_cost=vm_cost_monthly,
            dbu_cost=round(dbu_cost_monthly, 2),
            total_cost=total_cost_monthly,
            instance_name=instance_name,
            num_workers=num_workers,
            photon=photon_enabled,
            edition=edition.value,
            availability_type=availability_label,
        )
    except (ValueError, KeyError) as e:
        return ResourceCost(
            name=pipeline_name, resource_type="pipeline",
            monthly_hours=monthly_hours,
            instance_name=instance_name,
            num_workers=num_workers,
            status="error",
            error_message=str(e),
        )


def calculate_warehouse_cost(
    wh_name: str,
    warehouse: Warehouse,
    pricing_service: PricingService,
) -> ResourceCost:
    """Calculate cost for a single warehouse."""
    monthly_hours = 730.0

    try:
        cost = pricing_service.calculate_warehouse_cost(
            cluster_size=warehouse.cluster_size,
            serverless=warehouse.enable_serverless_compute,
            monthly_hours=monthly_hours,
        )
        return ResourceCost(
            name=wh_name, resource_type="warehouse",
            monthly_hours=monthly_hours,
            vm_cost=cost['vm_cost'],
            dbu_cost=cost['dbu_cost'],
            total_cost=cost['total_cost'],
            instance_name=warehouse.cluster_size,
        )
    except Exception as e:
        return ResourceCost(
            name=wh_name, resource_type="warehouse",
            monthly_hours=monthly_hours,
            status="error",
            error_message=str(e),
        )


def calculate_breakdown(
    resources: BundleResources,
    calc: RuntimeCalculator,
    pricing_service: PricingService,
    default_duration: float,
    duration_overrides: Dict[Tuple[str, str, Optional[str]], float],
) -> BreakdownResult:
    """Calculate full cost breakdown for all resources."""
    result = BreakdownResult()

    # Collect pipeline keys that are triggered (and inlined) via job pipeline_task references
    inlined_pipeline_keys = {
        resolve_pipeline_key_from_ref(task.pipeline_task.get('pipeline_id', ''))
        for job in resources.jobs.values()
        for task in job.tasks
        if task.pipeline_task
    } - {None}

    for job_name, job in resources.jobs.items():
        costs = calculate_job_costs(
            job_name, job, calc, pricing_service,
            default_duration, duration_overrides,
            warehouses=resources.warehouses,
            pipelines=resources.pipelines,
        )
        result.jobs.extend(costs)
        if any(c.status == "serverless" for c in costs):
            result.serverless_jobs.append(job_name)

    for pipeline_name, pipeline in resources.pipelines.items():
        if pipeline_name in inlined_pipeline_keys:
            continue  # cost is already shown inline in the jobs table
        cost = calculate_pipeline_cost(
            pipeline_name, pipeline, calc, pricing_service,
            default_duration, duration_overrides,
        )
        result.pipelines.append(cost)
        if cost.status == "serverless":
            result.serverless_pipelines.append(pipeline_name)

    return result
