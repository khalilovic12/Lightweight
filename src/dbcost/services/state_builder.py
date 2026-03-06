"""Build a CostState snapshot from a BreakdownResult."""

from __future__ import annotations

from datetime import datetime, timezone
from itertools import groupby

from dbcost.domain.state import CostState, ResourcesState, ResourceStateCost
from dbcost.services.cost_engine import BreakdownResult


def build_state_from_breakdown(
    result: BreakdownResult,
    target: str,
    tier: str,
) -> CostState:
    """Map a BreakdownResult to a CostState snapshot.

    Args:
        result: Output of calculate_breakdown().
        target: Bundle target (e.g. "prod").
        tier: Pricing tier string (e.g. "premium").

    Returns:
        A CostState ready to be persisted via write_state().
    """
    jobs: dict[str, ResourceStateCost] = {}
    for job_name, task_group in groupby(result.jobs, key=lambda r: r.name):
        job_total = sum(r.total_cost for r in task_group)
        jobs[job_name] = ResourceStateCost(monthly_cost=round(job_total, 2))

    pipelines: dict[str, ResourceStateCost] = {
        r.name: ResourceStateCost(monthly_cost=round(r.total_cost, 2))
        for r in result.pipelines
    }

    warehouses: dict[str, ResourceStateCost] = {
        r.name: ResourceStateCost(monthly_cost=round(r.total_cost, 2))
        for r in result.warehouses
    }

    return CostState(
        version="1.0",
        last_updated=datetime.now(timezone.utc).isoformat(),
        target=target,
        tier=tier,
        total_monthly_cost=round(result.total_cost, 2),
        resources=ResourcesState(
            jobs=jobs,
            pipelines=pipelines,
            warehouses=warehouses,
        ),
    )
