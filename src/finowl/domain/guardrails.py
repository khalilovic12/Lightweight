"""Pydantic models for the guardrails config file (.finowl/guardrails.yml)."""

import re
from typing import Annotated, List, Literal, Optional, Union
from pydantic import BaseModel, Field, field_validator, model_validator


class CostThreshold(BaseModel):
    name: str
    type: Literal["percentage", "absolute"]
    value: float = Field(gt=0)
    action: Literal["block", "warn"]


class CostGuardrailsConfig(BaseModel):
    currency: str = "EUR"
    thresholds: List[CostThreshold] = Field(min_length=1)


# ─── Governance rule models ───────────────────────────────────────────────────

Surface = Literal["job", "job_compute", "pipeline", "pipeline_compute", "warehouse"]


class RequiredTagRule(BaseModel):
    name: str
    type: Literal["required_tag"]
    action: Literal["block", "warn"]
    key: str
    scope: List[Surface]
    enforcement: Literal["unlimited", "fixed", "allowlist", "blocklist", "regex"] = "unlimited"
    value: Optional[str] = None
    allowed_values: Optional[List[str]] = None
    blocked_values: Optional[List[str]] = None
    pattern: Optional[str] = None

    @model_validator(mode="after")
    def _validate_enforcement(self) -> "RequiredTagRule":
        mode = self.enforcement
        if mode == "fixed" and not self.value:
            raise ValueError("enforcement='fixed' requires 'value'")
        if mode == "allowlist" and not self.allowed_values:
            raise ValueError("enforcement='allowlist' requires 'allowed_values'")
        if mode == "blocklist" and not self.blocked_values:
            raise ValueError("enforcement='blocklist' requires 'blocked_values'")
        if mode == "regex":
            if not self.pattern:
                raise ValueError("enforcement='regex' requires 'pattern'")
            try:
                re.compile(self.pattern)
            except re.error as e:
                raise ValueError(f"Invalid regex pattern '{self.pattern}': {e}") from e
        if mode != "fixed" and self.value is not None:
            raise ValueError("'value' is only valid for enforcement='fixed'")
        if mode != "allowlist" and self.allowed_values is not None:
            raise ValueError("'allowed_values' is only valid for enforcement='allowlist'")
        if mode != "blocklist" and self.blocked_values is not None:
            raise ValueError("'blocked_values' is only valid for enforcement='blocklist'")
        if mode != "regex" and self.pattern is not None:
            raise ValueError("'pattern' is only valid for enforcement='regex'")
        return self


class RequiredComputePolicyRule(BaseModel):
    name: str
    type: Literal["required_compute_policy"]
    action: Literal["block", "warn"]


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
        NamingConventionRule,
        RequiredComputePolicyRule,
    ],
    Field(discriminator="type"),
]


class GovernanceConfig(BaseModel):
    rules: List[GovernanceRule] = Field(default_factory=list)


class GuardrailsConfig(BaseModel):
    version: str
    cost: CostGuardrailsConfig
    governance: GovernanceConfig = Field(default_factory=GovernanceConfig)
