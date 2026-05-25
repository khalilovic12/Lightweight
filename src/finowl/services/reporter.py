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
