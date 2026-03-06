"""Pydantic models for the guardrails config file (.dbcost/guardrails.yml)."""

from typing import List, Literal
from pydantic import BaseModel, Field


class CostThreshold(BaseModel):
    name: str
    type: Literal["budget_ceiling", "percentage", "absolute"]
    value: float = Field(gt=0)
    action: Literal["block", "warn"]


class CostGuardrailsConfig(BaseModel):
    currency: str = "EUR"
    thresholds: List[CostThreshold] = Field(min_length=1)


class GuardrailsConfig(BaseModel):
    version: str
    cost: CostGuardrailsConfig
    governance: dict = Field(default_factory=dict)  # reserved, ignored in v1
