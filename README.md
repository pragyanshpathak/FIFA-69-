# Football Career & Manager Simulator

A terminal-based Python football simulation featuring **Player Career Mode** (including LAN multiplayer) and **Manager Career Mode 3.0** with real club squads, date-based season calendars, transfers, youth academies, contracts, and stadium management.

## Features

- **Player Career Mode (`src/prag_game/football.py`)**:
  - Create players across global clubs and positions (`Forward`, `Midfielder`, `Defender`).
  - Simulate seasons with training focuses, injuries, transfers, trophies, drama/fan events, and AI rivals.
  - Head-to-head showdowns and LAN multiplayer (`src/prag_game/net/`).
- **Manager Career Mode 3.0 (`src/prag_game/manager_mode_career_3.py`)**:
  - Manage real clubs across leagues powered by `data/real_squads.json` and `src/prag_game/squad_data.py`.
  - Date-based calendar with League, Domestic Cup, and UEFA Champions League competitions.
  - Squad tactics & formations, transfer market & AI transfers, contract management, youth academy & scouting, and ASCII stadium upgrades (`stadiums.py`, `stadium_components.py`).
  - Save/load career progress to `~/Documents/FootballGameSaves` (overridable via `PRAG_GAME_SAVE_DIR`).

## Requirements

- **Python 3.10+** (`.python-version` targets Python 3.13)
- **[uv](https://docs.astral.sh/uv/)** for reproducible environment and dependency management (`textual>=8.2.0,<9.0.0`)

## Getting Started

Sync the project environment:

```bash
uv sync
```

Run the Textual UI launcher (Player Career Mode, Quick Match, and Manager Career Mode 3.0):

```bash
uv run prag-game
# or directly:
uv run prag-tui
# or via script:
uv run python scripts/run_tui.py
```

Run the classic text CLI instead:

```bash
uv run prag-game --cli
# or Manager Mode CLI directly:
uv run python -m prag_game.manager_mode_career_3
```

### LAN Multiplayer

On the host machine:
```bash
uv run prag-host
# or:
uv run python scripts/host_lan.py
```

On the joining machine (same local network):
```bash
uv run prag-join
# or:
uv run python scripts/join_lan.py
```

## Project Structure

| Path | Description |
| --- | --- |
| `src/prag_game/` | Main installable Python package (`football.py`, `manager_mode_career_3.py`, `squad_data.py`, `safe_io.py`, `paths.py`, `stadiums.py`, `stadium_components.py`, `career_calendar.py`, `colors.py`, `real_squads.py`) |
| `src/prag_game/tui/` | Textual terminal UI (`app.py`, `player_career.py`, `manager_career.py`, `helpers.py`, `styles.tcss`) |
| `src/prag_game/net/` | LAN multiplayer protocol & entrypoints (`protocol.py`, `host.py`, `join.py`) |
| `data/` | Club & player squad database (`real_squads.json`) |
| `assets/` | Game logo and icon assets |
| `scripts/` | Convenience runner scripts (`run_tui.py`, `host_lan.py`, `join_lan.py`, `legacy/`) |
| `tests/` | Automated unit, security, multiplayer, and Textual Pilot tests |

## Running Tests

```bash
uv run python -B -m unittest discover -s tests -v
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for branch and Pull Request guidelines.
