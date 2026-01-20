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
            jobs[job_key] = Job(**job_data)

        # Parse warehouses
        warehouses = {}
        for wh_key, wh_data in resources_dict.get("warehouses", {}).items():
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
