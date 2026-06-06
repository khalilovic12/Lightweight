"""Evaluate governance rules against a parsed bundle.

Pure business logic — no CLI code, no Rich output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from finowl.domain.guardrails import (
    NamingConventionRule,
    RequiredComputePolicyRule,
    RequiredTagRule,
)
from finowl.domain.models import BundleResources, ClusterConfig


@dataclass
class RuleResult:
    rule_name: str
    rule_type: str
    action: str        # "block" | "warn"
    status: str        # "PASS" | "WARN" | "FAIL"
    violated_resources: List[str]
    detail: str
    scope: Optional[str] = None
    info_resources: List[str] = field(default_factory=list)


@dataclass
class GovernanceResult:
    rule_results: List[RuleResult]
    passed: bool       # False if any block-action rule has violations


class GovernanceEvaluator:
    """Evaluate a list of governance rules against parsed bundle resources."""

    def evaluate(
        self,
        rules: List[GovernanceRule],
        resources: BundleResources,
    ) -> GovernanceResult:
        rule_results: List[RuleResult] = []

        for rule in rules:
            if isinstance(rule, RequiredTagRule):
                for surface in rule.scope:
                    violated = self._check_surface(rule, surface, resources)
                    status = "PASS" if not violated else ("FAIL" if rule.action == "block" else "WARN")
                    rule_results.append(RuleResult(
                        rule_name=rule.name,
                        rule_type=rule.type,
                        action=rule.action,
                        status=status,
                        violated_resources=violated,
                        detail=self._detail(rule, violated),
                        scope=surface,
                    ))
            elif isinstance(rule, RequiredComputePolicyRule):
                violated, info = self._check_compute_policy(rule, resources)
                status = "PASS" if not violated else ("FAIL" if rule.action == "block" else "WARN")
                rule_results.append(RuleResult(
                    rule_name=rule.name,
                    rule_type=rule.type,
                    action=rule.action,
                    status=status,
                    violated_resources=violated,
                    detail="compute clusters must have a policy attached",
                    info_resources=info,
                ))
            elif isinstance(rule, NamingConventionRule):
                for surface in rule.scope:
                    violated = self._check_naming_surface(rule, surface, resources)
                    status = "PASS" if not violated else ("FAIL" if rule.action == "block" else "WARN")
                    rule_results.append(RuleResult(
                        rule_name=rule.name,
                        rule_type=rule.type,
                        action=rule.action,
                        status=status,
                        violated_resources=violated,
                        detail=self._detail(rule, violated),
                        scope=surface,
                    ))

        passed = not any(r.status == "FAIL" for r in rule_results)
        return GovernanceResult(rule_results=rule_results, passed=passed)

    # ── Required tag — per surface ────────────────────────────────────────────

    def _check_surface(
        self, rule: RequiredTagRule, surface: str, resources: BundleResources
    ) -> List[str]:
        if surface == "job":
            return [
                f"job:{j.name}"
                for j in resources.jobs.values()
                if not _tag_passes(rule, j.tags)
            ]
        if surface == "pipeline":
            return [
                f"pipeline:{p.name}"
                for p in resources.pipelines.values()
                if not _tag_passes(rule, p.tags)
            ]
        if surface == "warehouse":
            return [
                f"warehouse:{w.name}"
                for w in resources.warehouses.values()
                if not _tag_passes(rule, w.tags)
            ]
        return []

    # ── Naming convention — per surface ──────────────────────────────────────

    def _check_naming_surface(
        self, rule: NamingConventionRule, surface: str, resources: BundleResources
    ) -> List[str]:
        compiled = re.compile(rule.pattern)
        if surface == "job":
            return [
                f"job:{j.name} ({'; '.join(r)})"
                for j in resources.jobs.values()
                if (r := _naming_violations(j.name, compiled, rule.max_length))
            ]
        if surface == "pipeline":
            return [
                f"pipeline:{p.name} ({'; '.join(r)})"
                for p in resources.pipelines.values()
                if (r := _naming_violations(p.name, compiled, rule.max_length))
            ]
        if surface == "warehouse":
            return [
                f"warehouse:{w.name} ({'; '.join(r)})"
                for w in resources.warehouses.values()
                if (r := _naming_violations(w.name, compiled, rule.max_length))
            ]
        return []

    # ── Compute policy ───────────────────────────────────────────────────────

    def _check_compute_policy(
        self, rule: RequiredComputePolicyRule, resources: BundleResources
    ) -> Tuple[List[str], List[str]]:
        violated: List[str] = []
        info: List[str] = []

        for job in resources.jobs.values():
            for cluster in _job_clusters(job):
                if cluster.policy_id:
                    info.append(f"job:{job.name} (cluster) → policy: {cluster.policy_id}")
                else:
                    violated.append(f"job:{job.name} (cluster) → no policy")

        for pipeline in resources.pipelines.values():
            for cluster in pipeline.clusters:
                if cluster.policy_id:
                    info.append(f"pipeline:{pipeline.name} (cluster) → policy: {cluster.policy_id}")
                else:
                    violated.append(f"pipeline:{pipeline.name} (cluster) → no policy")

        return violated, info

    # ── Detail messages ───────────────────────────────────────────────────────

    def _detail(self, rule: GovernanceRule, violated: List[str]) -> str:
        if not violated:
            return ""
        if isinstance(rule, RequiredTagRule):
            if rule.enforcement == "unlimited":
                return f"required tag '{rule.key}' missing"
            if rule.enforcement == "fixed":
                return f"required tag '{rule.key}' (fixed: '{rule.value}')"
            if rule.enforcement == "allowlist":
                return f"required tag '{rule.key}' (allowlist: {rule.allowed_values})"
            if rule.enforcement == "blocklist":
                return f"required tag '{rule.key}' (blocklist: {rule.blocked_values})"
            if rule.enforcement == "regex":
                return f"required tag '{rule.key}' (regex: '{rule.pattern}')"
        if isinstance(rule, NamingConventionRule):
            msg = f"name must match pattern '{rule.pattern}'"
            if rule.max_length:
                msg += f" and be ≤{rule.max_length} chars"
            return msg
        return ""


# ── Helpers ───────────────────────────────────────────────────────────────────

def _job_clusters(job) -> List[ClusterConfig]:
    clusters: List[ClusterConfig] = []
    for jc in job.job_clusters:
        clusters.append(jc.new_cluster)
    for task in job.tasks:
        if task.new_cluster is not None:
            clusters.append(task.new_cluster)
    return clusters


def _tag_passes(rule: RequiredTagRule, tags: dict) -> bool:
    if rule.key not in tags:
        return False
    val = tags[rule.key]
    if rule.enforcement == "unlimited":
        return True
    if rule.enforcement == "fixed":
        return val == rule.value
    if rule.enforcement == "allowlist":
        return val in rule.allowed_values
    if rule.enforcement == "blocklist":
        return val not in rule.blocked_values
    if rule.enforcement == "regex":
        return bool(re.fullmatch(rule.pattern, val))
    return True


def _naming_violations(name: str, pattern: re.Pattern, max_length: int | None) -> List[str]:
    reasons = []
    if not pattern.fullmatch(name):
        reasons.append("does not match pattern")
    if max_length is not None and len(name) > max_length:
        reasons.append(f"length {len(name)} > {max_length}")
    return reasons
