# SaaS Reporter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When `FINOWL_HOST` and `FINOWL_KEY` env vars are set, POST each command result as JSON to the finowl SaaS platform after every `breakdown`, `diff`, or `guard` execution, blocking CI (exit 3) on POST failure.

**Architecture:** A new `reporter.py` service exposes a single `report_run(envelope)` function. Each CLI command already builds a JSON `envelope` dict — commands call `report_run(envelope)` on every exit path (success, error, and early exits). The reporter checks credentials, resolves a run ID from CI env vars or generates a UUID, and POSTs via stdlib `urllib.request` — no new dependencies.

**Tech Stack:** Python stdlib only (`urllib.request`, `json`, `os`, `uuid`). Tests use `pytest` + `unittest.mock`. Click `CliRunner` for command integration tests.

---

## File Map

| Action | Path | Responsibility |
|--------|------|----------------|
| **Create** | `src/finowl/services/reporter.py` | `report_run(envelope)` — credential check, run ID resolution, HTTP POST, exit-3 on failure |
| **Create** | `tests/unit/test_reporter.py` | Unit tests for reporter (no-op, run ID priority, request shape, failure exits) |
| **Create** | `tests/unit/test_reporter_commands.py` | Integration tests: verify each command calls `report_run` on all exit paths |
| **Modify** | `src/finowl/cli/commands.py` | Add `report_run` import; refactor all 3 commands to always build envelope + call `report_run` |

---

## Task 1: Write failing tests for `reporter.py`

**Files:**
- Create: `tests/unit/test_reporter.py`

- [ ] **Step 1: Write the test file**

```python
"""Unit tests for reporter.report_run."""
import json
import os
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from finowl.services.reporter import report_run

_ENVELOPE = {
    "command": "breakdown",
    "version": "0.1.0",
    "timestamp": "2026-01-01T00:00:00Z",
    "bundle_path": "databricks.yml",
    "passed": True,
    "result": {"total_cost_excl_vat": 42.0},
}

_ENV = {"FINOWL_HOST": "https://app.finowl.io", "FINOWL_KEY": "secret"}


def _mock_response():
    resp = MagicMock()
    resp.__enter__ = lambda s: s
    resp.__exit__ = MagicMock(return_value=False)
    return resp


class TestNoOp:
    def test_no_op_when_both_absent(self):
        with patch.dict(os.environ, {}, clear=True):
            report_run(_ENVELOPE)  # must not raise

    def test_no_op_when_only_host_set(self):
        with patch.dict(os.environ, {"FINOWL_HOST": "https://app.finowl.io"}, clear=True):
            report_run(_ENVELOPE)

    def test_no_op_when_only_key_set(self):
        with patch.dict(os.environ, {"FINOWL_KEY": "secret"}, clear=True):
            report_run(_ENVELOPE)


class TestRunIdResolution:
    def test_uses_finowl_run_id(self):
        env = {**_ENV, "FINOWL_RUN_ID": "my-run-123"}
        with patch.dict(os.environ, env, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["run_id"] == "my-run-123"

    def test_falls_back_to_github_run_id(self):
        env = {**_ENV, "GITHUB_RUN_ID": "gh-456"}
        with patch.dict(os.environ, env, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["run_id"] == "gh-456"

    def test_falls_back_to_gitlab_pipeline_id(self):
        env = {**_ENV, "GITLAB_CI_PIPELINE_ID": "gl-789"}
        with patch.dict(os.environ, env, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["run_id"] == "gl-789"

    def test_falls_back_to_azure_build_id(self):
        env = {**_ENV, "BUILD_BUILDID": "az-101"}
        with patch.dict(os.environ, env, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["run_id"] == "az-101"

    def test_generates_uuid_when_no_run_id_env(self):
        import re
        with patch.dict(os.environ, _ENV, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert re.match(
            r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
            payload["run_id"],
        )

    def test_finowl_run_id_takes_priority_over_github(self):
        env = {**_ENV, "FINOWL_RUN_ID": "finowl-first", "GITHUB_RUN_ID": "gh-second"}
        with patch.dict(os.environ, env, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["run_id"] == "finowl-first"


class TestRequestShape:
    def test_posts_to_correct_endpoint(self):
        with patch.dict(os.environ, {**_ENV, "FINOWL_RUN_ID": "r"}, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        req = mock_open.call_args[0][0]
        assert req.full_url == "https://app.finowl.io/api/v1/runs"
        assert req.method == "POST"

    def test_strips_trailing_slash_from_host(self):
        env = {"FINOWL_HOST": "https://app.finowl.io/", "FINOWL_KEY": "secret", "FINOWL_RUN_ID": "r"}
        with patch.dict(os.environ, env, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        assert mock_open.call_args[0][0].full_url == "https://app.finowl.io/api/v1/runs"

    def test_uses_bearer_auth(self):
        with patch.dict(os.environ, {**_ENV, "FINOWL_RUN_ID": "r"}, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        req = mock_open.call_args[0][0]
        assert req.get_header("Authorization") == "Bearer secret"

    def test_content_type_is_json(self):
        with patch.dict(os.environ, {**_ENV, "FINOWL_RUN_ID": "r"}, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        assert mock_open.call_args[0][0].get_header("Content-type") == "application/json"

    def test_payload_contains_all_envelope_fields(self):
        with patch.dict(os.environ, {**_ENV, "FINOWL_RUN_ID": "r1"}, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["run_id"] == "r1"
        assert payload["command"] == "breakdown"
        assert payload["version"] == "0.1.0"
        assert payload["timestamp"] == "2026-01-01T00:00:00Z"
        assert payload["bundle_path"] == "databricks.yml"
        assert payload["passed"] is True
        assert payload["result"] == {"total_cost_excl_vat": 42.0}
        assert payload["error"] is None

    def test_payload_error_field_when_envelope_has_error(self):
        envelope_err = {
            "command": "guard",
            "version": "0.1.0",
            "timestamp": "2026-01-01T00:00:00Z",
            "bundle_path": "databricks.yml",
            "passed": False,
            "error": "something broke",
        }
        with patch.dict(os.environ, {**_ENV, "FINOWL_RUN_ID": "r1"}, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(envelope_err)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["error"] == "something broke"
        assert payload["result"] is None


class TestFailureHandling:
    def test_exits_3_on_url_error(self, capsys):
        with patch.dict(os.environ, _ENV, clear=True):
            with patch("urllib.request.urlopen",
                       side_effect=urllib.error.URLError("connection refused")):
                with pytest.raises(SystemExit) as exc:
                    report_run(_ENVELOPE)
        assert exc.value.code == 3
        assert "[finowl]" in capsys.readouterr().err

    def test_exits_3_on_http_error(self, capsys):
        with patch.dict(os.environ, _ENV, clear=True):
            with patch("urllib.request.urlopen",
                       side_effect=urllib.error.HTTPError("url", 500, "Server Error", {}, None)):
                with pytest.raises(SystemExit) as exc:
                    report_run(_ENVELOPE)
        assert exc.value.code == 3
        assert "[finowl]" in capsys.readouterr().err

    def test_warning_contains_http_status_code(self, capsys):
        with patch.dict(os.environ, _ENV, clear=True):
            with patch("urllib.request.urlopen",
                       side_effect=urllib.error.HTTPError("url", 403, "Forbidden", {}, None)):
                with pytest.raises(SystemExit):
                    report_run(_ENVELOPE)
        assert "403" in capsys.readouterr().err

    def test_silent_on_success(self, capsys):
        with patch.dict(os.environ, _ENV, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()):
                report_run(_ENVELOPE)  # must not raise
        captured = capsys.readouterr()
        assert captured.err == ""
        assert captured.out == ""
```

- [ ] **Step 2: Run to verify all tests fail (module does not exist yet)**

```bash
cd /Users/khalil/IdeaProjects/finowl
pytest tests/unit/test_reporter.py -v 2>&1 | head -20
```

Expected: `ModuleNotFoundError: No module named 'finowl.services.reporter'`

---

## Task 2: Implement `reporter.py`

**Files:**
- Create: `src/finowl/services/reporter.py`

- [ ] **Step 1: Create the module**

```python
"""Report CLI run results to the finowl SaaS platform."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
import uuid


def _resolve_run_id() -> str:
    for var in ("FINOWL_RUN_ID", "GITHUB_RUN_ID", "GITLAB_CI_PIPELINE_ID", "BUILD_BUILDID"):
        val = os.environ.get(var)
        if val:
            return val
    return str(uuid.uuid4())


def report_run(envelope: dict) -> None:
    host = os.environ.get("FINOWL_HOST", "").rstrip("/")
    key = os.environ.get("FINOWL_KEY", "")
    if not host or not key:
        return

    run_id = _resolve_run_id()
    payload = {
        "run_id": run_id,
        "command": envelope["command"],
        "version": envelope["version"],
        "timestamp": envelope["timestamp"],
        "bundle_path": envelope["bundle_path"],
        "passed": envelope["passed"],
        "result": envelope.get("result"),
        "error": envelope.get("error"),
    }

    req = urllib.request.Request(
        f"{host}/api/v1/runs",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
    except urllib.error.HTTPError as e:
        print(f"[finowl] WARNING: failed to report run to SaaS — HTTP {e.code}", file=sys.stderr)
        sys.exit(3)
    except urllib.error.URLError as e:
        print(f"[finowl] WARNING: failed to report run to SaaS — {e.reason}", file=sys.stderr)
        sys.exit(3)
```

- [ ] **Step 2: Run the tests and verify they pass**

```bash
cd /Users/khalil/IdeaProjects/finowl
pytest tests/unit/test_reporter.py -v
```

Expected: all tests pass.

- [ ] **Step 3: Commit**

```bash
cd /Users/khalil/IdeaProjects/finowl
git add src/finowl/services/reporter.py tests/unit/test_reporter.py
git commit -m "feat: add reporter.report_run for SaaS CI integration"
```

---

## Task 3: Integrate `report_run` into `breakdown`

**Files:**
- Modify: `src/finowl/cli/commands.py`
- Create: `tests/unit/test_reporter_commands.py` (start file here, add to it in Tasks 4 and 5)

- [ ] **Step 1: Write the failing test**

Create `tests/unit/test_reporter_commands.py`:

```python
"""Integration tests: verify commands call report_run on all exit paths."""
import pytest
from unittest.mock import patch
from click.testing import CliRunner

from finowl.cli.commands import cli


@pytest.fixture
def runner():
    return CliRunner()


class TestBreakdownReporter:
    def test_calls_report_run_on_bundle_not_found(self, runner, tmp_path):
        bundle = tmp_path / "missing.yml"
        with patch("finowl.services.reporter.report_run") as mock_report:
            runner.invoke(cli, ["breakdown", "--bundle", str(bundle)])
        mock_report.assert_called_once()
        env = mock_report.call_args[0][0]
        assert env["command"] == "breakdown"
        assert env["passed"] is False
        assert env["error"] is not None
```

- [ ] **Step 2: Run to verify it fails**

```bash
cd /Users/khalil/IdeaProjects/finowl
pytest tests/unit/test_reporter_commands.py::TestBreakdownReporter -v
```

Expected: `AssertionError: Expected 'report_run' to have been called once. Called 0 times.`

- [ ] **Step 3: Add `report_run` import to `commands.py`**

At the top of `src/finowl/cli/commands.py`, after the existing `from finowl.services.cost_engine import (...)` block, add:

```python
from finowl.services.reporter import report_run
```

- [ ] **Step 4: Refactor the `breakdown` function — all 7 exit paths**

In `src/finowl/cli/commands.py`, replace the entire body of `breakdown` with the following. The key changes on every exit path are: (1) build the envelope outside the `if output == "json":` block so it always exists, (2) call `report_run(_env)` before `sys.exit`.

**Exit 1 — bundle not found (replace lines 83–92):**
```python
    if not bundle.exists():
        _env = build_envelope(
            "breakdown", bundle, passed=False,
            error=f"Bundle file not found: {bundle}",
        )
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print(f"[red bold]Bundle file not found:[/red bold] {bundle}")
            console.print("[dim]Hint: use --bundle to specify a path, e.g. finowl breakdown --bundle path/to/databricks.yml[/dim]")
        report_run(_env)
        sys.exit(1)
```

**Exit 2 — no resources (replace lines 99–109):**
```python
        if not resources.jobs and not resources.pipelines and not resources.warehouses:
            _empty = {
                "total_cost_excl_vat": 0, "total_cost_incl_vat": 0,
                "jobs_total": 0, "pipelines_total": 0, "warehouses_total": 0,
                "resources": [], "serverless_jobs": [], "serverless_pipelines": [],
            }
            _env = build_envelope("breakdown", bundle, passed=True, result=_empty)
            if output == "json":
                print(_json.dumps(_env, indent=2))
            else:
                console.print("[yellow]No resources found in bundle[/yellow]")
            report_run(_env)
            sys.exit(0)
```

**Exit 3 — no cache file (JSON-only path, replace lines 118–127):**
```python
            if not cache_path.exists() and _has_triggered_tasks(resources, calc):
                _err = (
                    f"No cached duration file found at {cache_path}. "
                    "Run 'finowl breakdown' interactively first to populate it, "
                    "then re-run with --output json."
                )
                _env = build_envelope("breakdown", bundle, passed=False, error=_err)
                print(_json.dumps(_env, indent=2))
                report_run(_env)
                sys.exit(1)
```

**Exit 4 — success (replace lines 146–172):**
```python
        _env = build_envelope(
            "breakdown", bundle, passed=True,
            result=serialize_breakdown_result(result),
        )
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print()
            console.print(Panel.fit(
                f"[bold cyan]Monthly Cost Breakdown[/bold cyan]\n"
                f"Pricing Model: Azure Pay As You Go — Premium tier",
                border_style="cyan"
            ))
            console.print()
            if result.jobs:
                render_jobs_cost_table(result.jobs)
                console.print(f"\n[bold]Jobs Total: €{result.jobs_total:.2f}/month[/bold]\n")
                if result.serverless_jobs:
                    render_serverless_warning("job", result.serverless_jobs)
            if result.pipelines:
                render_pipelines_cost_table(result.pipelines)
                console.print(f"\n[bold]Pipelines Total: €{result.pipelines_total:.2f}/month[/bold]\n")
                if result.serverless_pipelines:
                    render_serverless_warning("pipeline", result.serverless_pipelines)
            render_cost_summary(result.total_cost)
        report_run(_env)
```

**Exits 5–7 — exception handlers (replace lines 174–199):**
```python
    except ValidationError as e:
        _env = build_envelope("breakdown", bundle, passed=False, error=str(e))
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print(f"[red]Validation error:[/red] {e}")
        report_run(_env)
        sys.exit(1)
    except BundleFileNotFoundError as e:
        _env = build_envelope("breakdown", bundle, passed=False, error=str(e))
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print(f"[red]File not found:[/red] {e}")
        report_run(_env)
        sys.exit(1)
    except Exception as e:
        _env = build_envelope("breakdown", bundle, passed=False, error=str(e))
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print(f"[red]Error:[/red] {e}")
            import traceback
            console.print(traceback.format_exc())
        report_run(_env)
        sys.exit(1)
```

- [ ] **Step 5: Run the test and verify it passes**

```bash
cd /Users/khalil/IdeaProjects/finowl
pytest tests/unit/test_reporter_commands.py::TestBreakdownReporter -v
```

Expected: PASS.

- [ ] **Step 6: Run the full unit test suite to check for regressions**

```bash
cd /Users/khalil/IdeaProjects/finowl
pytest tests/unit/ -v
```

Expected: all tests pass.

- [ ] **Step 7: Commit**

```bash
cd /Users/khalil/IdeaProjects/finowl
git add src/finowl/cli/commands.py tests/unit/test_reporter_commands.py
git commit -m "feat: call report_run on all breakdown exit paths"
```

---

## Task 4: Integrate `report_run` into `diff`

**Files:**
- Modify: `src/finowl/cli/commands.py`
- Modify: `tests/unit/test_reporter_commands.py`

- [ ] **Step 1: Add failing test**

Append to `tests/unit/test_reporter_commands.py`:

```python
class TestDiffReporter:
    def test_calls_report_run_on_bundle_not_found(self, runner, tmp_path):
        bundle = tmp_path / "missing.yml"
        with patch("finowl.services.reporter.report_run") as mock_report:
            runner.invoke(cli, ["diff", "--bundle", str(bundle)])
        mock_report.assert_called_once()
        env = mock_report.call_args[0][0]
        assert env["command"] == "diff"
        assert env["passed"] is False
        assert env["error"] is not None
```

- [ ] **Step 2: Run to verify it fails**

```bash
cd /Users/khalil/IdeaProjects/finowl
pytest tests/unit/test_reporter_commands.py::TestDiffReporter -v
```

Expected: `AssertionError: Expected 'report_run' to have been called once. Called 0 times.`

- [ ] **Step 3: Refactor the `diff` function — all 9 exit paths**

**Exit 1 — bundle not found (replace lines 232–241):**
```python
    if not bundle.exists():
        _env = build_envelope(
            "diff", bundle, passed=False,
            error=f"Bundle file not found: {bundle}",
        )
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print(f"[red bold]Bundle file not found:[/red bold] {bundle}")
            console.print("[dim]Hint: use --bundle to specify a path, e.g. finowl diff --bundle path/to/databricks.yml[/dim]")
        report_run(_env)
        sys.exit(1)
```

**Exit 2 — no cluster changes (replace lines 251–259):**
```python
        if not cluster_changes:
            _env = build_envelope(
                "diff", bundle, passed=True,
                result={"cost_before": 0, "cost_after": 0, "delta": 0, "resources": []},
            )
            if output == "json":
                print(_json.dumps(_env, indent=2))
            else:
                console.print("[green]No cluster changes detected — costs are unchanged.[/green]\n")
            report_run(_env)
            return
```

**Exit 3 — no pricing data for diffs (replace lines 298–306):**
```python
        if not diffs:
            _env = build_envelope(
                "diff", bundle, passed=True,
                result={"cost_before": 0, "cost_after": 0, "delta": 0, "resources": []},
            )
            if output == "json":
                print(_json.dumps(_env, indent=2))
            else:
                console.print("[yellow]No cost differences could be calculated (pricing data missing for affected instances).[/yellow]\n")
            report_run(_env)
            return
```

**Exit 4 — success with diffs (replace lines 308–319):**
```python
        _env = build_envelope(
            "diff", bundle, passed=True,
            result=serialize_diff_result(diffs),
        )
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            render_diff_table(
                diffs,
                hours_map=hours_map,
                resource_changes=resource_changes,
                task_durations=task_durations,
            )
        report_run(_env)
```

**Exits 5–9 — exception handlers (replace lines 321–352):**
```python
    except BundleCliNotFoundError as e:
        _env = build_envelope("diff", bundle, passed=False, error=str(e))
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print(f"[red bold]Databricks CLI Error:[/red bold] {e}")
        report_run(_env)
        sys.exit(1)
    except BundleRefreshError as e:
        _env = build_envelope("diff", bundle, passed=False, error=str(e))
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print(f"[red bold]Bundle Plan Error:[/red bold] {e}")
        report_run(_env)
        sys.exit(1)
    except TerraformNotFoundError as e:
        _env = build_envelope("diff", bundle, passed=False, error=str(e))
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print(f"[red bold]Terraform Error:[/red bold] {e}")
        report_run(_env)
        sys.exit(1)
    except TerraformError as e:
        _env = build_envelope("diff", bundle, passed=False, error=str(e))
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print(f"[red bold]Terraform Error:[/red bold] {e}")
        report_run(_env)
        sys.exit(1)
    except Exception as e:
        _env = build_envelope("diff", bundle, passed=False, error=str(e))
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print(f"[red bold]Error:[/red bold] {e}")
            import traceback
            console.print(traceback.format_exc())
        report_run(_env)
        sys.exit(1)
```

Note: `serialize_diff_result` is already a lazy import inside `diff`. Ensure the import line `from finowl.services.output_serializer import build_envelope, serialize_diff_result` is present at the top of the `diff` function body — it already is in the original code.

- [ ] **Step 4: Run the test and verify it passes**

```bash
cd /Users/khalil/IdeaProjects/finowl
pytest tests/unit/test_reporter_commands.py::TestDiffReporter -v
```

Expected: PASS.

- [ ] **Step 5: Run the full unit test suite**

```bash
cd /Users/khalil/IdeaProjects/finowl
pytest tests/unit/ -v
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
cd /Users/khalil/IdeaProjects/finowl
git add src/finowl/cli/commands.py tests/unit/test_reporter_commands.py
git commit -m "feat: call report_run on all diff exit paths"
```

---

## Task 5: Integrate `report_run` into `guard_command`

**Files:**
- Modify: `src/finowl/cli/commands.py`
- Modify: `tests/unit/test_reporter_commands.py`

- [ ] **Step 1: Add failing test**

Append to `tests/unit/test_reporter_commands.py`:

```python
class TestGuardReporter:
    def test_calls_report_run_on_bundle_not_found(self, runner, tmp_path):
        bundle = tmp_path / "missing.yml"
        with patch("finowl.services.reporter.report_run") as mock_report:
            runner.invoke(cli, ["guard", "--bundle", str(bundle)])
        mock_report.assert_called_once()
        env = mock_report.call_args[0][0]
        assert env["command"] == "guard"
        assert env["passed"] is False
        assert env["error"] is not None
```

- [ ] **Step 2: Run to verify it fails**

```bash
cd /Users/khalil/IdeaProjects/finowl
pytest tests/unit/test_reporter_commands.py::TestGuardReporter -v
```

Expected: `AssertionError: Expected 'report_run' to have been called once. Called 0 times.`

- [ ] **Step 3: Refactor the `guard_command` function — 3 exit paths**

**Exit 1 — bundle not found (replace lines ~691–700):**
```python
    if not bundle.exists():
        _env = build_envelope(
            "guard", bundle, passed=False,
            error=f"Bundle file not found: {bundle}",
        )
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print(f"[red bold]Bundle file not found:[/red bold] {bundle}")
            console.print("[dim]Hint: use --bundle to specify a path, e.g. finowl guard --bundle path/to/databricks.yml[/dim]")
        report_run(_env)
        sys.exit(2)
```

**Exit 2 — guardrails config error (replace lines ~703–711):**
```python
    try:
        guardrails_config = load_guardrails(guardrails)
    except GuardrailsConfigError as e:
        _env = build_envelope("guard", bundle, passed=False, error=str(e))
        if output == "json":
            print(_json.dumps(_env, indent=2))
        else:
            console.print(f"[red bold]Guardrails Config Error:[/red bold] {e}")
        report_run(_env)
        sys.exit(2)
```

**Exit 3 — final combined exit (replace lines ~789–833):**

The current code builds the envelope only in JSON mode and renders in table mode before exiting. Replace with:

```python
    # ── Output ────────────────────────────────────────────────────────────────
    _env = build_envelope("guard", bundle, passed=overall_passed, result=result_payload)

    if output == "json":
        print(_json.dumps(_env, indent=2))
    else:
        if cost_error:
            console.print(f"[red bold]Cost Check Error:[/red bold] {cost_error}")
            console.print()
        elif cost_skipped_reason == "no_changes":
            console.print("[green]No cluster changes detected — costs are unchanged.[/green]\n")
        elif cost_skipped_reason == "no_pricing_data":
            console.print("[yellow]No cost differences could be calculated (pricing data missing).[/yellow]\n")
        elif cost_result is not None:
            render_guard_result(cost_result)

        if gov_error:
            console.print(f"[red bold]Governance Check Error:[/red bold] {gov_error}")
            console.print()
        elif gov_result is not None:
            render_governance_result(gov_result)

    # ── Report & Exit ─────────────────────────────────────────────────────────
    report_run(_env)
    if cost_error or gov_error:
        sys.exit(2)
    sys.exit(0 if overall_passed else 1)
```

Note: `result_payload` is already assembled earlier in the function (the dict built up across lines ~792–812 in the original). Keep that logic unchanged — only the final output block and exit lines change.

Also add `build_envelope` and `serialize_guard_result`/`serialize_governance_result` imports to the lazy imports at the top of `guard_command` — they are already present in the original function.

- [ ] **Step 4: Run the test and verify it passes**

```bash
cd /Users/khalil/IdeaProjects/finowl
pytest tests/unit/test_reporter_commands.py::TestGuardReporter -v
```

Expected: PASS.

- [ ] **Step 5: Run the full test suite**

```bash
cd /Users/khalil/IdeaProjects/finowl
pytest tests/unit/ -v
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
cd /Users/khalil/IdeaProjects/finowl
git add src/finowl/cli/commands.py tests/unit/test_reporter_commands.py
git commit -m "feat: call report_run on all guard exit paths"
```

---

## Self-Review

**Spec coverage check:**

| Spec requirement | Covered by |
|---|---|
| Check FINOWL_HOST + FINOWL_KEY | Task 2, `TestNoOp` |
| Run ID: FINOWL_RUN_ID → GITHUB → GITLAB → AZURE → uuid | Task 2, `TestRunIdResolution` |
| POST to `{HOST}/api/v1/runs` | Task 2, `TestRequestShape` |
| Bearer auth header | Task 2, `TestRequestShape` |
| 10s timeout | reporter.py implementation (timeout=10) |
| Silent on success | Task 2, `TestFailureHandling::test_silent_on_success` |
| Warn + exit 3 on failure | Task 2, `TestFailureHandling` |
| report_run called from breakdown | Task 3 |
| report_run called from diff | Task 4 |
| report_run called from guard | Task 5 |
| POST uses JSON regardless of --output flag | Tasks 3–5 (envelope built in both modes) |
| Exit 3 distinct from 0, 1, 2 | reporter.py + spec doc |

**No placeholders found.**

**Type consistency:** `report_run(envelope: dict)` used consistently across all tasks. `build_envelope` returns `dict` — matches.
