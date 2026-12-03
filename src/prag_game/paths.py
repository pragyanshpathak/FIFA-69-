"""Canonical project path resolution independent of current working directory."""

from __future__ import annotations

from pathlib import Path


def _find_project_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "data" / "real_squads.json").is_file() or (parent / "pyproject.toml").is_file():
            return parent
    return here.parents[2]


PROJECT_ROOT = _find_project_root()
DATA_DIR = PROJECT_ROOT / "data"
ASSETS_DIR = PROJECT_ROOT / "assets"
SQUADS_JSON_PATH = DATA_DIR / "real_squads.json"

__all__ = ["ASSETS_DIR", "DATA_DIR", "PROJECT_ROOT", "SQUADS_JSON_PATH"]
