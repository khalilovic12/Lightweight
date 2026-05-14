"""JSON serialization for --output json modes."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from finowl import __version__
from finowl.services.diff_engine import ClusterCostDiff
from finowl.services.guardrail_evaluator import GuardrailResult
from finowl.services.governance_evaluator import GovernanceResult


def build_envelope(
    command: str,
    bundle_path: Path,
    passed: bool,
    result: Optional[dict] = None,
    error: Optional[str] = None,
) -> dict:
    """Wrap a command result in the standard JSON envelope."""
    envelope: dict = {
        "command": command,
        "version": __version__,
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bundle_path": str(bundle_path),
        "passed": passed,
    }
    if error is not None:
        envelope["error"] = error
    else:
        envelope["result"] = result or {}
    return envelope


def serialize_guard_result(
    diffs: List[ClusterCostDiff],
    result: GuardrailResult,
    cost_before: float,
    cost_after: float,
    delta: float,
) -> dict:
    """Return a JSON-serializable dict summarising the guard evaluation (no envelope)."""
    return {
        "delta": round(delta, 2),
        "cost_before": round(cost_before, 2),
        "cost_after": round(cost_after, 2),
        "violations": [asdict(v) for v in result.violations],
        "warnings": [asdict(v) for v in result.warnings],
        "checked": [asdict(c) for c in result.checked],
        "skipped": result.skipped,
        "resources": [
            {
                "resource_type": d.resource_type,
                "resource_name": d.resource_name,
                "cost_before": d.cost_before["total_cost"] if d.cost_before else 0,
                "cost_after": d.cost_after["total_cost"] if d.cost_after else 0,
                "delta": d.delta,
            }
            for d in diffs
        ],
    }


def serialize_governance_result(result: GovernanceResult) -> dict:
    """Return a JSON-serializable dict summarising the governance evaluation (no envelope)."""
    return {
        "rules": [asdict(r) for r in result.rule_results],
    }


def serialize_breakdown_result(result) -> dict:
    """Return a JSON-serializable dict for finowl breakdown --output json.

    Includes both pre-VAT and VAT-inclusive totals (20% VAT applied).
    """
    VAT = 1.20

    def _cost_entry(rc) -> dict:
        return {
            "name": rc.name,
            "resource_type": rc.resource_type,
            "task_key": rc.task_key,
            "monthly_hours": round(rc.monthly_hours, 2),
            "vm_cost": round(rc.vm_cost, 2),
            "dbu_cost": round(rc.dbu_cost, 2),
            "total_cost": round(rc.total_cost, 2),
            "instance_name": rc.instance_name,
            "num_workers": rc.num_workers,
            "photon": rc.photon,
            "status": rc.status,
        }

    total_excl = round(result.total_cost, 2)
    return {
        "total_cost_excl_vat": total_excl,
        "total_cost_incl_vat": round(total_excl * VAT, 2),
        "jobs_total": round(result.jobs_total, 2),
        "pipelines_total": round(result.pipelines_total, 2),
        "warehouses_total": round(result.warehouses_total, 2),
        "resources": [_cost_entry(r) for r in result.jobs + result.pipelines + result.warehouses],
        "serverless_jobs": result.serverless_jobs,
        "serverless_pipelines": result.serverless_pipelines,
    }


def serialize_diff_result(diffs: List[ClusterCostDiff]) -> dict:
    """Return a JSON-serializable dict for finowl diff --output json.

    Top-level: cost_before, cost_after, delta (aggregated across all resources).
    resources[]: one entry per resource, with a nested clusters[] array.
    """
    groups: dict = defaultdict(list)
    for d in diffs:
        groups[(d.resource_type, d.resource_name)].append(d)

    resources = []
    total_before = 0.0
    total_after = 0.0

    for (resource_type, resource_name), cluster_diffs in groups.items():
        resource_before = sum(
            d.cost_before["total_cost"] if d.cost_before else 0.0
            for d in cluster_diffs
        )
        resource_after = sum(
            d.cost_after["total_cost"] if d.cost_after else 0.0
            for d in cluster_diffs
        )

        actions = {d.action for d in cluster_diffs}
        if "create" in actions:
            action = "create"
        elif "delete" in actions:
            action = "delete"
        else:
            action = "update"

        clusters = [
            {
                "cluster_key": d.cluster_key,
                "action": d.action,
                "instance_before": d.instance_before,
                "instance_after": d.instance_after,
                "workers_before": d.workers_before,
                "workers_after": d.workers_after,
                "autoscale_before": list(d.autoscale_before) if d.autoscale_before else None,
                "autoscale_after": list(d.autoscale_after) if d.autoscale_after else None,
                "photon_before": d.photon_before,
                "photon_after": d.photon_after,
                "pricing_model_before": d.pricing_model_before,
                "pricing_model_after": d.pricing_model_after,
                "monthly_hours": d.monthly_hours,
                "cost_before": round(d.cost_before["total_cost"], 2) if d.cost_before else None,
                "cost_after": round(d.cost_after["total_cost"], 2) if d.cost_after else None,
                "delta": round(d.delta, 2),
            }
            for d in cluster_diffs
        ]

        resources.append({
            "resource_type": resource_type,
            "resource_name": resource_name,
            "action": action,
            "cost_before": round(resource_before, 2),
            "cost_after": round(resource_after, 2),
            "delta": round(resource_after - resource_before, 2),
            "clusters": clusters,
        })

        total_before += resource_before
        total_after += resource_after

    return {
        "cost_before": round(total_before, 2),
        "cost_after": round(total_after, 2),
        "delta": round(total_after - total_before, 2),
        "resources": resources,
    }
