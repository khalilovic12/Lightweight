"""Parse Databricks bundle YAML into structured resources."""

from typing import Dict, Any
from pydantic import ValidationError

from dbcost.models import (
    BundleResources,
    Job,
    Warehouse,
    Pipeline,
)
from dbcost.exceptions import ValidationError as DbcostValidationError


def parse_bundle(bundle_config: Dict[str, Any]) -> BundleResources:
    """Parse bundle configuration into structured resources.

    Args:
        bundle_config: Validated bundle configuration dict

    Returns:
        BundleResources with parsed jobs, warehouses, and pipelines

    Raises:
        DbcostValidationError: If resource parsing fails
    """
    resources_dict = bundle_config.get("resources", {})

    try:
        # Parse jobs
        jobs = {}
        for job_key, job_data in resources_dict.get("jobs", {}).items():
            # Promote sql_task.warehouse_id to task root level so resolve_task_cluster
            # can detect SQL warehouse tasks (Databricks schema nests it under sql_task,
            # not at the task root).
            normalized_tasks = []
            for task in job_data.get("tasks", []):
                if "sql_task" in task and "warehouse_id" not in task:
                    wh_id = task["sql_task"].get("warehouse_id")
                    if wh_id:
                        task = {**task, "warehouse_id": wh_id}
                normalized_tasks.append(task)
            jobs[job_key] = Job(**{**job_data, "tasks": normalized_tasks})

        # Parse warehouses — Databricks bundle schema uses "sql_warehouses" key
        warehouses = {}
        for wh_key, wh_data in resources_dict.get("sql_warehouses", {}).items():
            warehouses[wh_key] = Warehouse(**wh_data)

        # Parse pipelines
        pipelines = {}
        for pl_key, pl_data in resources_dict.get("pipelines", {}).items():
            pipelines[pl_key] = Pipeline(**pl_data)

        return BundleResources(
            jobs=jobs,
            warehouses=warehouses,
            pipelines=pipelines
        )

    except ValidationError as e:
        raise DbcostValidationError(
            f"Failed to parse bundle resources:\n{str(e)}"
        )
