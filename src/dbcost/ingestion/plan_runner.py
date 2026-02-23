"""Bundle plan and Terraform subprocess management.

Runs 'databricks bundle plan' and 'terraform plan / show' as subprocesses.
Data extraction from the resulting JSON is handled by plan_parser.py.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from dbcost.domain.exceptions import (
    TerraformNotFoundError,
    TerraformError,
    BundleCliNotFoundError,
    BundleRefreshError,
)


def refresh_bundle_plan(target: str = "dev", bundle_root: Optional[Path] = None) -> None:
    """Run 'databricks bundle plan' to regenerate bundle.tf.json from databricks.yml.

    Must be called before load_tf_plan_json() so the TF configuration reflects
    the current databricks.yml state.

    Args:
        target: Bundle target name (dev, prod, ...).
        bundle_root: Bundle root directory (parent of databricks.yml).
                     Defaults to the current working directory.

    Raises:
        BundleCliNotFoundError: If the databricks CLI is not found on PATH.
        BundleRefreshError: If databricks bundle plan exits with a non-zero status.
    """
    if bundle_root is None:
        bundle_root = Path.cwd()

    if not shutil.which("databricks"):
        raise BundleCliNotFoundError(
            "Databricks CLI not found on PATH.\n"
            "Install it from https://docs.databricks.com/dev-tools/cli/install.html"
        )

    result = subprocess.run(
        ["databricks", "bundle", "plan", "--target", target],
        capture_output=True,
        text=True,
        cwd=str(bundle_root),
    )
    if result.returncode != 0:
        raise BundleRefreshError(
            f"databricks bundle plan failed (exit {result.returncode}):\n{result.stderr}"
        )


def load_tf_plan_json(target: str = "dev", bundle_root: Optional[Path] = None) -> dict:
    """Run terraform plan and return the parsed plan JSON.

    Locates the embedded terraform binary at:
        .databricks/bundle/<target>/bin/terraform

    Runs plan inside:
        .databricks/bundle/<target>/terraform/

    Args:
        target: Bundle target name (dev, prod, ...).
        bundle_root: Bundle root directory (parent of databricks.yml).
                     Defaults to the current working directory.

    Returns:
        Parsed terraform plan JSON as a dict.

    Raises:
        TerraformNotFoundError: If the terraform directory or binary is absent.
        TerraformError: If terraform plan or show exits non-zero.
    """
    if bundle_root is None:
        bundle_root = Path.cwd()

    tf_dir = bundle_root / ".databricks" / "bundle" / target / "terraform"
    tf_bin = bundle_root / ".databricks" / "bundle" / target / "bin" / "terraform"

    if not tf_dir.exists():
        raise TerraformNotFoundError(
            f"Terraform directory not found: {tf_dir}\n"
            f"Run 'databricks bundle deploy --target {target}' first to initialise the bundle."
        )

    if not tf_bin.exists():
        raise TerraformNotFoundError(
            f"Terraform binary not found: {tf_bin}\n"
            f"Run 'databricks bundle deploy --target {target}' to install it."
        )

    plan_result = subprocess.run(
        [str(tf_bin), f"-chdir={tf_dir}", "plan", "-out=tfplan"],
        capture_output=True,
        text=True,
    )
    if plan_result.returncode != 0:
        raise TerraformError(
            f"terraform plan failed (exit {plan_result.returncode}):\n{plan_result.stderr}"
        )

    show_result = subprocess.run(
        [str(tf_bin), f"-chdir={tf_dir}", "show", "-json", "tfplan"],
        capture_output=True,
        text=True,
    )
    if show_result.returncode != 0:
        raise TerraformError(
            f"terraform show -json failed (exit {show_result.returncode}):\n{show_result.stderr}"
        )

    return json.loads(show_result.stdout)
