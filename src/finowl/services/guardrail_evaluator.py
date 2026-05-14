"""Evaluate cost thresholds against a computed diff delta.

Pure business logic — no CLI code, no Rich output.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from finowl.domain.guardrails import CostThreshold


@dataclass
class ThresholdViolation:
    name: str
    type: str
    limit: float
    actual: float
    action: str  # "block" | "warn"


@dataclass
class GuardrailResult:
    violations: List[ThresholdViolation]
    warnings: List[ThresholdViolation]
    skipped: List[str]
    passed: bool
    checked: List[ThresholdViolation]  # evaluated and not triggered


class GuardrailEvaluator:
    """Evaluate a list of cost thresholds against computed cost metrics."""

    def evaluate(
        self,
        thresholds: List[CostThreshold],
        delta: float,
        cost_before_total: float,
        cost_after_total: float,
        state_total: Optional[float],
    ) -> GuardrailResult:
        """Evaluate each threshold and return a GuardrailResult.

        Evaluation rules:
        - budget_ceiling: skip if state_total is None;
                          trigger if state_total + delta > value
        - percentage:     skip if cost_before_total == 0;
                          trigger if (delta / cost_before_total) * 100 > value
        - absolute:       always evaluate; trigger if delta > value
        """
        violations: List[ThresholdViolation] = []
        warnings: List[ThresholdViolation] = []
        skipped: List[str] = []
        checked: List[ThresholdViolation] = []

        for t in thresholds:
            if t.type == "budget_ceiling":
                if state_total is None:
                    skipped.append(
                        f"{t.name} (budget_ceiling skipped: no baseline state)"
                    )
                    continue
                actual = state_total + delta
                triggered = actual > t.value

            elif t.type == "percentage":
                if cost_before_total == 0:
                    skipped.append(
                        f"{t.name} (percentage skipped: cost_before is 0)"
                    )
                    continue
                actual = (delta / cost_before_total) * 100
                triggered = actual > t.value

            elif t.type == "absolute":
                actual = delta
                triggered = actual > t.value

            else:
                skipped.append(f"{t.name} (unknown type: {t.type})")
                continue

            entry = ThresholdViolation(
                name=t.name,
                type=t.type,
                limit=t.value,
                actual=round(actual, 2),
                action=t.action,
            )
            if triggered:
                if t.action == "block":
                    violations.append(entry)
                else:
                    warnings.append(entry)
            else:
                checked.append(entry)

        passed = not any(v.action == "block" for v in violations)
        return GuardrailResult(
            violations=violations,
            warnings=warnings,
            skipped=skipped,
            passed=passed,
            checked=checked,
        )
