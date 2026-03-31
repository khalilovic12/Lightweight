"""Read and write the cost state file (dbcost_state.json)."""

from pathlib import Path
from typing import Optional

from dbcost.domain.state import CostState


def load_state(path: Path) -> Optional[CostState]:
    """Return the parsed CostState, or None if the file does not exist."""
    if not path.exists():
        return None
    return CostState.model_validate_json(path.read_text())


def write_state(state: CostState, path: Path) -> None:
    """Serialize and write the CostState to the given path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(state.model_dump_json(indent=2))
