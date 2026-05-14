"""Evaluate governance rules against a parsed bundle.

Pure business logic — no CLI code, no Rich output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List

from finowl.domain.guardrails import (
    AllowedNodeTypesRule,
    GovernanceRule,
    MaxWorkersRule,
    NamingConventionRule,
    RequiredTagRule,
    SpotPolicyRule,
)
from finowl.domain.models import BundleResources, ClusterConfig, PipelineClusterConfig


@dataclass
class RuleResult:
    rule_name: str
    rule_type: str
    action: str        # "block" | "warn"
    status: str        # "PASS" | "WARN" | "FAIL"
    violated_resources: List[str]
    detail: str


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
        """Evaluate each rule and return a GovernanceResult.

        Each rule produces exactly one RuleResult with the full list of
        violated resource identifiers (format: "job:<name>", "pipeline:<name>",
        "warehouse:<name>").
        """
        rule_results: List[RuleResult] = []

        for rule in rules:
            violated = self._dispatch(rule, resources)
            if not violated:
                status = "PASS"
            elif rule.action == "block":
                status = "FAIL"
            else:
                status = "WARN"

            rule_results.append(RuleResult(
                rule_name=rule.name,
                rule_type=rule.type,
                action=rule.action,
                status=status,
                violated_resources=violated,
                detail=self._detail(rule, violated),
            ))

        passed = not any(
            r.status == "FAIL" for r in rule_results
        )
        return GovernanceResult(rule_results=rule_results, passed=passed)

    # ── Dispatch ──────────────────────────────────────────────────────────────

    def _dispatch(self, rule: GovernanceRule, resources: BundleResources) -> List[str]:
        if isinstance(rule, RequiredTagRule):
            return self._check_required_tag(rule, resources)
        if isinstance(rule, MaxWorkersRule):
            return self._check_max_workers(rule, resources)
        if isinstance(rule, AllowedNodeTypesRule):
            return self._check_allowed_node_types(rule, resources)
        if isinstance(rule, SpotPolicyRule):
            return self._check_spot_policy(rule, resources)
        if isinstance(rule, NamingConventionRule):
            return self._check_naming_convention(rule, resources)
        return []

    # ── Rule implementations ──────────────────────────────────────────────────

    def _check_required_tag(
        self, rule: RequiredTagRule, resources: BundleResources
    ) -> List[str]:
        """Fail any resource or cluster missing the required tag key,
        or whose value is not in allowed_values (when specified)."""
        violated: List[str] = []

        # Jobs: check job-level tags and cluster custom_tags independently
        for job_key, job in resources.jobs.items():
            if not _tag_passes(rule, job.tags):
                violated.append(f"job:{job.name}")
            for cluster in _job_clusters(job):
                if not _tag_passes(rule, cluster.custom_tags):
                    violated.append(f"job:{job.name} (cluster custom_tags)")
                    break

        # Pipelines: check cluster custom_tags (no job-level tags on pipelines)
        for pl_key, pipeline in resources.pipelines.items():
            for cluster in pipeline.clusters:
                if not _tag_passes(rule, cluster.custom_tags):
                    violated.append(f"pipeline:{pipeline.name}")
                    break

        # Warehouses: check warehouse-level tags
        for wh_key, warehouse in resources.warehouses.items():
            if not _tag_passes(rule, warehouse.tags):
                violated.append(f"warehouse:{warehouse.name}")

        return violated

    def _check_max_workers(
        self, rule: MaxWorkersRule, resources: BundleResources
    ) -> List[str]:
        """Fail any cluster whose effective max workers exceeds rule.value.

        Effective max workers:
        - autoscale.max_workers if autoscale is set
        - num_workers if set
        - 0 (single-driver) if neither is set — treated as compliant
        """
        violated: List[str] = []

        for job_key, job in resources.jobs.items():
            for cluster in _job_clusters(job):
                effective = _effective_max_workers(cluster)
                if effective is not None and effective > rule.value:
                    violated.append(f"job:{job.name} ({effective} workers > {rule.value})")

        for pl_key, pipeline in resources.pipelines.items():
            for cluster in pipeline.clusters:
                effective = _effective_max_workers(cluster)
                if effective is not None and effective > rule.value:
                    violated.append(
                        f"pipeline:{pipeline.name} ({effective} workers > {rule.value})"
                    )

        return violated

    def _check_allowed_node_types(
        self, rule: AllowedNodeTypesRule, resources: BundleResources
    ) -> List[str]:
        """Fail any cluster whose node_type_id is not in rule.values."""
        violated: List[str] = []
        allowed = set(rule.values)

        for job_key, job in resources.jobs.items():
            for cluster in _job_clusters(job):
                if cluster.node_type_id not in allowed:
                    violated.append(
                        f"job:{job.name} (node_type_id={cluster.node_type_id})"
                    )

        for pl_key, pipeline in resources.pipelines.items():
            for cluster in pipeline.clusters:
                if cluster.node_type_id not in allowed:
                    violated.append(
                        f"pipeline:{pipeline.name} (node_type_id={cluster.node_type_id})"
                    )

        return violated

    def _check_spot_policy(
        self, rule: SpotPolicyRule, resources: BundleResources
    ) -> List[str]:
        """Fail any cluster whose azure_attributes.availability is not in
        rule.allowed_types. Clusters with no azure_attributes default to
        ON_DEMAND_AZURE and are evaluated against the rule accordingly.
        """
        violated: List[str] = []
        allowed = set(rule.allowed_types)

        for job_key, job in resources.jobs.items():
            for cluster in _job_clusters(job):
                availability = _availability(cluster) or "ON_DEMAND_AZURE"
                if availability not in allowed:
                    violated.append(
                        f"job:{job.name} (availability={availability})"
                    )

        for pl_key, pipeline in resources.pipelines.items():
            for cluster in pipeline.clusters:
                availability = _availability(cluster) or "ON_DEMAND_AZURE"
                if availability not in allowed:
                    violated.append(
                        f"pipeline:{pipeline.name} (availability={availability})"
                    )

        return violated

    def _check_naming_convention(
        self, rule: NamingConventionRule, resources: BundleResources
    ) -> List[str]:
        """Fail any resource whose name does not match rule.pattern,
        or whose name exceeds rule.max_length (if set)."""
        violated: List[str] = []
        compiled = re.compile(rule.pattern)

        for job_key, job in resources.jobs.items():
            reasons = _naming_violations(job.name, compiled, rule.max_length)
            if reasons:
                violated.append(f"job:{job.name} ({'; '.join(reasons)})")

        for pl_key, pipeline in resources.pipelines.items():
            reasons = _naming_violations(pipeline.name, compiled, rule.max_length)
            if reasons:
                violated.append(f"pipeline:{pipeline.name} ({'; '.join(reasons)})")

        for wh_key, warehouse in resources.warehouses.items():
            reasons = _naming_violations(warehouse.name, compiled, rule.max_length)
            if reasons:
                violated.append(f"warehouse:{warehouse.name} ({'; '.join(reasons)})")

        return violated

    # ── Detail messages ───────────────────────────────────────────────────────

    def _detail(self, rule: GovernanceRule, violated: List[str]) -> str:
        if not violated:
            return ""
        if isinstance(rule, RequiredTagRule):
            msg = f"required tag '{rule.key}' missing or invalid"
            if rule.allowed_values:
                msg += f" (allowed: {rule.allowed_values})"
            return msg
        if isinstance(rule, MaxWorkersRule):
            return f"max_workers limit is {rule.value}"
        if isinstance(rule, AllowedNodeTypesRule):
            return f"node_type_id must be one of {rule.values}"
        if isinstance(rule, SpotPolicyRule):
            return f"availability must be one of {rule.allowed_types}"
        if isinstance(rule, NamingConventionRule):
            msg = f"name must match pattern '{rule.pattern}'"
            if rule.max_length:
                msg += f" and be ≤{rule.max_length} chars"
            return msg
        return ""


# ── Helpers ───────────────────────────────────────────────────────────────────

def _job_clusters(job) -> List[ClusterConfig]:
    """Collect all distinct ClusterConfig objects referenced by a job."""
    clusters: List[ClusterConfig] = []
    seen_keys: set = set()

    # Job-level shared clusters
    for jc in job.job_clusters:
        clusters.append(jc.new_cluster)
        seen_keys.add(jc.job_cluster_key)

    # Per-task clusters (only inline new_cluster; job_cluster_key already covered)
    for task in job.tasks:
        if task.new_cluster is not None:
            clusters.append(task.new_cluster)

    return clusters


def _effective_max_workers(cluster) -> int | None:
    """Return the effective maximum worker count for a cluster config.

    Returns None when the cluster has neither num_workers nor autoscale,
    indicating a single-node / driver-only config — treated as compliant.
    """
    if cluster.autoscale is not None:
        return cluster.autoscale.max_workers
    if cluster.num_workers is not None:
        return cluster.num_workers
    return None


def _availability(cluster) -> str | None:
    """Return the azure availability type string, or None if not set."""
    if cluster.azure_attributes is None:
        return None
    return cluster.azure_attributes.availability


def _tag_passes(rule: RequiredTagRule, tags: dict) -> bool:
    """Return True if the tags dict satisfies the required tag rule."""
    if rule.key not in tags:
        return False
    if rule.allowed_values is not None:
        return tags[rule.key] in rule.allowed_values
    return True


def _naming_violations(name: str, pattern: re.Pattern, max_length: int | None) -> List[str]:
    """Return a list of violation reason strings for a resource name."""
    reasons = []
    if not pattern.fullmatch(name):
        reasons.append(f"does not match pattern")
    if max_length is not None and len(name) > max_length:
        reasons.append(f"length {len(name)} > {max_length}")
    return reasons
