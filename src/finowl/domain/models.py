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
    model_config = {"extra": "allow"}

    spark_version: Optional[str] = None
    node_type_id: str
    driver_node_type_id: Optional[str] = None
    num_workers: Optional[int] = None
    autoscale: Optional[AutoscaleConfig] = None
    azure_attributes: Optional[AzureAttributes] = None
    enable_photon: bool = False
    runtime_engine: Optional[str] = None
    custom_tags: Dict[str, str] = Field(default_factory=dict)
    policy_id: Optional[str] = None


class ScheduleConfig(BaseModel):
    """Job schedule configuration (cron-based, via the `schedule` key)."""
    model_config = {"extra": "allow"}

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
    model_config = {"extra": "allow"}

    task_key: str
    new_cluster: Optional[ClusterConfig] = None
    job_cluster_key: Optional[str] = None
    existing_cluster_id: Optional[str] = None
    warehouse_id: Optional[str] = None
    pipeline_task: Optional[Dict[str, Any]] = None
    disabled: bool = False


class Job(BaseModel):
    """Databricks job resource."""
    model_config = {"extra": "allow"}

    name: str
    tags: Dict[str, str] = Field(default_factory=dict)
    schedule: Optional[ScheduleConfig] = None
    trigger: Optional[JobTriggerConfig] = None
    job_clusters: List[JobCluster] = Field(default_factory=list)
    tasks: List[TaskConfig] = Field(default_factory=list)
    continuous: Optional[Dict[str, Any]] = None


class Warehouse(BaseModel):
    """SQL Warehouse resource."""
    model_config = {"extra": "allow"}

    name: str
    tags: Dict[str, str] = Field(default_factory=dict)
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
    driver_node_type_id: Optional[str] = None
    num_workers: Optional[int] = None
    autoscale: Optional[AutoscaleConfig] = None
    azure_attributes: Optional[AzureAttributes] = None
    enable_photon: bool = False
    spark_version: Optional[str] = None
    custom_tags: Dict[str, str] = Field(default_factory=dict)
    policy_id: Optional[str] = None


class PipelineCronTrigger(BaseModel):
    """DLT pipeline cron trigger configuration."""
    quartz_cron_expression: str
    timezone_id: str = "UTC"


class PipelineTrigger(BaseModel):
    """DLT pipeline trigger configuration."""
    cron: Optional[PipelineCronTrigger] = None


class Pipeline(BaseModel):
    """DLT pipeline resource."""
    model_config = {"extra": "allow"}

    name: str
    tags: Dict[str, str] = Field(default_factory=dict)
    storage: Optional[str] = None
    configuration: Dict[str, Any] = Field(default_factory=dict)
    trigger: Optional[PipelineTrigger] = None
    clusters: List[PipelineClusterConfig] = Field(default_factory=list)
    libraries: List[Dict[str, Any]] = Field(default_factory=list)
    continuous: Optional[bool] = None
    serverless: Optional[bool] = None
    photon: Optional[bool] = None
    catalog: Optional[str] = None
    schema: Optional[str] = None
    target: Optional[str] = None
    edition: Optional[str] = None
    channel: Optional[str] = None
    development: Optional[bool] = None


class BundleResources(BaseModel):
    """Parsed bundle resources."""
    jobs: Dict[str, Job] = Field(default_factory=dict)
    warehouses: Dict[str, Warehouse] = Field(default_factory=dict)
    pipelines: Dict[str, Pipeline] = Field(default_factory=dict)
