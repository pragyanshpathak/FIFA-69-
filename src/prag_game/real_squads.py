"""Backward-compatible loader for squad data stored in data/real_squads.json."""

from prag_game.squad_data import SQUADS_JSON_PATH, load_real_squads

real_squads = load_real_squads()

__all__ = ["SQUADS_JSON_PATH", "load_real_squads", "real_squads"]
