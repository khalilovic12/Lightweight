"""Unit tests for load_guardrails."""

import textwrap
import pytest
from pathlib import Path

from finowl.ingestion.guardrails_reader import load_guardrails
from finowl.domain.exceptions import GuardrailsConfigError


VALID_YAML = textwrap.dedent("""\
    version: "1.0"
    cost:
      currency: EUR
      thresholds:
        - name: absolute-block
          type: absolute
          value: 500
          action: block
        - name: pct-warn
          type: percentage
          value: 20
          action: warn
""")


def test_valid_config_loads(tmp_path):
    p = tmp_path / "guardrails.yml"
    p.write_text(VALID_YAML)
    config = load_guardrails(p)
    assert config.version == "1.0"
    assert config.cost.currency == "EUR"
    assert len(config.cost.thresholds) == 2
    assert config.cost.thresholds[0].type == "absolute"


def test_missing_file_raises(tmp_path):
    with pytest.raises(GuardrailsConfigError, match="not found"):
        load_guardrails(tmp_path / "nonexistent.yml")


def test_invalid_yaml_raises(tmp_path):
    p = tmp_path / "guardrails.yml"
    p.write_text("version: [\nbad yaml{{")
    with pytest.raises(GuardrailsConfigError, match="Invalid YAML"):
        load_guardrails(p)


def test_not_a_mapping_raises(tmp_path):
    p = tmp_path / "guardrails.yml"
    p.write_text("- item1\n- item2\n")
    with pytest.raises(GuardrailsConfigError, match="must be a YAML mapping"):
        load_guardrails(p)


def test_missing_required_field_raises(tmp_path):
    # missing 'action'
    yaml_content = textwrap.dedent("""\
        version: "1.0"
        cost:
          thresholds:
            - name: no-action
              type: absolute
              value: 100
    """)
    p = tmp_path / "guardrails.yml"
    p.write_text(yaml_content)
    with pytest.raises(GuardrailsConfigError, match="Schema error"):
        load_guardrails(p)


def test_invalid_threshold_type_raises(tmp_path):
    yaml_content = textwrap.dedent("""\
        version: "1.0"
        cost:
          thresholds:
            - name: bad-type
              type: unknown_type
              value: 100
              action: block
    """)
    p = tmp_path / "guardrails.yml"
    p.write_text(yaml_content)
    with pytest.raises(GuardrailsConfigError, match="Schema error"):
        load_guardrails(p)


def test_default_currency_is_eur(tmp_path):
    yaml_content = textwrap.dedent("""\
        version: "1.0"
        cost:
          thresholds:
            - name: t
              type: absolute
              value: 100
              action: warn
    """)
    p = tmp_path / "guardrails.yml"
    p.write_text(yaml_content)
    config = load_guardrails(p)
    assert config.cost.currency == "EUR"


class TestGovernanceRuleLoading:
    def test_required_tag_with_scope_and_enforcement_loads(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: team-tag
                  type: required_tag
                  action: block
                  scope: [job, warehouse]
                  key: "team"
                  enforcement: allowlist
                  allowed_values: ["data-engineering", "ml"]
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        config = load_guardrails(p)
        assert len(config.governance.rules) == 1
        rule = config.governance.rules[0]
        assert rule.scope == ["job", "warehouse"]
        assert rule.enforcement == "allowlist"
        assert rule.allowed_values == ["data-engineering", "ml"]

    def test_required_compute_policy_loads(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: policy-check
                  type: required_compute_policy
                  action: block
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        config = load_guardrails(p)
        assert len(config.governance.rules) == 1
        assert config.governance.rules[0].type == "required_compute_policy"

    def test_required_tag_without_scope_raises(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: bad-rule
                  type: required_tag
                  action: block
                  key: "team"
                  enforcement: unlimited
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        from finowl.domain.exceptions import GuardrailsConfigError
        with pytest.raises(GuardrailsConfigError, match="Schema error"):
            load_guardrails(p)

    def test_max_workers_type_raises(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: old-rule
                  type: max_workers
                  action: block
                  value: 10
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        from finowl.domain.exceptions import GuardrailsConfigError
        with pytest.raises(GuardrailsConfigError, match="Schema error"):
            load_guardrails(p)

    def test_allowed_node_types_raises(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: old-rule
                  type: allowed_node_types
                  action: warn
                  values: ["Standard_D4s_v3"]
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        from finowl.domain.exceptions import GuardrailsConfigError
        with pytest.raises(GuardrailsConfigError, match="Schema error"):
            load_guardrails(p)

    def test_naming_convention_with_scope_loads(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: job-naming
                  type: naming_convention
                  action: block
                  scope: [job, pipeline]
                  pattern: "^[a-z_]+$"
                  max_length: 64
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        config = load_guardrails(p)
        rule = config.governance.rules[0]
        assert rule.scope == ["job", "pipeline"]
        assert rule.pattern == "^[a-z_]+$"
        assert rule.max_length == 64

    def test_naming_convention_without_scope_raises(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: bad-naming
                  type: naming_convention
                  action: block
                  pattern: "^[a-z_]+$"
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        from finowl.domain.exceptions import GuardrailsConfigError
        with pytest.raises(GuardrailsConfigError, match="Schema error"):
            load_guardrails(p)

    def test_spot_policy_raises(self, tmp_path):
        yaml_content = textwrap.dedent("""\
            version: "1.0"
            cost:
              thresholds:
                - name: t
                  type: absolute
                  value: 100
                  action: block
            governance:
              rules:
                - name: old-rule
                  type: spot_policy
                  action: warn
                  allowed_types: ["SPOT_AZURE"]
        """)
        p = tmp_path / "guardrails.yml"
        p.write_text(yaml_content)
        from finowl.domain.exceptions import GuardrailsConfigError
        with pytest.raises(GuardrailsConfigError, match="Schema error"):
            load_guardrails(p)
