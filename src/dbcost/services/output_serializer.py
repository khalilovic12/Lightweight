"""JSON serialization for --output json modes."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from typing import List

from dbcost.services.diff_engine import ClusterCostDiff
from dbcost.services.guardrail_evaluator import GuardrailResult


def serialize_guard_result(
    diffs: List[ClusterCostDiff],
    result: GuardrailResult,
    cost_before: float,
    cost_after: float,
    delta: float,
) -> dict:
    """Return a JSON-serializable dict summarising the guard evaluation."""
    return {
        "passed": result.passed,
        "delta": round(delta, 2),
        "cost_before": round(cost_before, 2),
        "cost_after": round(cost_after, 2),
        "violations": [asdict(v) for v in result.violations],
        "warnings": [asdict(v) for v in result.warnings],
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


def serialize_diff_result(diffs: List[ClusterCostDiff]) -> dict:
    """Return a JSON-serializable dict for dbcost diff --output json.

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
