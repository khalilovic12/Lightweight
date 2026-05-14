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
