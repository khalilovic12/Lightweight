"""Persistent duration cache for dbcost workloads.

Stores user-provided duration estimates (minutes per run) for each triggered
workload, keyed by (resource_type, resource_name, task_key).  Persisted as a
human-readable JSON file next to databricks.yml so it can be committed to git
and shared across team members.

File location: <bundle_root>/.dbcost/durations.json

Key format: "resource_type:resource_name:task_key"
  - "job:daily_etl:ingest_task"   (job task)
  - "pipeline:my_dlt:null"        (pipeline — no sub-task)

The file is a flat JSON object mapping keys to duration in minutes.
Edit values directly to override estimates manually.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional


CACHE_FILENAME = "durations.json"
CACHE_DIR = ".dbcost"


class DurationCache:
    """Persist per-task duration estimates to .dbcost/durations.json."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._entries: dict[str, float] = {}
        if path.exists():
            self._load()

    @staticmethod
    def make_key(resource_type: str, resource_name: str, task_key: Optional[str]) -> str:
        """Encode (resource_type, resource_name, task_key) as a flat cache key."""
        tk = task_key if task_key is not None else "null"
        return f"{resource_type}:{resource_name}:{tk}"

    def get(
        self,
        resource_type: str,
        resource_name: str,
        task_key: Optional[str],
    ) -> Optional[float]:
        """Return cached duration_minutes or None if absent."""
        return self._entries.get(self.make_key(resource_type, resource_name, task_key))

    def get_all_for_resource(
        self,
        resource_type: str,
        resource_name: str,
    ) -> dict[Optional[str], float]:
        """Return all cached durations for a resource, keyed by task_key."""
        prefix = f"{resource_type}:{resource_name}:"
        result: dict[Optional[str], float] = {}
        for key, duration in self._entries.items():
            if key.startswith(prefix):
                task_part = key[len(prefix):]
                tk: Optional[str] = None if task_part == "null" else task_part
                result[tk] = duration
        return result

    def set(
        self,
        resource_type: str,
        resource_name: str,
        task_key: Optional[str],
        duration_minutes: float,
    ) -> None:
        """Add or update a cached duration."""
        self._entries[self.make_key(resource_type, resource_name, task_key)] = duration_minutes

    def delete_resource(self, resource_type: str, resource_name: str) -> int:
        """Remove all entries for a resource. Returns count removed."""
        prefix = f"{resource_type}:{resource_name}:"
        to_remove = [k for k in self._entries if k.startswith(prefix)]
        for k in to_remove:
            del self._entries[k]
        return len(to_remove)

    def save(self) -> None:
        """Write the cache to disk as a nested structure."""
        nested: dict = {}
        for key, duration in self._entries.items():
            rtype, rname, tkey = key.split(":", 2)
            nested.setdefault(rtype, {})
            if tkey == "null":
                nested[rtype][rname] = duration
            else:
                nested[rtype].setdefault(rname, {})[tkey] = duration
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(nested, indent=2), encoding="utf-8")

    def _load(self) -> None:
        """Load from disk. Silent on corrupt/missing file — starts fresh."""
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        for rtype, resources in raw.items():
            if not isinstance(resources, dict):
                continue
            for rname, tasks in resources.items():
                if isinstance(tasks, (int, float)):
                    try:
                        self._entries[self.make_key(rtype, rname, None)] = float(tasks)
                    except (TypeError, ValueError):
                        continue
                elif isinstance(tasks, dict):
                    for tkey, duration in tasks.items():
                        try:
                            self._entries[self.make_key(rtype, rname, tkey)] = float(duration)
                        except (TypeError, ValueError):
                            continue
