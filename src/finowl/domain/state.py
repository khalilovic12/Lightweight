"""Pydantic models for the cost state file (finowl_state.json)."""

from typing import Dict
from pydantic import BaseModel


class ResourceStateCost(BaseModel):
    monthly_cost: float


class ResourcesState(BaseModel):
    jobs: Dict[str, ResourceStateCost] = {}
    pipelines: Dict[str, ResourceStateCost] = {}
    warehouses: Dict[str, ResourceStateCost] = {}


class CostState(BaseModel):
    version: str
    last_updated: str  # ISO 8601
    target: str
    tier: str
    total_monthly_cost: float
    resources: ResourcesState
