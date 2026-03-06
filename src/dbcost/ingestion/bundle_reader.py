"""Bundle reader: load and parse databricks.yml into typed models.

Merges the former validation.py (YAML I/O) and parser.py (dict → Pydantic)
into a single entry point: read_bundle(path) -> BundleResources.
"""

from pathlib import Path
from typing import Dict, Any

import yaml
from pydantic import ValidationError

from dbcost.domain.models import BundleResources, Job, Warehouse, Pipeline
from dbcost.domain.exceptions import BundleFileNotFoundError, InvalidYAMLError
from dbcost.domain.exceptions import ValidationError as DbcostValidationError


def validate_databricks_bundle(bundle_path: Path) -> Dict[str, Any]:
    """Load databricks.yml and return the raw parsed dict (YAML loading only)."""
    return _load_yaml(bundle_path)


def parse_bundle(bundle_config: Dict[str, Any]) -> BundleResources:
    """Parse a bundle configuration dict into typed models."""
    return _parse(bundle_config)


def read_bundle(bundle_path: Path) -> BundleResources:
    """Load and parse databricks.yml into typed models.

    Args:
        bundle_path: Path to databricks.yml file

    Returns:
        BundleResources with parsed jobs, warehouses, and pipelines

    Raises:
        BundleFileNotFoundError: If the file cannot be opened
        InvalidYAMLError: If YAML syntax is invalid
        DbcostValidationError: If resource parsing fails
    """
    bundle_config = _load_yaml(bundle_path)
    return _parse(bundle_config)


def _load_yaml(bundle_path: Path) -> Dict[str, Any]:
    """Load databricks.yml and parse it as YAML."""
    try:
        with open(bundle_path, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f) or {}
    except OSError as e:
        raise BundleFileNotFoundError(str(e)) from e
    except yaml.YAMLError as e:
        raise InvalidYAMLError(
            f"Invalid YAML syntax in {bundle_path}:\n{str(e)}"
        ) from e


def _parse(bundle_config: Dict[str, Any]) -> BundleResources:
    """Parse bundle configuration dict into structured resources."""
    resources_dict = bundle_config.get("resources", {})

    try:
        jobs = {}
        for job_key, job_data in resources_dict.get("jobs", {}).items():
            # Promote sql_task.warehouse_id to task root level so resolve_task_cluster
            # can detect SQL warehouse tasks (Databricks schema nests it under sql_task).
            normalized_tasks = []
            for task in job_data.get("tasks", []):
                if "sql_task" in task and "warehouse_id" not in task:
                    wh_id = task["sql_task"].get("warehouse_id")
                    if wh_id:
                        task = {**task, "warehouse_id": wh_id}
                normalized_tasks.append(task)
            jobs[job_key] = Job(**{**job_data, "tasks": normalized_tasks})

        # Databricks bundle schema uses "sql_warehouses" key
        warehouses = {}
        for wh_key, wh_data in resources_dict.get("sql_warehouses", {}).items():
            warehouses[wh_key] = Warehouse(**wh_data)

        pipelines = {}
        for pl_key, pl_data in resources_dict.get("pipelines", {}).items():
            pipelines[pl_key] = Pipeline(**pl_data)

        return BundleResources(
            jobs=jobs,
            warehouses=warehouses,
            pipelines=pipelines,
        )

    except ValidationError as e:
        raise DbcostValidationError(
            f"Failed to parse bundle resources:\n{str(e)}"
        )
