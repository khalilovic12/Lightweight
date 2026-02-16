"""Terraform plan JSON parser for dbcost diff.

Runs 'terraform plan -out=tfplan && terraform show -json tfplan' inside
the bundle's embedded terraform directory, then extracts cluster-level
before/after changes for cost comparison.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from dbcost.exceptions import DbcostError


class TerraformNotFoundError(DbcostError):
    """Raised when the terraform binary or bundle terraform directory is missing."""


class TerraformError(DbcostError):
    """Raised when a terraform command exits with a non-zero status."""


class BundleCliNotFoundError(DbcostError):
    """Raised when the databricks CLI binary is not found on PATH."""


class BundleRefreshError(DbcostError):
    """Raised when 'databricks bundle plan' exits with a non-zero status."""


@dataclass
class ClusterChange:
    """Cluster-level diff extracted from a terraform plan resource_change."""

    resource_type: str         # "databricks_job" | "databricks_pipeline"
    resource_name: str         # e.g. "test_bundle_plan_job"
    cluster_key: str           # job_cluster_key or pipeline cluster label
    action: str                # "create" | "update" | "delete"
    before: Optional[dict]     # new_cluster attributes before (None if create)
    after: Optional[dict]      # new_cluster attributes after (None if delete)
    pipeline_edition: Optional[str] = field(default=None)  # pipeline-level edition


@dataclass
class ResourceChange:
    """Resource-level change with scheduling metadata, extracted from a TF plan.

    One ResourceChange per databricks_job or databricks_pipeline resource_change.
    Provides the scheduling context (continuous vs triggered, cron expression,
    task keys) needed by the diff command to compute per-resource monthly_hours
    from cached duration estimates.
    """

    resource_type: str                    # "databricks_job" | "databricks_pipeline"
    resource_name: str
    action: str                           # "create" | "update" | "delete"
    is_continuous: bool
    cron_expression: Optional[str]        # Quartz cron; None if continuous or periodic
    task_keys: list                       # compute task keys only (job_cluster_key or new_cluster)
    pipeline_edition: Optional[str] = field(default=None)
    periodic_interval: Optional[int] = field(default=None)   # periodic trigger interval
    periodic_unit: Optional[str] = field(default=None)       # periodic trigger unit (HOURS|DAYS|WEEKS)
    pipeline_task_keys: list = field(default_factory=list)   # tasks that trigger DLT pipelines (no cluster cost)


def refresh_bundle_plan(target: str = "dev", bundle_root: Optional[Path] = None) -> None:
    """Run 'databricks bundle plan' to regenerate bundle.tf.json from databricks.yml.

    Must be called before load_tf_plan_json() so the TF configuration reflects
    the current databricks.yml state.

    Args:
        target: Bundle target name (dev, prod, ...).
        bundle_root: Bundle root directory (parent of databricks.yml).
                     Defaults to the current working directory.

    Raises:
        BundleCliNotFoundError: If the databricks CLI is not found on PATH.
        BundleRefreshError: If databricks bundle plan exits with a non-zero status.
    """
    if bundle_root is None:
        bundle_root = Path.cwd()

    if not shutil.which("databricks"):
        raise BundleCliNotFoundError(
            "Databricks CLI not found on PATH.\n"
            "Install it from https://docs.databricks.com/dev-tools/cli/install.html"
        )

    result = subprocess.run(
        ["databricks", "bundle", "plan", "--target", target],
        capture_output=True,
        text=True,
        cwd=str(bundle_root),
    )
    if result.returncode != 0:
        raise BundleRefreshError(
            f"databricks bundle plan failed (exit {result.returncode}):\n{result.stderr}"
        )


def load_tf_plan_json(target: str = "dev", bundle_root: Optional[Path] = None) -> dict:
    """Run terraform plan and return the parsed plan JSON.

    Locates the embedded terraform binary at:
        .databricks/bundle/<target>/bin/terraform

    Runs plan inside:
        .databricks/bundle/<target>/terraform/

    Args:
        target: Bundle target name (dev, prod, ...).
        bundle_root: Bundle root directory (parent of databricks.yml).
                     Defaults to the current working directory.

    Returns:
        Parsed terraform plan JSON as a dict.

    Raises:
        TerraformNotFoundError: If the terraform directory or binary is absent.
        TerraformError: If terraform plan or show exits non-zero.
    """
    if bundle_root is None:
        bundle_root = Path.cwd()

    tf_dir = bundle_root / ".databricks" / "bundle" / target / "terraform"
    tf_bin = bundle_root / ".databricks" / "bundle" / target / "bin" / "terraform"

    if not tf_dir.exists():
        raise TerraformNotFoundError(
            f"Terraform directory not found: {tf_dir}\n"
            f"Run 'databricks bundle deploy --target {target}' first to initialise the bundle."
        )

    if not tf_bin.exists():
        raise TerraformNotFoundError(
            f"Terraform binary not found: {tf_bin}\n"
            f"Run 'databricks bundle deploy --target {target}' to install it."
        )

    plan_result = subprocess.run(
        [str(tf_bin), f"-chdir={tf_dir}", "plan", "-out=tfplan"],
        capture_output=True,
        text=True,
    )
    if plan_result.returncode != 0:
        raise TerraformError(
            f"terraform plan failed (exit {plan_result.returncode}):\n{plan_result.stderr}"
        )

    show_result = subprocess.run(
        [str(tf_bin), f"-chdir={tf_dir}", "show", "-json", "tfplan"],
        capture_output=True,
        text=True,
    )
    if show_result.returncode != 0:
        raise TerraformError(
            f"terraform show -json failed (exit {show_result.returncode}):\n{show_result.stderr}"
        )

    return json.loads(show_result.stdout)


# ─── Internal helpers ─────────────────────────────────────────────────────────

def _normalize_action(actions: list[str]) -> str:
    """Collapse terraform actions list into a single action string.

    TF uses ["delete", "create"] for in-place replacement; treat as "update".
    """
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

    Skips no-op resources and non-Databricks resource types. Handles
    databricks_job (job_cluster[].new_cluster) and databricks_pipeline
    (cluster[]) resources.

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
    """Build ClusterChange entries for a databricks_job resource.

    Matches job_clusters by job_cluster_key between before and after.
    TF represents new_cluster as a list with one element (block syntax).
    """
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
        before = before_clusters.get(key)
        after = after_clusters.get(key)

        cluster_action = action
        if before is None:
            cluster_action = "create"
        elif after is None:
            cluster_action = "delete"

        changes.append(ClusterChange(
            resource_type="databricks_job",
            resource_name=resource_name,
            cluster_key=key,
            action=cluster_action,
            before=before,
            after=after,
        ))

    return changes


def _extract_pipeline_cluster_changes(
    resource_name: str,
    action: str,
    before_resource: Optional[dict],
    after_resource: Optional[dict],
) -> list[ClusterChange]:
    """Build ClusterChange entries for a databricks_pipeline resource.

    Pipeline edition lives at the resource level (not inside the cluster block).
    Clusters are matched positionally (TF preserves list order).
    """
    edition: Optional[str] = None
    if after_resource:
        edition = after_resource.get("edition")
    elif before_resource:
        edition = before_resource.get("edition")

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
        before = before_clusters[i] if i < len(before_clusters) else None
        after = after_clusters[i] if i < len(after_clusters) else None

        label: str = (after or before or {}).get("label", "pipeline_cluster")

        cluster_action = action
        if before is None:
            cluster_action = "create"
        elif after is None:
            cluster_action = "delete"

        changes.append(ClusterChange(
            resource_type="databricks_pipeline",
            resource_name=resource_name,
            cluster_key=label,
            action=cluster_action,
            before=before,
            after=after,
            pipeline_edition=edition,
        ))

    return changes


# ─── Resource-level extraction (scheduling metadata) ──────────────────────────

def extract_resource_changes(tf_plan: dict) -> list[ResourceChange]:
    """Extract resource-level changes with scheduling metadata from a TF plan.

    Separate from extract_cluster_changes() — operates at resource granularity
    (one entry per job/pipeline), not cluster granularity.  Used by the diff
    command to determine per-resource monthly_hours from cached duration estimates.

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
        # Prefer "after" state for scheduling info (what will be deployed).
        # Fall back to "before" for deletes — the schedule that was running.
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
    """Extract scheduling metadata from a databricks_job TF resource block.

    TF plan JSON represents HCL block attributes (schedule, continuous, task)
    as lists — empty list means absent, one-element list means present.
    Scalar attributes remain scalar.
    """
    is_continuous = False
    cron_expression: Optional[str] = None
    periodic_interval: Optional[int] = None
    periodic_unit: Optional[str] = None
    task_keys: list[str] = []

    if resource:
        # Continuous job: TF block → list representation
        continuous_raw = resource.get("continuous") or []
        if continuous_raw:
            is_continuous = True

        if not is_continuous:
            # Schedule: list block with quartz_cron_expression
            schedule_raw = resource.get("schedule") or []
            if schedule_raw:
                sched = schedule_raw[0] if isinstance(schedule_raw, list) else schedule_raw
                cron_expression = sched.get("quartz_cron_expression")

            # Trigger block: may contain cron or periodic sub-block
            if cron_expression is None:
                trigger_raw = resource.get("trigger") or []
                if trigger_raw:
                    trigger = trigger_raw[0] if isinstance(trigger_raw, list) else trigger_raw
                    # trigger.cron sub-block
                    cron_raw = trigger.get("cron") or []
                    if cron_raw:
                        cron_block = cron_raw[0] if isinstance(cron_raw, list) else cron_raw
                        cron_expression = cron_block.get("quartz_cron_expression")
                    # trigger.periodic sub-block
                    if cron_expression is None:
                        periodic_raw = trigger.get("periodic") or []
                        if periodic_raw:
                            p = periodic_raw[0] if isinstance(periodic_raw, list) else periodic_raw
                            periodic_interval = p.get("interval")
                            periodic_unit = p.get("unit")

        # Task keys: separate compute tasks (have a cluster) from pipeline tasks (trigger DLT)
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
        # Pipeline continuous: scalar boolean (not a block) in TF plan JSON
        is_continuous = bool(resource.get("continuous", False))

        # Trigger: list block → nested cron list block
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
