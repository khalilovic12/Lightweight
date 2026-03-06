"""Domain enums shared across the entire application."""

from enum import Enum


class Tier(str, Enum):
    """Databricks pricing tier."""
    STANDARD = "standard"
    PREMIUM = "premium"


class DLTEdition(str, Enum):
    """Delta Live Tables edition."""
    CORE = "core"
    PRO = "pro"
    ADVANCED = "advanced"


class SchedulingMode(str, Enum):
    """Workload scheduling mode."""
    CONTINUOUS = "continuous"
    TRIGGERED = "triggered"
