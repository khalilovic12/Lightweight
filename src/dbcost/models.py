"""Pydantic models for Databricks bundle resources."""

import warnings
warnings.filterwarnings("ignore", message='Field name "schema"')

from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field


class AutoscaleConfig(BaseModel):
    """Cluster autoscaling configuration."""
    min_workers: int
    max_workers: int


class AzureAttributes(BaseModel):
    """Azure-specific cluster attributes."""
    availability: Optional[str] = None
    first_on_demand: Optional[int] = None
    spot_bid_max_price: Optional[float] = None


class ClusterConfig(BaseModel):
    """Cluster configuration for jobs and pipelines."""
    model_config = {"extra": "allow"}  # Allow extra fields like spark_conf, custom_tags, etc.

    spark_version: Optional[str] = None
    node_type_id: str
    driver_node_type_id: Optional[str] = None  # Optional separate driver node type
    num_workers: Optional[int] = None
    autoscale: Optional[AutoscaleConfig] = None
    azure_attributes: Optional[AzureAttributes] = None
    enable_photon: bool = False
    runtime_engine: Optional[str] = None

    @classmethod
    def from_tf_attributes(cls, attrs: dict) -> "ClusterConfig":
        """Build a ClusterConfig from raw Terraform new_cluster attributes.

        In the Terraform plan JSON, nested blocks (autoscale, azure_attributes)
        are represented as lists with one element when present, or empty lists
        when absent. This method normalises that representation.

        Args:
            attrs: The new_cluster dict from a terraform plan resource_change.

        Returns:
            A ClusterConfig instance.
        """
        autoscale_list = attrs.get("autoscale") or []
        autoscale_raw = autoscale_list[0] if autoscale_list else None

        azure_list = attrs.get("azure_attributes") or []
        azure_raw = azure_list[0] if azure_list else None

        return cls(
            node_type_id=attrs.get("node_type_id", ""),
            driver_node_type_id=attrs.get("driver_node_type_id"),
            num_workers=attrs.get("num_workers"),
            autoscale=AutoscaleConfig(**autoscale_raw) if autoscale_raw else None,
            azure_attributes=AzureAttributes(**azure_raw) if azure_raw else None,
            enable_photon=attrs.get("enable_photon", False),
            runtime_engine=attrs.get("runtime_engine"),
            spark_version=attrs.get("spark_version"),
        )


class ScheduleConfig(BaseModel):
    """Job schedule configuration (cron-based, via the `schedule` key)."""
    model_config = {"extra": "allow"}  # Allow extra fields like pause_status

    quartz_cron_expression: str
    timezone_id: str = "UTC"


class PeriodicTriggerConfig(BaseModel):
    """Databricks periodic trigger (simple interval-based scheduling)."""

    interval: int
    unit: str  # HOURS | DAYS | WEEKS


class JobTriggerConfig(BaseModel):
    """Job trigger configuration (via the `trigger` key).

    A trigger is either cron-based or periodic — not both simultaneously.
    `cron` reuses ScheduleConfig since the nested structure is identical.
    """

    cron: Optional[ScheduleConfig] = None
    periodic: Optional[PeriodicTriggerConfig] = None


class JobCluster(BaseModel):
    """Job-level cluster definition that can be shared across tasks."""
    model_config = {"extra": "allow"}

    job_cluster_key: str
    new_cluster: ClusterConfig


class TaskConfig(BaseModel):
    """Job task configuration."""
    model_config = {"extra": "allow"}  # Allow extra fields like spark_python_task, notebook_task, etc.

    task_key: str
    new_cluster: Optional[ClusterConfig] = None
    job_cluster_key: Optional[str] = None  # Reference to job-level cluster
    existing_cluster_id: Optional[str] = None  # Reference to existing cluster (skipped in cost calculation)
    warehouse_id: Optional[str] = None  # Reference to SQL warehouse (for SQL tasks)
    pipeline_task: Optional[Dict[str, Any]] = None  # DLT pipeline trigger task (cost lives on the pipeline resource)
    disabled: bool = False  # Whether the task is disabled (excluded from cost calculations)


class Job(BaseModel):
    """Databricks job resource."""
    model_config = {"extra": "allow"}  # Allow extra fields

    name: str
    schedule: Optional[ScheduleConfig] = None     # cron-based: schedule.quartz_cron_expression
    trigger: Optional[JobTriggerConfig] = None    # interval-based: trigger.periodic or trigger.cron
    job_clusters: List[JobCluster] = Field(default_factory=list)
    tasks: List[TaskConfig] = Field(default_factory=list)
    continuous: Optional[Dict[str, Any]] = None


class Warehouse(BaseModel):
    """SQL Warehouse resource."""
    name: str
    cluster_size: str
    min_num_clusters: int = 1
    max_num_clusters: int = 1
    auto_stop_mins: int = 20
    enable_serverless_compute: bool = False


class PipelineClusterConfig(BaseModel):
    """DLT pipeline cluster configuration."""
    model_config = {"extra": "allow"}

    label: str = "default"
    node_type_id: str
    driver_node_type_id: Optional[str] = None  # Optional separate driver node type
    num_workers: Optional[int] = None
    autoscale: Optional[AutoscaleConfig] = None
    azure_attributes: Optional[AzureAttributes] = None  # For spot instance configuration
    enable_photon: bool = False  # Photon optimization (preferred over configuration dict)
    spark_version: Optional[str] = None


class PipelineCronTrigger(BaseModel):
    """DLT pipeline cron trigger configuration."""
    quartz_cron_expression: str
    timezone_id: str = "UTC"


class PipelineTrigger(BaseModel):
    """DLT pipeline trigger configuration."""
    cron: Optional[PipelineCronTrigger] = None


class Pipeline(BaseModel):
    """DLT pipeline resource.

    Based on Azure Databricks Asset Bundle pipeline schema:
    https://learn.microsoft.com/en-us/azure/databricks/dev-tools/bundles/resources#pipeline

    The storage field is optional for:
    - Serverless pipelines (serverless=true)
    - Unity Catalog pipelines with catalog/schema specified

    When storage is not specified, Databricks uses default locations based on:
    - Unity Catalog managed storage (catalog + schema)
    - Workspace defaults (dbfs:/pipelines/)
    """
    model_config = {"extra": "allow"}  # Allow extra fields

    name: str
    storage: Optional[str] = None  # Optional - not required for serverless or Unity Catalog pipelines
    configuration: Dict[str, Any] = Field(default_factory=dict)
    trigger: Optional[PipelineTrigger] = None
    clusters: List[PipelineClusterConfig] = Field(default_factory=list)
    libraries: List[Dict[str, Any]] = Field(default_factory=list)
    continuous: Optional[bool] = None
    serverless: Optional[bool] = None  # Serverless compute flag
    photon: Optional[bool] = None  # Photon engine flag
    catalog: Optional[str] = None  # Unity Catalog catalog name
    schema: Optional[str] = None  # Unity Catalog schema name
    target: Optional[str] = None  # Legacy target schema (deprecated, use schema instead)
    edition: Optional[str] = None  # CORE, PRO, or ADVANCED
    channel: Optional[str] = None  # current or preview
    development: Optional[bool] = None  # Development mode flag


class BundleResources(BaseModel):
    """Parsed bundle resources."""
    jobs: Dict[str, Job] = Field(default_factory=dict)
    warehouses: Dict[str, Warehouse] = Field(default_factory=dict)
    pipelines: Dict[str, Pipeline] = Field(default_factory=dict)
