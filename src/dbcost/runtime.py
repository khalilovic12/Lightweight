"""Runtime duration estimation for Databricks workloads."""

from typing import Optional, Dict, Any
from enum import Enum
from pydantic import BaseModel, Field, field_validator

from dbcost.cron_parser import estimate_monthly_runs


class SchedulingMode(str, Enum):
    """Workload scheduling mode."""
    CONTINUOUS = "continuous"
    TRIGGERED = "triggered"


class RuntimeEstimation(BaseModel):
    """Runtime estimation for a workload."""
    mode: SchedulingMode
    monthly_hours: float
    runs_per_month: Optional[int] = None
    duration_per_run_minutes: Optional[float] = None
    safety_factor: float = 1.0

    def __str__(self) -> str:
        if self.mode == SchedulingMode.CONTINUOUS:
            return f"{self.monthly_hours}h/month (continuous)"
        else:
            return (
                f"{self.monthly_hours}h/month "
                f"({self.runs_per_month} runs × {self.duration_per_run_minutes}min)"
            )


class RuntimeCalculator:
    """Calculate monthly runtime hours based on scheduling mode."""

    CONTINUOUS_HOURS = 730  # 24h/day × ~30.4 days/month average
    DEFAULT_SAFETY_FACTOR = 1.2  # 20% buffer for overruns

    def __init__(self, safety_factor: float = DEFAULT_SAFETY_FACTOR):
        """Initialize runtime calculator.

        Args:
            safety_factor: Multiplier for triggered workloads to account for runtime variance
                          (default: 1.2 = 20% buffer)
        """
        self.safety_factor = safety_factor

    def calculate_continuous(self) -> RuntimeEstimation:
        """Calculate runtime for continuous workloads.

        Returns:
            RuntimeEstimation with fixed 730 hours/month
        """
        return RuntimeEstimation(
            mode=SchedulingMode.CONTINUOUS,
            monthly_hours=self.CONTINUOUS_HOURS,
            safety_factor=1.0  # No safety factor for continuous
        )

    def calculate_triggered(
        self,
        cron_expression: str,
        duration_per_run_minutes: float,
        custom_safety_factor: Optional[float] = None
    ) -> RuntimeEstimation:
        """Calculate runtime for triggered workloads.

        Args:
            cron_expression: Quartz cron expression from schedule
            duration_per_run_minutes: Average runtime per execution
            custom_safety_factor: Override default safety factor

        Returns:
            RuntimeEstimation with calculated monthly hours
        """
        runs_per_month = estimate_monthly_runs(cron_expression)
        safety = custom_safety_factor if custom_safety_factor is not None else self.safety_factor

        # Formula: monthly_hours = (duration_minutes / 60) × runs_per_month × safety_factor
        monthly_hours = (duration_per_run_minutes / 60) * runs_per_month * safety

        return RuntimeEstimation(
            mode=SchedulingMode.TRIGGERED,
            monthly_hours=round(monthly_hours, 2),
            runs_per_month=runs_per_month,
            duration_per_run_minutes=duration_per_run_minutes,
            safety_factor=safety
        )

    def calculate_from_config(
        self,
        config: Dict[str, Any],
        duration_per_run_minutes: Optional[float] = None
    ) -> RuntimeEstimation:
        """Calculate runtime from job/pipeline configuration.

        Args:
            config: Job or pipeline configuration dict
            duration_per_run_minutes: Required for triggered workloads

        Returns:
            RuntimeEstimation based on config

        Raises:
            ValueError: If triggered mode but no duration provided
        """
        # Check for continuous mode
        if self._is_continuous(config):
            return self.calculate_continuous()

        # Triggered mode
        cron_expr = self._extract_cron(config)
        if cron_expr is None:
            raise ValueError("No schedule found in config")

        if duration_per_run_minutes is None:
            raise ValueError(
                "duration_per_run_minutes required for triggered workloads. "
                "Provide estimate based on staging runs."
            )

        return self.calculate_triggered(cron_expr, duration_per_run_minutes)

    @staticmethod
    def _is_continuous(config: Dict[str, Any]) -> bool:
        """Detect if workload is continuous mode.

        Args:
            config: Job or pipeline configuration

        Returns:
            True if continuous mode detected
        """
        # DLT pipeline: continuous: true
        if config.get("continuous") is True:
            return True

        # Job: continuous field present (dict or bool)
        if "continuous" in config and config["continuous"]:
            return True

        return False

    @staticmethod
    def _extract_cron(config: Dict[str, Any]) -> Optional[str]:
        """Extract cron expression from config.

        Args:
            config: Job or pipeline configuration

        Returns:
            Cron expression string or None if not found
        """
        # Job schedule
        if "schedule" in config:
            schedule = config["schedule"]
            if isinstance(schedule, dict):
                return schedule.get("quartz_cron_expression")
            return None

        # Pipeline trigger
        if "trigger" in config:
            trigger = config["trigger"]
            if isinstance(trigger, dict) and "cron" in trigger:
                cron_config = trigger["cron"]
                if isinstance(cron_config, dict):
                    return cron_config.get("quartz_cron_expression")
            return None

        return None


class DurationEstimate(BaseModel):
    """User-provided duration estimate for a resource."""
    resource_name: str
    resource_type: str  # "job", "pipeline", "warehouse"
    duration_minutes: float = Field(gt=0, description="Average runtime in minutes")
    confidence: Optional[str] = None  # "low", "medium", "high"
    based_on: Optional[str] = None  # Description of how estimate was derived

    @field_validator("resource_type")
    @classmethod
    def validate_resource_type(cls, v: str) -> str:
        """Validate resource type."""
        valid_types = {"job", "pipeline", "warehouse"}
        if v.lower() not in valid_types:
            raise ValueError(f"resource_type must be one of {valid_types}")
        return v.lower()


class DurationEstimateStore:
    """Store and retrieve duration estimates for resources."""

    def __init__(self):
        """Initialize empty store."""
        self._estimates: Dict[str, DurationEstimate] = {}

    def add(self, estimate: DurationEstimate) -> None:
        """Add or update duration estimate.

        Args:
            estimate: Duration estimate to store
        """
        key = f"{estimate.resource_type}:{estimate.resource_name}"
        self._estimates[key] = estimate

    def get(self, resource_name: str, resource_type: str) -> Optional[DurationEstimate]:
        """Get duration estimate for resource.

        Args:
            resource_name: Name of resource
            resource_type: Type of resource

        Returns:
            DurationEstimate if found, None otherwise
        """
        key = f"{resource_type}:{resource_name}"
        return self._estimates.get(key)

    def load_from_dict(self, data: Dict[str, Any]) -> None:
        """Load estimates from dictionary (e.g., from estimation.yml).

        Expected format:
        {
            "jobs": {
                "daily_etl": {"duration_minutes": 45, "confidence": "high"}
            },
            "pipelines": {
                "streaming_pipeline": {"duration_minutes": 730}  # If triggered
            }
        }

        Args:
            data: Dictionary with resource estimates
        """
        for resource_type, resources in data.items():
            if not isinstance(resources, dict):
                continue

            resource_type_singular = resource_type.rstrip('s')  # jobs -> job

            for name, config in resources.items():
                if not isinstance(config, dict):
                    continue

                estimate = DurationEstimate(
                    resource_name=name,
                    resource_type=resource_type_singular,
                    duration_minutes=config.get("duration_minutes", 0),
                    confidence=config.get("confidence"),
                    based_on=config.get("based_on")
                )
                self.add(estimate)

    def to_dict(self) -> Dict[str, Dict[str, Any]]:
        """Export estimates to dictionary format.

        Returns:
            Dictionary grouped by resource type
        """
        result: Dict[str, Dict[str, Any]] = {}

        for estimate in self._estimates.values():
            resource_type_plural = f"{estimate.resource_type}s"

            if resource_type_plural not in result:
                result[resource_type_plural] = {}

            result[resource_type_plural][estimate.resource_name] = {
                "duration_minutes": estimate.duration_minutes,
                "confidence": estimate.confidence,
                "based_on": estimate.based_on
            }

        return result
