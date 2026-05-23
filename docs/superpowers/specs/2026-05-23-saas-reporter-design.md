# Design: SaaS Reporter — CLI → finowl Platform Integration

**Date:** 2026-05-23  
**Status:** Approved  
**Scope:** `breakdown`, `diff`, `guard` commands

---

## Overview

When `FINOWL_HOST` and `FINOWL_KEY` environment variables are both present, the CLI POSTs the result of each executed command to the finowl SaaS platform. This enables the platform to consume CLI output as structured data for dashboards, history, alerts, and other features.

The integration is transparent — it does not change what the CLI prints to stdout, does not alter exit codes on success, and is completely inactive when credentials are absent.

---

## Architecture

### New module

`src/finowl/services/reporter.py`

Single public function:

```python
def report_run(envelope: dict) -> None
```

Called once per command execution, after the result envelope is built and before the final `sys.exit()`. The commands pass the same envelope dict used for `--output json` output. No new third-party dependencies — uses stdlib `urllib.request`.

### Integration points in `commands.py`

Each of the three command handlers already builds a complete `envelope` dict on every exit path (success and error). One `report_run(envelope)` call is inserted on each path, before `sys.exit()`.

- `breakdown` — all exit paths
- `diff` — all exit paths  
- `guard_command` — the final combined `build_envelope(...)` call (line ~810) covers all outcomes

The `--output` flag is irrelevant to reporting — the POST always uses JSON.

---

## `reporter.py` internals

### Flow

```
report_run(envelope)
  │
  ├─ FINOWL_HOST or FINOWL_KEY absent → return silently (no-op)
  │
  ├─ Resolve run_id (first match wins):
  │    FINOWL_RUN_ID → GITHUB_RUN_ID → GITLAB_CI_PIPELINE_ID → BUILD_BUILDID → uuid4()
  │
  ├─ Build POST payload (flat, not nested under envelope):
  │    {
  │      "run_id":      "<resolved>",
  │      "command":     envelope["command"],
  │      "version":     envelope["version"],
  │      "timestamp":   envelope["timestamp"],
  │      "bundle_path": envelope["bundle_path"],
  │      "passed":      envelope["passed"],
  │      "result":      envelope.get("result"),   ← None if error path
  │      "error":       envelope.get("error"),    ← None if success path
  │    }
  │
  ├─ POST {FINOWL_HOST}/api/v1/runs
  │    Headers:
  │      Authorization: Bearer {FINOWL_KEY}
  │      Content-Type: application/json
  │    Timeout: 10s
  │
  ├─ HTTP 2xx → return silently
  │
  └─ Any failure (network error, non-2xx, timeout):
       print warning to stderr:
         "[finowl] WARNING: failed to report run to SaaS — <reason>"
       sys.exit(3)
```

### Exit code contract

| Code | Meaning |
|------|---------|
| `0` | Command passed, reporting succeeded (or no credentials) |
| `1` | Guardrail block triggered |
| `2` | Configuration / setup error (missing bundle, bad guardrails file) |
| `3` | Reporting failure (credentials present but POST failed) |

Exit code `3` is distinct so CI can differentiate a reporting failure from a guard failure.

---

## Environment variables

| Variable | Required | Description |
|----------|----------|-------------|
| `FINOWL_HOST` | Yes (with KEY) | Base URL of the finowl SaaS, e.g. `https://app.finowl.io` |
| `FINOWL_KEY` | Yes (with HOST) | Bearer token for authentication |
| `FINOWL_RUN_ID` | No | Explicit run ID override. Auto-detected from CI env if absent. |

Both `FINOWL_HOST` and `FINOWL_KEY` must be present to activate reporting. Either alone is treated as absent (no-op + no warning).

---

## API contract (CLI side)

```
POST {FINOWL_HOST}/api/v1/runs
Authorization: Bearer {FINOWL_KEY}
Content-Type: application/json

{
  "run_id": "7890abcd",
  "command": "guard",
  "version": "0.1.0",
  "timestamp": "2026-05-23T14:00:00Z",
  "bundle_path": "databricks.yml",
  "passed": true,
  "result": { ... },
  "error": null
}
```

Expected success response: any `2xx` status code. The CLI does not parse the response body.

---

## What is NOT in scope

- Batching multiple commands into one HTTP request (each command POSTs independently; the server groups by `run_id`)
- Retry logic (one attempt, 10s timeout, then fail)
- Response body parsing
- Any change to stdout output or existing exit codes 0, 1, 2
