"""Runtime duration calculation for Databricks workloads."""

from typing import Optional, Dict, Any
from pydantic import BaseModel

from finowl.domain.enums import SchedulingMode
from finowl.ingestion.schedule_parser import (
    estimate_monthly_runs_cron,
    estimate_monthly_runs_from_trigger_type,
    PeriodicParser,
)


def estimate_monthly_runs_periodic(interval: int, unit: str) -> int:
    """Estimate monthly runs from a Databricks periodic trigger."""
    return PeriodicParser(interval, unit).calculate_monthly_executions()


class RuntimeEstimation(BaseModel):
    """Runtime estimation result for a workload."""
    mode: SchedulingMode
    monthly_hours: float
    runs_per_month: Optional[int] = None
    duration_per_run_minutes: Optional[float] = None
    safety_factor: float = 1.0

    def __str__(self) -> str:
        if self.mode == SchedulingMode.CONTINUOUS:
            return f"{self.monthly_hours}h/month (continuous)"
        return (
            f"{self.monthly_hours}h/month "
            f"({self.runs_per_month} runs × {self.duration_per_run_minutes}min)"
        )


class RuntimeCalculator:
    """Calculate monthly runtime hours based on scheduling mode."""

    CONTINUOUS_HOURS = 730  # 24h/day × ~30.4 days/month average
    DEFAULT_SAFETY_FACTOR = 1.2  # 20% buffer for overruns

    def __init__(self, safety_factor: float = DEFAULT_SAFETY_FACTOR):
        self.safety_factor = safety_factor

    def calculate_continuous(self) -> RuntimeEstimation:
        """Calculate runtime for continuous workloads (730 hours/month)."""
        return RuntimeEstimation(
            mode=SchedulingMode.CONTINUOUS,
            monthly_hours=self.CONTINUOUS_HOURS,
            safety_factor=1.0,
        )

    def calculate_triggered(
        self,
        cron_expression: str,
        duration_per_run_minutes: float,
        custom_safety_factor: Optional[float] = None
    ) -> RuntimeEstimation:
        """Calculate runtime for triggered workloads using a cron expression."""
        runs_per_month = estimate_monthly_runs_cron(cron_expression)
        return self.calculate_triggered_with_runs(runs_per_month, duration_per_run_minutes, custom_safety_factor)

    def calculate_triggered_with_runs(
        self,
        runs_per_month: int,
        duration_per_run_minutes: float,
        custom_safety_factor: Optional[float] = None
    ) -> RuntimeEstimation:
        """Calculate runtime for triggered workloads using a pre-computed run count."""
        safety = custom_safety_factor if custom_safety_factor is not None else self.safety_factor
        monthly_hours = (duration_per_run_minutes / 60) * runs_per_month * safety

        return RuntimeEstimation(
            mode=SchedulingMode.TRIGGERED,
            monthly_hours=round(monthly_hours, 2),
            runs_per_month=runs_per_month,
            duration_per_run_minutes=duration_per_run_minutes,
            safety_factor=safety,
        )

    def calculate_from_config(
        self,
        config: Dict[str, Any],
        duration_per_run_minutes: Optional[float] = None
    ) -> RuntimeEstimation:
        """Calculate runtime from a job or pipeline configuration dict."""
        if self.is_continuous(config):
            return self.calculate_continuous()

        runs_per_month = self.extract_runs_per_month(config)
        if runs_per_month is None:
            raise ValueError("No schedule found in config")

        if duration_per_run_minutes is None:
            raise ValueError(
                "duration_per_run_minutes required for triggered workloads."
            )

        return self.calculate_triggered_with_runs(runs_per_month, duration_per_run_minutes)

    @staticmethod
    def is_continuous(config: Dict[str, Any]) -> bool:
        """Detect if workload is continuous mode."""
        if config.get("continuous") is True:
            return True
        if "continuous" in config and config["continuous"]:
            return True
        return False

    @staticmethod
    def extract_cron(config: Dict[str, Any]) -> Optional[str]:
        """Extract cron expression from config dict."""
        if "schedule" in config:
            schedule = config["schedule"]
            if isinstance(schedule, dict):
                return schedule.get("quartz_cron_expression")
            return None

        if "trigger" in config:
            trigger = config["trigger"]
            if isinstance(trigger, dict) and "cron" in trigger:
                cron_config = trigger["cron"]
                if isinstance(cron_config, dict):
                    return cron_config.get("quartz_cron_expression")
            return None

        return None

    @staticmethod
    def extract_runs_per_month(config: Dict[str, Any]) -> Optional[int]:
        """Extract monthly run count from any trigger type (cron or periodic)."""
        if "schedule" in config and config["schedule"]:
            schedule = config["schedule"]
            if isinstance(schedule, dict):
                cron_expr = schedule.get("quartz_cron_expression")
                if cron_expr:
                    return estimate_monthly_runs_cron(cron_expr)

        if "trigger" in config and config["trigger"]:
            trigger = config["trigger"]
            if isinstance(trigger, dict):
                try:
                    return estimate_monthly_runs_from_trigger_type(trigger)
                except (ValueError, KeyError, AttributeError):
                    return None

        return None
