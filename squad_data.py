"""Loader for canonical club and player squad data stored in data/real_squads.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SQUADS_JSON_PATH = Path(__file__).resolve().parent / "data" / "real_squads.json"


def load_real_squads(path: Path | None = None) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Load club and player squad data as a fresh nested dictionary from JSON."""
    target = Path(path) if path is not None else SQUADS_JSON_PATH
    with target.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Expected top-level dict in squad data file: {target}")
    return data


__all__ = ["SQUADS_JSON_PATH", "load_real_squads"]
