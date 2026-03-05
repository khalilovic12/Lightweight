"""Load and validate the guardrails config file (.dbcost/guardrails.yml)."""

from pathlib import Path

import yaml
from pydantic import ValidationError as PydanticValidationError

from dbcost.domain.guardrails import GuardrailsConfig
from dbcost.domain.exceptions import GuardrailsConfigError


def load_guardrails(path: Path) -> GuardrailsConfig:
    """Parse and validate a guardrails YAML config file.

    Raises:
        GuardrailsConfigError: on missing file, invalid YAML, or schema violation.
    """
    if not path.exists():
        raise GuardrailsConfigError(f"Guardrails config not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise GuardrailsConfigError(f"Invalid YAML in {path}: {e}")
    if not isinstance(raw, dict):
        raise GuardrailsConfigError(f"Guardrails config must be a YAML mapping: {path}")
    try:
        return GuardrailsConfig.model_validate(raw)
    except PydanticValidationError as e:
        raise GuardrailsConfigError(f"Schema error in {path}: {e}")
