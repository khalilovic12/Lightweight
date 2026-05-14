"""Terraform plan JSON parser — data extraction only (no subprocess calls).

Extracts cluster-level and resource-level changes from a parsed terraform plan
dict. All before/after cluster attributes are converted to typed ClusterConfig
objects here so callers (services/diff_engine.py) never deal with raw TF dicts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from finowl.domain.models import ClusterConfig, AutoscaleConfig, AzureAttributes


# ─── ClusterConfig factory ────────────────────────────────────────────────────

def cluster_config_from_tf_attrs(attrs: dict) -> ClusterConfig:
    """Build a ClusterConfig from raw Terraform new_cluster attributes.

    In the Terraform plan JSON, nested blocks (autoscale, azure_attributes)
    are represented as lists with one element when present, or empty lists
    when absent. This function normalises that representation.

    Args:
        attrs: The new_cluster dict from a terraform plan resource_change.

    Returns:
        A ClusterConfig instance.
    """
    autoscale_list = attrs.get("autoscale") or []
    autoscale_raw = autoscale_list[0] if autoscale_list else None

    azure_list = attrs.get("azure_attributes") or []
    azure_raw = azure_list[0] if azure_list else None

    return ClusterConfig(
        node_type_id=attrs.get("node_type_id", ""),
        driver_node_type_id=attrs.get("driver_node_type_id"),
        num_workers=attrs.get("num_workers"),
        autoscale=AutoscaleConfig(**autoscale_raw) if autoscale_raw else None,
        azure_attributes=AzureAttributes(**azure_raw) if azure_raw else None,
        enable_photon=attrs.get("enable_photon", False),
        runtime_engine=attrs.get("runtime_engine"),
        spark_version=attrs.get("spark_version"),
    )


# ─── Change dataclasses ───────────────────────────────────────────────────────

@dataclass
class ClusterChange:
    """Cluster-level diff extracted from a terraform plan resource_change.

    before/after are typed ClusterConfig objects (or None for create/delete).
    """

    resource_type: str         # "databricks_job" | "databricks_pipeline"
    resource_name: str
    cluster_key: str
    action: str                # "create" | "update" | "delete"
    before: Optional[ClusterConfig]
    after: Optional[ClusterConfig]
    pipeline_edition: Optional[str] = field(default=None)


@dataclass
class ResourceChange:
    """Resource-level change with scheduling metadata, extracted from a TF plan.

    One ResourceChange per databricks_job or databricks_pipeline resource_change.
    Provides the scheduling context needed by the diff command.
    """

    resource_type: str                    # "databricks_job" | "databricks_pipeline"
    resource_name: str
    action: str                           # "create" | "update" | "delete"
    is_continuous: bool
    cron_expression: Optional[str]
    task_keys: list
    pipeline_edition: Optional[str] = field(default=None)
    periodic_interval: Optional[int] = field(default=None)
    periodic_unit: Optional[str] = field(default=None)
    pipeline_task_keys: list = field(default_factory=list)


# ─── Internal helpers ─────────────────────────────────────────────────────────

def _normalize_action(actions: list[str]) -> str:
    """Collapse terraform actions list into a single action string."""
    if "create" in actions and "delete" in actions:
        return "update"
    if actions == ["create"]:
        return "create"
    if actions == ["delete"]:
        return "delete"
    return "update"


# ─── Public extraction API ────────────────────────────────────────────────────

def extract_cluster_changes(tf_plan: dict) -> list[ClusterChange]:
    """Extract cluster-level changes from a terraform plan JSON dict.

    Skips no-op resources and non-Databricks resource types.

    Args:
        tf_plan: Parsed output of 'terraform show -json'.

    Returns:
        List of ClusterChange, one per changed cluster.
    """
    changes: list[ClusterChange] = []

    for rc in tf_plan.get("resource_changes", []):
        resource_type: str = rc.get("type", "")
        resource_name: str = rc.get("name", "")
        change: dict = rc.get("change", {})
        actions: list[str] = change.get("actions", ["no-op"])

        if actions == ["no-op"]:
            continue

        if resource_type not in ("databricks_job", "databricks_pipeline"):
            continue

        action = _normalize_action(actions)
        before_resource: Optional[dict] = change.get("before")
        after_resource: Optional[dict] = change.get("after")

        if resource_type == "databricks_job":
            changes.extend(
                _extract_job_cluster_changes(resource_name, action, before_resource, after_resource)
            )
        else:
            changes.extend(
                _extract_pipeline_cluster_changes(resource_name, action, before_resource, after_resource)
            )

    return changes


def _extract_job_cluster_changes(
    resource_name: str,
    action: str,
    before_resource: Optional[dict],
    after_resource: Optional[dict],
) -> list[ClusterChange]:
    """Build ClusterChange entries for a databricks_job resource."""
    def get_clusters(resource: Optional[dict]) -> dict[str, dict]:
        if resource is None:
            return {}
        result: dict[str, dict] = {}
        for jc in resource.get("job_cluster", []):
            key: str = jc.get("job_cluster_key", "")
            new_cluster_list: list = jc.get("new_cluster", [])
            if new_cluster_list:
                result[key] = new_cluster_list[0]
        return result

    before_clusters = get_clusters(before_resource)
    after_clusters = get_clusters(after_resource)
    all_keys = sorted(set(before_clusters) | set(after_clusters))

    changes: list[ClusterChange] = []
    for key in all_keys:
        before_raw = before_clusters.get(key)
        after_raw = after_clusters.get(key)

        cluster_action = action
        if before_raw is None:
            cluster_action = "create"
        elif after_raw is None:
            cluster_action = "delete"

        changes.append(ClusterChange(
            resource_type="databricks_job",
            resource_name=resource_name,
            cluster_key=key,
            action=cluster_action,
            before=cluster_config_from_tf_attrs(before_raw) if before_raw else None,
            after=cluster_config_from_tf_attrs(after_raw) if after_raw else None,
        ))

    return changes


def _extract_pipeline_cluster_changes(
    resource_name: str,
    action: str,
    before_resource: Optional[dict],
    after_resource: Optional[dict],
) -> list[ClusterChange]:
    """Build ClusterChange entries for a databricks_pipeline resource."""
    edition: Optional[str] = None
    if after_resource:
        edition = after_resource.get("edition")
    elif before_resource:
        edition = before_resource.get("edition")

    # photon is a pipeline-level attribute in the Databricks TF provider.
    # The cluster sub-dicts never carry enable_photon, so we propagate it here.
    photon_before = bool((before_resource or {}).get("photon", False))
    photon_after = bool((after_resource or {}).get("photon", False))

    def get_clusters(resource: Optional[dict]) -> list[dict]:
        if resource is None:
            return []
        return resource.get("cluster", []) or []

    before_clusters = get_clusters(before_resource)
    after_clusters = get_clusters(after_resource)

    if not before_clusters and not after_clusters:
        return []

    max_len = max(len(before_clusters), len(after_clusters))

    changes: list[ClusterChange] = []
    for i in range(max_len):
        before_raw = before_clusters[i] if i < len(before_clusters) else None
        after_raw = after_clusters[i] if i < len(after_clusters) else None

        # Merge pipeline-level photon into cluster attrs so detect_photon_job works.
        if before_raw and photon_before:
            before_raw = {**before_raw, "enable_photon": True}
        if after_raw and photon_after:
            after_raw = {**after_raw, "enable_photon": True}

        label: str = (after_raw or before_raw or {}).get("label", "pipeline_cluster")

        cluster_action = action
        if before_raw is None:
            cluster_action = "create"
        elif after_raw is None:
            cluster_action = "delete"

        changes.append(ClusterChange(
            resource_type="databricks_pipeline",
            resource_name=resource_name,
            cluster_key=label,
            action=cluster_action,
            before=cluster_config_from_tf_attrs(before_raw) if before_raw else None,
            after=cluster_config_from_tf_attrs(after_raw) if after_raw else None,
            pipeline_edition=edition,
        ))

    return changes


# ─── Resource-level extraction (scheduling metadata) ──────────────────────────

def extract_resource_changes(tf_plan: dict) -> list[ResourceChange]:
    """Extract resource-level changes with scheduling metadata from a TF plan.

    Separate from extract_cluster_changes() — operates at resource granularity
    (one entry per job/pipeline), not cluster granularity.

    Args:
        tf_plan: Parsed output of 'terraform show -json'.

    Returns:
        List of ResourceChange, one per changed databricks resource.
    """
    results: list[ResourceChange] = []

    for rc in tf_plan.get("resource_changes", []):
        resource_type: str = rc.get("type", "")
        resource_name: str = rc.get("name", "")
        change: dict = rc.get("change", {})
        actions: list[str] = change.get("actions", ["no-op"])

        if actions == ["no-op"]:
            continue
        if resource_type not in ("databricks_job", "databricks_pipeline"):
            continue

        action = _normalize_action(actions)
        active: Optional[dict] = change.get("after") or change.get("before")

        if resource_type == "databricks_job":
            results.append(_extract_job_resource_change(resource_name, action, active))
        else:
            results.append(_extract_pipeline_resource_change(resource_name, action, active))

    return results


def _extract_job_resource_change(
    resource_name: str,
    action: str,
    resource: Optional[dict],
) -> ResourceChange:
    """Extract scheduling metadata from a databricks_job TF resource block."""
    is_continuous = False
    cron_expression: Optional[str] = None
    periodic_interval: Optional[int] = None
    periodic_unit: Optional[str] = None
    task_keys: list[str] = []

    if resource:
        continuous_raw = resource.get("continuous") or []
        if continuous_raw:
            is_continuous = True

        if not is_continuous:
            schedule_raw = resource.get("schedule") or []
            if schedule_raw:
                sched = schedule_raw[0] if isinstance(schedule_raw, list) else schedule_raw
                cron_expression = sched.get("quartz_cron_expression")

            if cron_expression is None:
                trigger_raw = resource.get("trigger") or []
                if trigger_raw:
                    trigger = trigger_raw[0] if isinstance(trigger_raw, list) else trigger_raw
                    cron_raw = trigger.get("cron") or []
                    if cron_raw:
                        cron_block = cron_raw[0] if isinstance(cron_raw, list) else cron_raw
                        cron_expression = cron_block.get("quartz_cron_expression")
                    if cron_expression is None:
                        periodic_raw = trigger.get("periodic") or []
                        if periodic_raw:
                            p = periodic_raw[0] if isinstance(periodic_raw, list) else periodic_raw
                            periodic_interval = p.get("interval")
                            periodic_unit = p.get("unit")

        pipeline_task_keys: list[str] = []
        for task in resource.get("task", []) or []:
            key = task.get("task_key")
            if not key:
                continue
            if task.get("pipeline_task"):
                pipeline_task_keys.append(key)
            else:
                task_keys.append(key)

    return ResourceChange(
        resource_type="databricks_job",
        resource_name=resource_name,
        action=action,
        is_continuous=is_continuous,
        cron_expression=cron_expression,
        task_keys=task_keys,
        periodic_interval=periodic_interval,
        periodic_unit=periodic_unit,
        pipeline_task_keys=pipeline_task_keys,
    )


def _extract_pipeline_resource_change(
    resource_name: str,
    action: str,
    resource: Optional[dict],
) -> ResourceChange:
    """Extract scheduling metadata from a databricks_pipeline TF resource block."""
    is_continuous = False
    cron_expression: Optional[str] = None
    edition: Optional[str] = None

    if resource:
        is_continuous = bool(resource.get("continuous", False))

        if not is_continuous:
            trigger_raw = resource.get("trigger") or []
            if trigger_raw:
                trigger = trigger_raw[0] if isinstance(trigger_raw, list) else trigger_raw
                cron_raw = trigger.get("cron") or []
                if cron_raw:
                    cron = cron_raw[0] if isinstance(cron_raw, list) else cron_raw
                    cron_expression = cron.get("quartz_cron_expression")

        edition = resource.get("edition")

    return ResourceChange(
        resource_type="databricks_pipeline",
        resource_name=resource_name,
        action=action,
        is_continuous=is_continuous,
        cron_expression=cron_expression,
        task_keys=[],
        pipeline_edition=edition,
    )
