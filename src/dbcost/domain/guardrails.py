"""Pydantic models for the guardrails config file (.dbcost/guardrails.yml)."""

import re
from typing import Annotated, List, Literal, Optional, Union
from pydantic import BaseModel, Field, field_validator


class CostThreshold(BaseModel):
    name: str
    type: Literal["budget_ceiling", "percentage", "absolute"]
    value: float = Field(gt=0)
    action: Literal["block", "warn"]


class CostGuardrailsConfig(BaseModel):
    currency: str = "EUR"
    thresholds: List[CostThreshold] = Field(min_length=1)


# ─── Governance rule models ───────────────────────────────────────────────────

class RequiredTagRule(BaseModel):
    name: str
    type: Literal["required_tag"]
    action: Literal["block", "warn"]
    key: str
    allowed_values: Optional[List[str]] = None


class MaxWorkersRule(BaseModel):
    name: str
    type: Literal["max_workers"]
    action: Literal["block", "warn"]
    value: int = Field(gt=0)


class AllowedNodeTypesRule(BaseModel):
    name: str
    type: Literal["allowed_node_types"]
    action: Literal["block", "warn"]
    values: List[str] = Field(min_length=1)


class SpotPolicyRule(BaseModel):
    name: str
    type: Literal["spot_policy"]
    action: Literal["block", "warn"]
    allowed_types: List[str] = Field(min_length=1)


class NamingConventionRule(BaseModel):
    name: str
    type: Literal["naming_convention"]
    action: Literal["block", "warn"]
    pattern: str
    max_length: Optional[int] = Field(default=None, gt=0)

    @field_validator("pattern")
    @classmethod
    def validate_pattern(cls, v: str) -> str:
        try:
            re.compile(v)
        except re.error as e:
            raise ValueError(f"Invalid regex pattern '{v}': {e}") from e
        return v


GovernanceRule = Annotated[
    Union[
        RequiredTagRule,
        MaxWorkersRule,
        AllowedNodeTypesRule,
        SpotPolicyRule,
        NamingConventionRule,
    ],
    Field(discriminator="type"),
]


class GovernanceConfig(BaseModel):
    rules: List[GovernanceRule] = Field(default_factory=list)


class GuardrailsConfig(BaseModel):
    version: str
    cost: CostGuardrailsConfig
    governance: GovernanceConfig = Field(default_factory=GovernanceConfig)
