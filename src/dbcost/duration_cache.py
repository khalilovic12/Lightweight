"""Persistent duration cache for dbcost workloads.

Stores user-provided duration estimates (minutes per run) for each triggered
workload, keyed by (resource_type, resource_name, task_key).  Persisted as a
human-readable JSON file next to databricks.yml so it can be committed to git
and shared across team members.

File location: <bundle_root>/dbcost_durations.json

Key format: "resource_type:resource_name:task_key"
  - "job:daily_etl:ingest_task"   (job task)
  - "pipeline:my_dlt:null"        (pipeline — no sub-task)
"""

from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional


CACHE_VERSION = 1
CACHE_FILENAME = "dbcost_durations.json"


@dataclass
class DurationEntry:
    """A single cached duration estimate."""

    duration_minutes: float
    source: str       # "breakdown" | "diff"
    updated_at: str   # ISO 8601


class DurationCache:
    """Persist per-task duration estimates to a JSON file next to databricks.yml.

    Usage::

        cache = DurationCache(bundle_root / "dbcost_durations.json")
        cache.set("job", "daily_etl", "ingest", 45.0, source="breakdown")
        cache.save()

        duration = cache.get("job", "daily_etl", "ingest")
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._entries: dict[str, DurationEntry] = {}
        if path.exists():
            self._load()

    # ── Key helpers ───────────────────────────────────────────────────────────

    @staticmethod
    def make_key(resource_type: str, resource_name: str, task_key: Optional[str]) -> str:
        """Encode (resource_type, resource_name, task_key) as a flat cache key."""
        tk = task_key if task_key is not None else "null"
        return f"{resource_type}:{resource_name}:{tk}"

    # ── Read ──────────────────────────────────────────────────────────────────

    def get(
        self,
        resource_type: str,
        resource_name: str,
        task_key: Optional[str],
    ) -> Optional[float]:
        """Return cached duration_minutes or None if absent."""
        entry = self._entries.get(self.make_key(resource_type, resource_name, task_key))
        return entry.duration_minutes if entry else None

    def get_all_for_resource(
        self,
        resource_type: str,
        resource_name: str,
    ) -> dict[Optional[str], float]:
        """Return all cached durations for a resource, keyed by task_key (None for pipelines)."""
        prefix = f"{resource_type}:{resource_name}:"
        result: dict[Optional[str], float] = {}
        for key, entry in self._entries.items():
            if key.startswith(prefix):
                task_part = key[len(prefix):]
                tk: Optional[str] = None if task_part == "null" else task_part
                result[tk] = entry.duration_minutes
        return result

    # ── Write ─────────────────────────────────────────────────────────────────

    def set(
        self,
        resource_type: str,
        resource_name: str,
        task_key: Optional[str],
        duration_minutes: float,
        source: str = "breakdown",
    ) -> None:
        """Add or update a cached duration."""
        key = self.make_key(resource_type, resource_name, task_key)
        self._entries[key] = DurationEntry(
            duration_minutes=duration_minutes,
            source=source,
            updated_at=datetime.now().isoformat(timespec="seconds"),
        )

    def delete_resource(self, resource_type: str, resource_name: str) -> int:
        """Remove all entries for a resource (all tasks). Returns count removed."""
        prefix = f"{resource_type}:{resource_name}:"
        to_remove = [k for k in self._entries if k.startswith(prefix)]
        for k in to_remove:
            del self._entries[k]
        return len(to_remove)

    # ── Persistence ───────────────────────────────────────────────────────────

    def save(self) -> None:
        """Write the cache to disk."""
        payload = {
            "version": CACHE_VERSION,
            "entries": {k: asdict(v) for k, v in self._entries.items()},
        }
        self._path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _load(self) -> None:
        """Load from disk. Silent on corrupt/missing file — starts fresh."""
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        for key, val in raw.get("entries", {}).items():
            try:
                self._entries[key] = DurationEntry(
                    duration_minutes=float(val["duration_minutes"]),
                    source=val.get("source", "unknown"),
                    updated_at=val.get("updated_at", ""),
                )
            except (KeyError, ValueError, TypeError):
                continue  # skip malformed entries individually
