"""Tests for guardrails domain models."""
import pytest
from pydantic import ValidationError
from finowl.domain.guardrails import RequiredTagRule, RequiredComputePolicyRule, GovernanceRule
from pydantic import TypeAdapter

_GA = TypeAdapter(GovernanceRule)


def _base(**kwargs):
    return {"name": "t", "type": "required_tag", "action": "block", "key": "team", **kwargs}


class TestRequiredTagRuleScope:
    def test_scope_required(self):
        with pytest.raises(ValidationError):
            RequiredTagRule(name="t", type="required_tag", action="block",
                            key="team", enforcement="unlimited")

    def test_scope_single_surface_valid(self):
        r = RequiredTagRule(**_base(scope=["job"], enforcement="unlimited"))
        assert r.scope == ["job"]

    def test_scope_multi_surface_valid(self):
        r = RequiredTagRule(**_base(scope=["job", "warehouse"], enforcement="unlimited"))
        assert r.scope == ["job", "warehouse"]

    def test_invalid_scope_value_rejected(self):
        with pytest.raises(ValidationError):
            RequiredTagRule(**_base(scope=["unknown_surface"], enforcement="unlimited"))


class TestRequiredTagRuleEnforcement:
    def test_unlimited_default(self):
        r = RequiredTagRule(**_base(scope=["job"]))
        assert r.enforcement == "unlimited"

    def test_unlimited_no_extra_fields_valid(self):
        r = RequiredTagRule(**_base(scope=["job"], enforcement="unlimited"))
        assert r.value is None
        assert r.allowed_values is None

    def test_fixed_requires_value(self):
        with pytest.raises(ValidationError, match="'value'"):
            RequiredTagRule(**_base(scope=["job"], enforcement="fixed"))

    def test_fixed_with_value_valid(self):
        r = RequiredTagRule(**_base(scope=["job"], enforcement="fixed", value="prod"))
        assert r.value == "prod"

    def test_allowlist_requires_allowed_values(self):
        with pytest.raises(ValidationError, match="'allowed_values'"):
            RequiredTagRule(**_base(scope=["job"], enforcement="allowlist"))

    def test_allowlist_with_values_valid(self):
        r = RequiredTagRule(**_base(scope=["job"], enforcement="allowlist",
                                    allowed_values=["a", "b"]))
        assert r.allowed_values == ["a", "b"]

    def test_blocklist_requires_blocked_values(self):
        with pytest.raises(ValidationError, match="'blocked_values'"):
            RequiredTagRule(**_base(scope=["job"], enforcement="blocklist"))

    def test_blocklist_with_values_valid(self):
        r = RequiredTagRule(**_base(scope=["job"], enforcement="blocklist",
                                    blocked_values=["prod"]))
        assert r.blocked_values == ["prod"]

    def test_regex_requires_pattern(self):
        with pytest.raises(ValidationError, match="'pattern'"):
            RequiredTagRule(**_base(scope=["job"], enforcement="regex"))

    def test_regex_valid_pattern(self):
        r = RequiredTagRule(**_base(scope=["job"], enforcement="regex",
                                    pattern="^CC-[0-9]{4}$"))
        assert r.pattern == "^CC-[0-9]{4}$"

    def test_regex_invalid_pattern_raises(self):
        with pytest.raises(ValidationError, match="Invalid regex"):
            RequiredTagRule(**_base(scope=["job"], enforcement="regex", pattern="[invalid"))

    def test_stray_field_for_wrong_mode_raises(self):
        with pytest.raises(ValidationError):
            RequiredTagRule(**_base(scope=["job"], enforcement="unlimited",
                                    allowed_values=["a", "b"]))


class TestRequiredComputePolicyRule:
    def test_loads_with_block_action(self):
        r = RequiredComputePolicyRule(name="t", type="required_compute_policy", action="block")
        assert r.type == "required_compute_policy"

    def test_loads_with_warn_action(self):
        r = RequiredComputePolicyRule(name="t", type="required_compute_policy", action="warn")
        assert r.action == "warn"


class TestRemovedRuleTypes:
    def test_max_workers_type_rejected(self):
        with pytest.raises(ValidationError):
            _GA.validate_python({"name": "t", "type": "max_workers",
                                  "action": "block", "value": 10})

    def test_allowed_node_types_rejected(self):
        with pytest.raises(ValidationError):
            _GA.validate_python({"name": "t", "type": "allowed_node_types",
                                  "action": "warn", "values": ["Standard_D4s_v3"]})

    def test_spot_policy_rejected(self):
        with pytest.raises(ValidationError):
            _GA.validate_python({"name": "t", "type": "spot_policy",
                                  "action": "warn", "allowed_types": ["SPOT_AZURE"]})
