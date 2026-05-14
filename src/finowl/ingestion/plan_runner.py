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

from finowl.domain.exceptions import (
    TerraformNotFoundError,
    TerraformError,
    BundleCliNotFoundError,
    BundleRefreshError,
)


def refresh_bundle_plan(bundle_root: Optional[Path] = None) -> None:
    """Run 'databricks bundle plan' using the bundle's default target.

    Must be called before load_tf_plan_json() so the TF configuration reflects
    the current databricks.yml state.

    Args:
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
        ["databricks", "bundle", "plan"],
        capture_output=True,
        text=True,
        cwd=str(bundle_root),
    )
    if result.returncode != 0:
        raise BundleRefreshError(
            f"databricks bundle plan failed (exit {result.returncode}):\n{result.stderr}"
        )


def load_tf_plan_json(bundle_root: Optional[Path] = None) -> dict:
    """Run terraform plan and return the parsed plan JSON.

    Discovers the terraform directory by scanning .databricks/bundle/ for the
    first subdirectory that contains a terraform/ folder — no target name needed.

    Args:
        bundle_root: Bundle root directory (parent of databricks.yml).
                     Defaults to the current working directory.

    Returns:
        Parsed terraform plan JSON as a dict.

    Raises:
        TerraformNotFoundError: If no terraform directory can be found.
        TerraformError: If terraform plan or show exits non-zero.
    """
    if bundle_root is None:
        bundle_root = Path.cwd()

    bundle_dir = bundle_root / ".databricks" / "bundle"
    if not bundle_dir.exists():
        raise TerraformNotFoundError(
            f"Bundle directory not found: {bundle_dir}\n"
            "Run 'databricks bundle deploy' first to initialise the bundle."
        )

    # Find the first target dir that has a terraform subdirectory
    tf_dir: Optional[Path] = None
    tf_bin: Optional[Path] = None
    for target_dir in sorted(bundle_dir.iterdir()):
        candidate_tf = target_dir / "terraform"
        candidate_bin = target_dir / "bin" / "terraform"
        if candidate_tf.exists() and candidate_bin.exists():
            tf_dir = candidate_tf
            tf_bin = candidate_bin
            break

    if tf_dir is None or tf_bin is None:
        raise TerraformNotFoundError(
            f"No terraform directory found under {bundle_dir}.\n"
            "Run 'databricks bundle deploy' first to initialise the bundle."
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
