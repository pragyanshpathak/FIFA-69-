"""Textual screens for Manager Career Mode 3.0."""

from __future__ import annotations

import datetime as dt
import random
from typing import Any

from rich.markup import escape as escape_markup
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    RichLog,
    Select,
    Static,
    TabbedContent,
    TabPane,
)

from prag_game import manager_mode_career_3 as mm
from prag_game import safe_io
from prag_game import stadiums as st
from prag_game.tui import helpers


def _select_value(val: Any, default: str) -> str:
    """Return string value from a Select widget, guarding against Textual's Select.NULL sentinel."""
    return str(val) if val is not Select.NULL and val else default


class ManagerSetupScreen(Screen):
    """Select country/league/club for a new career or load an existing save."""

    BINDINGS = [("escape", "go_back", "Back")]

    def __init__(self) -> None:
        super().__init__()
        self._saves: list[dict[str, Any]] = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with TabbedContent():
            with TabPane("New Manager Career", id="mm-new-tab"):
                with VerticalScroll():
                    with Vertical(classes="panel"):
                        yield Label("START NEW MANAGER CAREER 3.0", classes="panel-title")
                        yield Label("Country:")
                        yield Select([], id="mm-country")
                        yield Label("League:")
                        yield Select([], id="mm-league")
                        yield Label("Club:")
                        yield Select([], id="mm-club")
                        yield Static("", id="mm-club-preview", classes="stat-banner")
                        with Horizontal(classes="toolbar"):
                            yield Button("Start Career", variant="success", id="mm-start-btn")
                            yield Button("Back", id="mm-back-btn")
            with TabPane("Load Saved Career", id="mm-load-tab"):
                with Vertical(classes="panel"):
                    yield Label("SAVED CAREERS (~/Documents/FootballGameSaves)", classes="panel-title")
                    yield DataTable(id="mm-saves-table")
                    yield Static("", id="mm-load-status", classes="error-text")
                    with Horizontal(classes="toolbar"):
                        yield Button("Load Selected", variant="primary", id="mm-load-btn")
                        yield Button("Refresh", id="mm-refresh-btn")
                        yield Button("Back", id="mm-load-back-btn")
        yield Footer()

    def on_mount(self) -> None:
        helpers.reset_manager_world()
        countries = helpers.get_available_countries()
        country_sel = self.query_one("#mm-country", Select)
        country_sel.set_options([(c, c) for c in countries])
        if countries:
            default_country = "England" if "England" in countries else countries[0]
            country_sel.value = default_country
            self._populate_leagues(default_country)
        self._refresh_saves()

    def _populate_leagues(self, country: str) -> None:
        leagues = helpers.get_leagues_for_country(country)
        league_sel = self.query_one("#mm-league", Select)
        league_sel.set_options([(lg, lg) for lg in leagues])
        if leagues:
            league_sel.value = leagues[0]
            self._populate_clubs(leagues[0])

    def _populate_clubs(self, league: str) -> None:
        clubs = list(mm.real_squads.get(league, {}).keys())
        club_sel = self.query_one("#mm-club", Select)
        club_sel.set_options([(c, c) for c in clubs])
        if clubs:
            club_sel.value = clubs[0]
            self._update_club_preview(league, clubs[0])

    def _update_club_preview(self, league: str, club: str) -> None:
        squad = mm.real_squads.get(league, {}).get(club, [])
        avg_ovr = sum(p.get("rating", 65) for p in squad) / max(1, len(squad))
        budget = helpers.get_starting_budget(league, club)
        self.query_one("#mm-club-preview", Static).update(
            f"[bold cyan]{escape_markup(str(club))}[/] ({escape_markup(str(league))})\n"
            f"Squad Size: [bold]{len(squad)}[/]  |  Average OVR: [bold yellow]{avg_ovr:.1f}[/]  |  "
            f"Starting Budget: [bold green]${budget}M[/]"
        )

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.value is Select.NULL:
            return
        sid = event.select.id
        if sid == "mm-country":
            self._populate_leagues(str(event.value))
        elif sid == "mm-league":
            self._populate_clubs(str(event.value))
        elif sid == "mm-club":
            lg = self.query_one("#mm-league", Select).value
            if lg is not Select.NULL:
                self._update_club_preview(str(lg), str(event.value))

    def _refresh_saves(self) -> None:
        table = self.query_one("#mm-saves-table", DataTable)
        table.clear(columns=True)
        table.cursor_type = "row"
        table.add_columns("File", "Club", "League", "Budget ($M)", "Timestamp", "Note")
        self._saves = helpers.list_manager_saves()
        for item in self._saves:
            table.add_row(
                item["filename"],
                str(item["club"]),
                str(item["league"]),
                str(item["budget"]),
                str(item["timestamp"]),
                str(item["note"]),
                key=item["filename"],
            )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid in ("mm-back-btn", "mm-load-back-btn"):
            self.action_go_back()
        elif bid == "mm-refresh-btn":
            self._refresh_saves()
        elif bid == "mm-start-btn":
            lg = self.query_one("#mm-league", Select).value
            club = self.query_one("#mm-club", Select).value
            if lg is Select.NULL or club is Select.NULL:
                return
            career_data = helpers.create_new_manager_career(str(lg), str(club))
            self.app.push_screen(ManagerDashboardScreen(career_data))
        elif bid == "mm-load-btn":
            table = self.query_one("#mm-saves-table", DataTable)
            status = self.query_one("#mm-load-status", Static)
            if not self._saves:
                status.update("No saved career files found.")
                return
            idx = table.cursor_row
            if idx < 0 or idx >= len(self._saves):
                status.update("Select a save row first.")
                return
            fname = self._saves[idx]["filename"]
            try:
                career_data = helpers.load_manager_save_file(fname)
            except Exception as exc:
                status.update(escape_markup(f"Failed to load {fname}: {exc}"))
                return
            self.app.push_screen(ManagerDashboardScreen(career_data))

    def action_go_back(self) -> None:
        self.app.pop_screen()


class MatchReportModal(ModalScreen[None]):
    """Displays detailed match commentary and stats."""

    BINDINGS = [("escape", "close", "Close")]

    def __init__(self, title: str, lines: list[str]) -> None:
        super().__init__()
        self.title_text = title
        self.lines = lines

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-overlay"):
            with Vertical(classes="modal-dialog"):
                yield Label(escape_markup(str(self.title_text)), classes="modal-title")
                yield RichLog(id="mr-log", markup=False)
                yield Button("Continue", variant="success", id="mr-close")

    def on_mount(self) -> None:
        log = self.query_one("#mr-log", RichLog)
        for line in self.lines:
            log.write(line)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


class BuyPlayerModal(ModalScreen[tuple[float, int, int] | None]):
    """Negotiate transfer fee and contract terms for a target player."""

    def __init__(self, target: dict[str, Any], budget: float) -> None:
        super().__init__()
        self.target = target
        self.budget = budget

    def compose(self) -> ComposeResult:
        val_m = round(self.target["value"] / 1_000_000, 2)
        exp_wage = mm.estimate_weekly_wage(self.target)
        with Vertical(classes="modal-overlay"):
            with Vertical(classes="modal-dialog"):
                yield Label(
                    escape_markup(f"SIGN {self.target['name']} ({self.target['position']})"),
                    classes="modal-title",
                )
                yield Static(
                    f"Club: [cyan]{escape_markup(str(self.target['team']))}[/]  |  OVR: [bold]{self.target['rating']}[/]  |  "
                    f"POT: [bold]{self.target['potential']}[/]  |  Club Budget: [green]${self.budget:.2f}M[/]\n"
                    f"Asking Value: [yellow]${val_m:.2f}M[/]  |  Expected Wage: [yellow]${exp_wage:,}/wk[/]"
                )
                yield Label("Transfer Offer ($ Millions):")
                yield Input(value=f"{val_m:.2f}", id="bp-fee")
                yield Label("Contract Years (1-5):")
                yield Input(value="3", id="bp-years")
                yield Label("Weekly Wage ($):")
                yield Input(value=str(exp_wage), id="bp-wage")
                yield Static("", id="bp-err", classes="error-text")
                with Horizontal(classes="toolbar"):
                    yield Button("Submit Offer", variant="success", id="bp-submit")
                    yield Button("Cancel", id="bp-cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "bp-cancel":
            self.dismiss(None)
            return
        try:
            fee = float(self.query_one("#bp-fee", Input).value.strip())
            years = int(self.query_one("#bp-years", Input).value.strip())
            wage = int(float(self.query_one("#bp-wage", Input).value.strip()))
            if fee <= 0 or not 1 <= years <= 5 or wage <= 0:
                raise ValueError
        except ValueError:
            self.query_one("#bp-err", Static).update("Enter valid positive fee, 1-5 years, and positive wage.")
            return
        self.dismiss((fee, years, wage))


class RenewContractModal(ModalScreen[tuple[int, int] | None]):
    """Renew an existing squad player's contract."""

    def __init__(self, player: dict[str, Any]) -> None:
        super().__init__()
        self.player = player

    def compose(self) -> ComposeResult:
        cur_wage = int(self.player.get("weekly_wage", mm.estimate_weekly_wage(self.player)))
        exp_wage = mm.estimate_weekly_wage(self.player)
        with Vertical(classes="modal-overlay"):
            with Vertical(classes="modal-dialog"):
                yield Label(escape_markup(f"RENEW CONTRACT — {self.player.get('name')}"), classes="modal-title")
                yield Static(
                    f"OVR: {self.player.get('rating')} | Age: {self.player.get('age')} | "
                    f"Years left: {self.player.get('contract_years', 1)} | "
                    f"Current: ${cur_wage:,}/wk (Expected ~${exp_wage:,}/wk)"
                )
                yield Label("New Contract Length (1-5 seasons):")
                yield Input(value="3", id="rc-years")
                yield Label("New Weekly Wage ($):")
                yield Input(value=str(max(cur_wage, exp_wage)), id="rc-wage")
                yield Static("", id="rc-err", classes="error-text")
                with Horizontal(classes="toolbar"):
                    yield Button("Offer Renewal", variant="success", id="rc-submit")
                    yield Button("Cancel", id="rc-cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "rc-cancel":
            self.dismiss(None)
            return
        try:
            years = int(self.query_one("#rc-years", Input).value.strip())
            wage = int(float(self.query_one("#rc-wage", Input).value.strip()))
            if not 1 <= years <= 5 or wage <= 0:
                raise ValueError
        except ValueError:
            self.query_one("#rc-err", Static).update("Enter 1-5 seasons and a positive weekly wage.")
            return
        self.dismiss((years, wage))


class SaveCareerModal(ModalScreen[tuple[str, str] | None]):
    """Prompt for save filename and optional note."""

    def __init__(self, default_name: str) -> None:
        super().__init__()
        self.default_name = default_name

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-overlay"):
            with Vertical(classes="modal-dialog"):
                yield Label("SAVE MANAGER CAREER", classes="modal-title")
                yield Label("Save File Name:")
                yield Input(value=self.default_name, id="sc-name")
                yield Label("Note (optional):")
                yield Input(placeholder="e.g., Mid-season push", id="sc-note")
                with Horizontal(classes="toolbar"):
                    yield Button("Save", variant="success", id="sc-save")
                    yield Button("Cancel", id="sc-cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "sc-cancel":
            self.dismiss(None)
            return
        name = self.query_one("#sc-name", Input).value.strip() or self.default_name
        note = self.query_one("#sc-note", Input).value.strip()
        self.dismiss((name, note))


class ManagerDashboardScreen(Screen):
    """Main interactive Manager Career 3.0 dashboard."""

    BINDINGS = [
        ("escape", "go_back", "Exit Career"),
        ("a", "advance_day", "Advance 1 Day"),
        ("s", "open_save", "Save"),
    ]

    def __init__(self, career_data: dict[str, Any]) -> None:
        super().__init__()
        self.career_data = career_data
        self._transfer_pool: list[dict[str, Any]] = []
        self._filtered_pool: list[dict[str, Any]] = []
        self._contract_order: list[dict[str, Any]] = []

    @property
    def managed_team(self) -> str:
        return self.career_data["managed_team"]

    @property
    def league(self) -> str:
        return self.career_data["league"]

    @property
    def budget(self) -> float:
        return float(self.career_data["budget"])

    @budget.setter
    def budget(self, val: float) -> None:
        self.career_data["budget"] = round(float(val), 2)

    @property
    def formation(self) -> str:
        return self.career_data.get("formation", "4-3-3")

    @formation.setter
    def formation(self, val: str) -> None:
        self.career_data["formation"] = val

    @property
    def state(self) -> dict[str, Any]:
        return self.career_data["career_state"]

    @property
    def squad(self) -> list[dict[str, Any]]:
        return mm.real_squads[self.league][self.managed_team]

    @squad.setter
    def squad(self, new_squad: list[dict[str, Any]]) -> None:
        mm.real_squads[self.league][self.managed_team] = new_squad

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static("", id="md-header-banner", classes="stat-banner")
        with Horizontal(classes="toolbar"):
            yield Button("Advance 1 Day", variant="primary", id="btn-adv-day")
            yield Button("Advance to Next Match", variant="primary", id="btn-adv-next")
            yield Button("Play Today (Detailed)", variant="success", id="btn-play-detail")
            yield Button("Quick Sim Today", variant="warning", id="btn-play-quick")
            yield Button("Save Career", variant="default", id="btn-save")
            yield Button("Exit Career", variant="error", id="btn-exit")

        with TabbedContent(id="md-tabs"):
            with TabPane("Calendar & Feed", id="tab-calendar"):
                with Horizontal(classes="row"):
                    yield Static("", id="cal-month-grid", classes="panel col")
                    yield RichLog(id="cal-feed", markup=True, classes="col")
                yield DataTable(id="cal-fixtures-table")

            with TabPane("League & Cups", id="tab-standings"):
                with Horizontal(classes="toolbar"):
                    yield Select(
                        [
                            ("League Table", "league"),
                            ("UEFA Champions League Table", "ucl_table"),
                            ("UEFA Champions League Fixtures", "ucl_fixtures"),
                            ("Domestic Cup Fixtures", "cup_fixtures"),
                        ],
                        value="league",
                        id="standings-comp-select",
                        allow_blank=False,
                    )
                yield DataTable(id="standings-table")

            with TabPane("Squad & Tactics", id="tab-squad"):
                with Horizontal(classes="toolbar"):
                    selected_formation = self.formation if self.formation in mm.FORMATIONS else mm.FORMATIONS[0]
                    if selected_formation != self.formation:
                        self.formation = selected_formation
                    yield Select(
                        [(f, f) for f in mm.FORMATIONS],
                        value=selected_formation,
                        id="sq-formation-select",
                        allow_blank=False,
                    )
                    yield Button("Auto-Pick Best XI", variant="primary", id="btn-auto-xi")
                with Horizontal(classes="toolbar"):
                    yield Select([], id="sq-out-select", prompt="Starting XI OUT")
                    yield Select([], id="sq-in-select", prompt="Bench IN")
                    yield Button("Swap Players", variant="success", id="btn-swap-xi")
                yield DataTable(id="sq-table")

            with TabPane("Transfers", id="tab-transfers"):
                with Horizontal(classes="toolbar"):
                    yield Input(placeholder="Filter by player or club...", id="tr-search")
                    yield Select(
                        [(pos, pos) for pos in ("ALL", "GK", "CB", "LB", "RB", "CDM", "CM", "CAM", "LW", "RW", "ST")],
                        value="ALL",
                        id="tr-pos-filter",
                        allow_blank=False,
                    )
                    yield Button("Buy Selected", variant="success", id="btn-buy-player")
                with Horizontal(classes="toolbar"):
                    yield Select([], id="tr-sell-select", prompt="Select player from your squad to sell")
                    yield Button("Sell Selected Player", variant="warning", id="btn-sell-player")
                yield DataTable(id="tr-table")

            with TabPane("Youth & Scouts", id="tab-youth"):
                yield Static("", id="ya-summary", classes="panel")
                with Horizontal(classes="toolbar"):
                    yield Button("Generate Youth Intake", variant="success", id="btn-ya-intake")
                    yield Button("Upgrade Academy", variant="warning", id="btn-ya-upgrade")
                    yield Button("Promote Selected", variant="primary", id="btn-ya-promote")
                    yield Button("Release Selected", variant="error", id="btn-ya-release")
                yield DataTable(id="ya-prospects-table")
                with Horizontal(classes="toolbar"):
                    yield Input(placeholder="New scout name...", id="sc-hire-name")
                    yield Button("Hire Scout ($3-7M)", variant="success", id="btn-sc-hire")
                    yield Select([(r, r) for r in mm.scouting_regions], value=mm.scouting_regions[0], id="sc-region", allow_blank=False)
                    yield Button("Assign Scout", variant="primary", id="btn-sc-assign")
                    yield Button("Advance Scouting Week", variant="warning", id="btn-sc-week")
                    yield Button("Release Scout", variant="error", id="btn-sc-fire")
                yield DataTable(id="sc-table")

            with TabPane("Contracts", id="tab-contracts"):
                yield Static("", id="ct-summary", classes="panel")
                with Horizontal(classes="toolbar"):
                    yield Button("Renew Selected Contract", variant="success", id="btn-ct-renew")
                yield DataTable(id="ct-table")

            with TabPane("Stadium", id="tab-stadium"):
                with Horizontal(classes="toolbar"):
                    yield Button("Upgrade Capacity", variant="success", id="st-up-cap")
                    yield Button("Pitch", id="st-up-pitch")
                    yield Button("Sound", id="st-up-sound")
                    yield Button("Screens", id="st-up-screens")
                    yield Button("VIP Boxes", id="st-up-vip")
                    yield Button("Lighting", id="st-up-light")
                    yield Button("Roof", id="st-up-roof")
                with Horizontal(classes="toolbar"):
                    yield Input(placeholder="New stadium name...", id="st-rename-input")
                    yield Button("Rename Stadium", variant="primary", id="st-rename-btn")
                    yield Select([(s, s) for s in st.stand_shapes], value=st.stand_shapes[0], id="st-shape-select", allow_blank=False)
                    yield Button("Set Stand Shape", variant="primary", id="st-shape-btn")
                    yield Button("Upgrade Component", variant="warning", id="st-up-comp")
                with VerticalScroll():
                    yield Static("", id="st-visual", classes="panel")
                    yield DataTable(id="st-comp-table")

            with TabPane("World Teams", id="tab-world"):
                with Horizontal(classes="toolbar"):
                    world_leagues = list(mm.real_squads.keys())
                    selected_world_league = self.league if self.league in mm.real_squads else (world_leagues[0] if world_leagues else Select.NULL)
                    yield Select(
                        [(lg, lg) for lg in world_leagues],
                        value=selected_world_league,
                        id="wt-league",
                        allow_blank=not bool(world_leagues),
                    )
                    yield Select([], id="wt-club")
                yield Static("", id="wt-summary", classes="panel")
                yield DataTable(id="wt-table")
        yield Footer()

    def on_mount(self) -> None:
        self._transfer_pool = helpers.build_transfer_market_pool(self.managed_team)
        self._filtered_pool = self._transfer_pool
        self._populate_world_clubs(self.league)
        self._refresh_all()
        self.query_one("#cal-feed", RichLog).write(
            f"[bold green]Welcome to {escape_markup(str(self.managed_team))}![/] "
            f"Season {escape_markup(str(self.state['season_label']))} begins."
        )

    def _refresh_all(self) -> None:
        self._refresh_header()
        self._refresh_calendar()
        self._refresh_standings()
        self._refresh_squad()
        self._refresh_transfers()
        self._refresh_youth_and_scouts()
        self._refresh_contracts()
        self._refresh_stadium()
        self._refresh_world_squad()

    def _refresh_header(self) -> None:
        nxt = mm._career_next_fixture(self.state)
        nxt_txt = (
            f"{nxt['date']} — {nxt['competition']}: {nxt['home']} vs {nxt['away']}"
            if nxt
            else "No remaining fixtures"
        )
        self.query_one("#md-header-banner", Static).update(
            f"[bold green]{escape_markup(str(self.managed_team))}[/] ({escape_markup(str(self.league))})  |  "
            f"Season [yellow]{escape_markup(str(self.state['season_label']))}[/]  |  Date: [bold cyan]{escape_markup(str(self.state['current_date']))}[/]  |  "
            f"Budget: [bold green]${self.budget:,.2f}M[/]  |  Formation: [bold]{escape_markup(str(self.formation))}[/]\n"
            f"Next Match: {escape_markup(nxt_txt)}"
        )

    def _refresh_calendar(self) -> None:
        cur = dt.date.fromisoformat(self.state["current_date"])
        first = dt.date(cur.year, cur.month, 1)
        next_m = dt.date(cur.year + (cur.month == 12), 1 if cur.month == 12 else cur.month + 1, 1)
        days = (next_m - first).days
        lines = [f"[bold yellow]{first.strftime('%B %Y')}[/] (Today: {cur.day:02d})", "Mo   Tu   We   Th   Fr   Sa   Su"]
        cells = ["    "] * first.weekday()
        for d in range(1, days + 1):
            iso = dt.date(cur.year, cur.month, d).isoformat()
            has_match = any(f["date"] == iso for f in self.state["fixtures"])
            has_ours = any(f["date"] == iso and self.managed_team in (f["home"], f["away"]) for f in self.state["fixtures"])
            if d == cur.day:
                cells.append(f"[bold green][{d:02d}][/]")
            elif has_ours:
                cells.append(f"[bold yellow]{d:02d}* [/]")
            elif has_match:
                cells.append(f"{d:02d}. ")
            else:
                cells.append(f"{d:02d}  ")
        while len(cells) % 7:
            cells.append("    ")
        for i in range(0, len(cells), 7):
            lines.append("".join(cells[i : i + 7]))
        lines.append("\n[bold yellow]DD*[/] = Your match   |   DD. = League/Cup match")
        self.query_one("#cal-month-grid", Static).update("\n".join(lines))

        table = self.query_one("#cal-fixtures-table", DataTable)
        table.clear(columns=True)
        table.add_columns("Date", "Competition", "Round", "Home", "Score", "Away", "Status")
        managed_fixtures = sorted(
            [f for f in self.state["fixtures"] if self.managed_team in (f["home"], f["away"])],
            key=lambda f: f["date"],
        )
        for f in managed_fixtures:
            score = f"{f['home_goals']} - {f['away_goals']}" if f["status"] == "played" else "vs"
            table.add_row(
                f["date"],
                f["competition"],
                str(f.get("round", "-")),
                f["home"],
                score,
                f["away"],
                f["status"].upper(),
            )

    def _refresh_standings(self) -> None:
        mode = _select_value(self.query_one("#standings-comp-select", Select).value, "league")
        table = self.query_one("#standings-table", DataTable)
        table.clear(columns=True)
        if mode in ("league", "ucl_table"):
            src = self.state["table"] if mode == "league" else self.state.get("ucl_table", {})
            table.add_columns("Pos", "Club", "P", "W", "D", "L", "GF", "GA", "GD", "Pts", "Form")
            for pos, club, s in helpers.get_ordered_standings(src):
                gd = s["GF"] - s["GA"]
                label = f"> {club}" if club == self.managed_team else club
                table.add_row(
                    str(pos), label, str(s["P"]), str(s["W"]), str(s["D"]), str(s["L"]),
                    str(s["GF"]), str(s["GA"]), f"{gd:+d}", str(s["Pts"]), "".join(s.get("form", [])),
                )
        else:
            comp = "UEFA Champions League" if mode == "ucl_fixtures" else "Domestic Cup"
            table.add_columns("Date", "Round", "Home", "Score", "Away", "Status")
            fixtures = [f for f in self.state["fixtures"] if f["competition"] == comp]
            for f in sorted(fixtures, key=lambda x: (x["date"], str(x.get("round", "")))):
                score = f"{f['home_goals']} - {f['away_goals']}" if f["status"] == "played" else "vs"
                table.add_row(f["date"], str(f.get("round", "-")), f["home"], score, f["away"], f["status"].upper())

    def _refresh_squad(self) -> None:
        squad = self.squad
        if not any("is_starting" in p for p in squad):
            mm.initialize_formation(squad, self.formation, user_control=False)
        table = self.query_one("#sq-table", DataTable)
        table.clear(columns=True)
        table.add_columns("Role", "Slot", "Name", "Pos", "Age", "OVR", "POT", "Wage ($/wk)", "Contract")
        sorted_sq = sorted(squad, key=lambda p: (not p.get("is_starting", False), -p.get("rating", 0)))
        starters = []
        bench = []
        for p in sorted_sq:
            is_xi = bool(p.get("is_starting", False))
            if is_xi:
                starters.append((f"{p['name']} ({p.get('formation_position') or p['position']}, {p['rating']})", p["name"]))
            else:
                bench.append((f"{p['name']} ({p['position']}, {p['rating']})", p["name"]))
            table.add_row(
                "XI" if is_xi else "Bench",
                str(p.get("formation_position") or "-"),
                p["name"],
                p["position"],
                str(p.get("age", "-")),
                str(p.get("rating", "-")),
                str(p.get("potential", "-")),
                f"${p.get('weekly_wage', 0):,}",
                f"{p.get('contract_years', 1)}y",
            )
        self.query_one("#sq-out-select", Select).set_options(starters)
        self.query_one("#sq-in-select", Select).set_options(bench)

    def _refresh_transfers(self) -> None:
        query = self.query_one("#tr-search", Input).value.strip().lower()
        pos_filter = _select_value(self.query_one("#tr-pos-filter", Select).value, "ALL")
        self._filtered_pool = [
            p for p in self._transfer_pool
            if (pos_filter == "ALL" or p["position"] == pos_filter)
            and (not query or query in p["name"].lower() or query in p["team"].lower())
        ]
        table = self.query_one("#tr-table", DataTable)
        table.clear(columns=True)
        table.cursor_type = "row"
        table.add_columns("Name", "Pos", "Age", "OVR", "POT", "Value", "Club", "League")
        for idx, p in enumerate(self._filtered_pool[:150]):
            table.add_row(
                p["name"],
                p["position"],
                str(p["age"]),
                str(p["rating"]),
                str(p["potential"]),
                f"${p['value']/1e6:.2f}M",
                p["team"],
                p["league"],
                key=f"{idx}",
            )
        sell_opts = [(f"{p['name']} ({p['position']}, OVR {p['rating']})", p["name"]) for p in self.squad]
        self.query_one("#tr-sell-select", Select).set_options(sell_opts)

    def _refresh_youth_and_scouts(self) -> None:
        academy = mm._get_youth_academy(self.managed_team, self.league)
        players = academy["players"]
        self.query_one("#ya-summary", Static).update(
            f"[bold cyan]Youth Academy[/]  |  Level: [bold yellow]{academy['rating']}/5[/]  |  "
            f"Academy Fund: ${academy['budget']}M  |  Prospects: {len(players)}"
        )
        ptable = self.query_one("#ya-prospects-table", DataTable)
        ptable.clear(columns=True)
        ptable.cursor_type = "row"
        ptable.add_columns("Name", "Pos", "Age", "OVR", "POT", "Nationality")
        for p in players:
            ptable.add_row(
                p.get("name", "Unknown"),
                p.get("position", "?"),
                str(p.get("age", "?")),
                str(p.get("rating", "?")),
                str(p.get("potential", "?")),
                p.get("nationality", "-"),
            )

        scouts = mm._get_team_scouts(self.managed_team, self.league)
        stable = self.query_one("#sc-table", DataTable)
        stable.clear(columns=True)
        stable.cursor_type = "row"
        stable.add_columns("Scout", "Rating", "Experience", "Assignment", "Weeks Left")
        for s in scouts:
            stable.add_row(
                s.get("name", "Scout"),
                f"{s.get('rating', 1)}★",
                f"{s.get('experience', 1)} yrs",
                str(s.get("assignment") or "Available"),
                str(s.get("weeks_left", 0)),
            )

    def _refresh_contracts(self) -> None:
        for p in self.squad:
            mm.migrate_player_contract(p, self.managed_team)
        self._contract_order = sorted(
            self.squad, key=lambda p: (p.get("contract_years", 0), -p.get("rating", 0), p.get("name", ""))
        )
        total_wage = sum(float(p.get("weekly_wage", 0)) for p in self.squad)
        expiring = sum(1 for p in self.squad if int(p.get("contract_years", 0)) <= 1)
        self.query_one("#ct-summary", Static).update(
            f"Squad Size: [bold]{len(self.squad)}[/]  |  Weekly Wage Bill: [yellow]${total_wage:,.0f}[/]  |  "
            f"Expiring <= 1 season: [bold red]{expiring}[/]"
        )
        table = self.query_one("#ct-table", DataTable)
        table.clear(columns=True)
        table.cursor_type = "row"
        table.add_columns("Player", "Pos", "OVR", "Age", "Years Left", "Weekly Wage")
        for p in self._contract_order:
            yrs = int(p.get("contract_years", 0))
            table.add_row(
                p.get("name", "Unknown"),
                p.get("position", "-"),
                str(p.get("rating", 0)),
                str(p.get("age", 0)),
                "EXPIRING" if yrs <= 1 else f"{yrs} season(s)",
                f"${p.get('weekly_wage', 0):,.0f}",
            )

    def _refresh_stadium(self) -> None:
        self.query_one("#st-visual", Static).update(escape_markup(helpers.capture_stadium_visual(self.managed_team)))
        comps = helpers.ensure_stadium_components(self.managed_team)
        ctable = self.query_one("#st-comp-table", DataTable)
        ctable.clear(columns=True)
        ctable.cursor_type = "row"
        ctable.add_columns("Component", "Details")
        for c in comps:
            ctable.add_row(c.name, c.display())

    def _populate_world_clubs(self, league: str) -> None:
        clubs = list(mm.real_squads.get(league, {}).keys())
        sel = self.query_one("#wt-club", Select)
        sel.set_options([(c, c) for c in clubs])
        if clubs:
            sel.value = clubs[0]

    def _refresh_world_squad(self) -> None:
        lg = self.query_one("#wt-league", Select).value
        club = self.query_one("#wt-club", Select).value
        if lg is Select.NULL or club is Select.NULL:
            return
        squad = mm.real_squads.get(str(lg), {}).get(str(club), [])
        avg = sum(p.get("rating", 0) for p in squad) / max(1, len(squad))
        self.query_one("#wt-summary", Static).update(
            f"[bold cyan]{escape_markup(str(club))}[/] ({escape_markup(str(lg))})  |  Players: {len(squad)}  |  Avg OVR: [yellow]{avg:.1f}[/]"
        )
        table = self.query_one("#wt-table", DataTable)
        table.clear(columns=True)
        table.add_columns("Name", "Pos", "Age", "OVR", "POT")
        for p in sorted(squad, key=lambda x: -x.get("rating", 0)):
            table.add_row(p["name"], p["position"], str(p.get("age", "-")), str(p["rating"]), str(p.get("potential", "-")))

    def _todays_managed_fixtures(self) -> list[dict[str, Any]]:
        today = self.state["current_date"]
        return sorted(
            [
                f for f in self.state["fixtures"]
                if f["date"] <= today and f["status"] == "scheduled" and self.managed_team in (f["home"], f["away"])
            ],
            key=lambda f: f["date"],
        )

    def _check_season_end(self) -> None:
        updates = helpers.check_and_rollover_season(self.career_data)
        if updates:
            feed = self.query_one("#cal-feed", RichLog)
            feed.write("[bold yellow]=== SEASON COMPLETE ===[/]")
            for line in updates[:15]:
                feed.write(escape_markup(str(line)))
            self.notify("Season complete! Next season generated.", severity="information")
            self._refresh_all()

    def _advance_days(self, target_days: int) -> None:
        feed = self.query_one("#cal-feed", RichLog)
        if self._todays_managed_fixtures():
            self.notify("You have a match scheduled today! Play or simulate it first.", severity="warning")
            return
        for _ in range(max(1, target_days)):
            step = helpers.career_step_day(self.state)
            for res_line in step["ai_results"][:5]:
                feed.write(escape_markup(str(res_line)))
            if step["managed_fixtures"]:
                f = step["managed_fixtures"][0]
                home_esc = escape_markup(str(f["home"]))
                away_esc = escape_markup(str(f["away"]))
                comp_esc = escape_markup(str(f["competition"]))
                feed.write(f"[bold yellow]Matchday ({escape_markup(str(step['date']))}):[/] {home_esc} vs {away_esc} ({comp_esc})")
                self.notify(f"Matchday arrived: {home_esc} vs {away_esc}", severity="information")
                break
        self._refresh_header()
        self._refresh_calendar()
        self._refresh_standings()
        self._check_season_end()

    def _play_today(self, detailed: bool) -> None:
        todays = self._todays_managed_fixtures()
        if not todays:
            self.notify("No managed match scheduled on today's date.", severity="warning")
            return
        fixture = todays[0]
        res = helpers.career_resolve_fixture(self.state, fixture, detailed=detailed)
        # Ensure today's and any overdue AI fixtures also complete if any remained
        for f in list(self.state["fixtures"]):
            if f["date"] <= self.state["current_date"] and f["status"] == "scheduled" and self.managed_team not in (f["home"], f["away"]):
                mm._career_sim_fixture(self.state, f, detailed=False)
        if self.state["current_date"] not in self.state["processed_days"]:
            self.state["processed_days"].append(self.state["current_date"])
        feed = self.query_one("#cal-feed", RichLog)
        feed.write(
            f"[bold green]FT ({escape_markup(str(fixture['competition']))}):[/] "
            f"{escape_markup(str(fixture['home']))} {res['hg']} - {res['ag']} {escape_markup(str(fixture['away']))}"
        )
        if detailed and res["lines"]:
            self.app.push_screen(
                MatchReportModal(f"{fixture['home']} {res['hg']} - {res['ag']} {fixture['away']}", res["lines"])
            )
        self._refresh_header()
        self._refresh_calendar()
        self._refresh_standings()
        self._refresh_squad()
        self._check_season_end()

    def _upgrade_stadium(self, feature: str, mult: float, base_cost: int) -> None:
        stadium = st.get_or_create_stadium(self.managed_team)
        if feature == "capacity":
            if int(stadium["level"]) >= 5:
                self.notify("Stadium capacity is already maxed (Level 5)!", severity="warning")
                return
            cost = base_cost + int(stadium["level"]) * 8
            if self.budget < cost:
                self.notify(f"Need ${cost}M (budget ${self.budget:.2f}M).", severity="error")
                return
            stadium["level"] = int(stadium["level"]) + 1
            stadium["capacity"] = int(int(stadium["capacity"]) * mult)
        else:
            cur = int(stadium.get(feature, 1))
            if cur >= 5:
                self.notify(f"{feature.replace('_', ' ').title()} is already maxed!", severity="warning")
                return
            cost = base_cost + cur * 3
            if self.budget < cost:
                self.notify(f"Need ${cost}M (budget ${self.budget:.2f}M).", severity="error")
                return
            stadium[feature] = cur + 1
        self.budget -= cost
        self.notify(f"Upgraded {feature.replace('_', ' ')} for ${cost}M!", severity="information")
        self._refresh_header()
        self._refresh_stadium()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "tr-search":
            self._refresh_transfers()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.value is Select.NULL:
            return
        sid = event.select.id
        if sid == "standings-comp-select":
            self._refresh_standings()
        elif sid == "sq-formation-select":
            self.formation = str(event.value)
            mm.initialize_formation(self.squad, self.formation, user_control=False)
            self._refresh_header()
            self._refresh_squad()
        elif sid == "tr-pos-filter":
            self._refresh_transfers()
        elif sid == "wt-league":
            self._populate_world_clubs(str(event.value))
            self._refresh_world_squad()
        elif sid == "wt-club":
            self._refresh_world_squad()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "btn-adv-day":
            self._advance_days(1)
        elif bid == "btn-adv-next":
            nxt = mm._career_next_fixture(self.state)
            if not nxt:
                nxt = mm._career_next_any_fixture(self.state)
            if not nxt:
                self._check_season_end()
                self.notify("No upcoming fixtures remaining.", severity="warning")
                return
            gap = (dt.date.fromisoformat(nxt["date"]) - dt.date.fromisoformat(self.state["current_date"])).days
            if gap <= 0:
                if self._todays_managed_fixtures():
                    self._play_today(detailed=False)
                else:
                    for f in list(self.state["fixtures"]):
                        if f["date"] <= self.state["current_date"] and f["status"] == "scheduled" and self.managed_team not in (f["home"], f["away"]):
                            mm._career_sim_fixture(self.state, f, detailed=False)
                    self._refresh_header()
                    self._refresh_calendar()
                    self._refresh_standings()
                    self._check_season_end()
            else:
                self._advance_days(gap)
        elif bid == "btn-play-detail":
            self._play_today(detailed=True)
        elif bid == "btn-play-quick":
            self._play_today(detailed=False)
        elif bid == "btn-save":
            self.action_open_save()
        elif bid == "btn-exit":
            self.action_go_back()
        elif bid == "btn-auto-xi":
            mm.initialize_formation(self.squad, self.formation, user_control=False)
            self._refresh_squad()
            self.notify("Auto-picked best Starting XI.", severity="information")
        elif bid == "btn-swap-xi":
            out_name = self.query_one("#sq-out-select", Select).value
            in_name = self.query_one("#sq-in-select", Select).value
            if out_name is Select.NULL or in_name is Select.NULL:
                self.notify("Select both a Starting XI player and a Bench player.", severity="warning")
                return
            p_out = next((p for p in self.squad if p["name"] == out_name), None)
            p_in = next((p for p in self.squad if p["name"] == in_name), None)
            if p_out and p_in:
                p_in["formation_position"] = p_out.get("formation_position")
                p_out["formation_position"] = None
                p_in["is_starting"] = True
                p_out["is_starting"] = False
                self._refresh_squad()
                self.notify(escape_markup(f"Swapped {p_out['name']} <-> {p_in['name']}"), severity="information")
        elif bid == "btn-buy-player":
            table = self.query_one("#tr-table", DataTable)
            row_idx = table.cursor_row
            if row_idx < 0 or row_idx >= min(150, len(self._filtered_pool)):
                self.notify("Select a transfer target first.", severity="warning")
                return
            target = self._filtered_pool[row_idx]

            def _after_buy(result: tuple[float, int, int] | None) -> None:
                if not result:
                    return
                fee_m, years, wage = result
                ok, new_budget, msg = helpers.attempt_buy_player(
                    self.squad, self.budget, self.managed_team, target, fee_m, years, wage
                )
                self.budget = new_budget
                self.notify(escape_markup(msg), severity="information" if ok else "error")
                if ok:
                    self._transfer_pool = [p for p in self._transfer_pool if not (p["name"] == target["name"] and p["team"] == target["team"])]
                    self._refresh_header()
                    self._refresh_squad()
                    self._refresh_transfers()
                    self._refresh_contracts()

            self.app.push_screen(BuyPlayerModal(target, self.budget), _after_buy)
        elif bid == "btn-sell-player":
            pname = self.query_one("#tr-sell-select", Select).value
            if pname is Select.NULL:
                self.notify("Select a player to sell.", severity="warning")
                return
            ok, new_budget, msg = helpers.sell_squad_player(
                self.squad, self.budget, self.managed_team, self.league, str(pname)
            )
            self.budget = new_budget
            self.notify(escape_markup(msg), severity="information" if ok else "error")
            if ok:
                self._transfer_pool = helpers.build_transfer_market_pool(self.managed_team)
                self._refresh_all()
        elif bid == "btn-ya-intake":
            created = mm.generate_youth_players(self.managed_team, self.league)
            self.notify(f"{len(created)} youth prospect(s) added.", severity="information")
            self._refresh_youth_and_scouts()
        elif bid == "btn-ya-upgrade":
            academy = mm._get_youth_academy(self.managed_team, self.league)
            if academy["rating"] >= 5:
                self.notify("Academy already maxed (5/5).", severity="warning")
                return
            cost = 5 + academy["rating"] * 3
            if self.budget < cost:
                self.notify(f"Need ${cost}M to upgrade academy.", severity="error")
                return
            academy["rating"] += 1
            academy["budget"] += cost
            self.budget -= cost
            self.notify(f"Youth academy upgraded to Level {academy['rating']}!", severity="information")
            self._refresh_header()
            self._refresh_youth_and_scouts()
        elif bid in ("btn-ya-promote", "btn-ya-release"):
            academy = mm._get_youth_academy(self.managed_team, self.league)
            players = academy["players"]
            idx = self.query_one("#ya-prospects-table", DataTable).cursor_row
            if idx < 0 or idx >= len(players):
                self.notify("Select a youth prospect first.", severity="warning")
                return
            prospect = players.pop(idx)
            if bid == "btn-ya-promote":
                self.squad.append(prospect.copy())
                self.notify(escape_markup(f"Promoted {prospect['name']} to the first team!"), severity="information")
                self._refresh_squad()
                self._refresh_contracts()
            else:
                self.notify(escape_markup(f"Released {prospect['name']}."), severity="warning")
            self._refresh_youth_and_scouts()
        elif bid == "btn-sc-hire":
            scouts = mm._get_team_scouts(self.managed_team, self.league)
            if len(scouts) >= 5:
                self.notify("Maximum of 5 scouts reached.", severity="warning")
                return
            name = self.query_one("#sc-hire-name", Input).value.strip()
            if not name:
                self.notify("Enter a scout name.", severity="warning")
                return
            cost = random.randint(3, 7)
            if self.budget < cost:
                self.notify(f"Need ${cost}M to hire scout.", severity="error")
                return
            rating = random.randint(2, 5)
            scouts.append({"name": name, "rating": rating, "experience": random.randint(1, 10), "assignment": None, "weeks_left": 0})
            self.budget -= cost
            self.query_one("#sc-hire-name", Input).value = ""
            self.notify(escape_markup(f"Hired {name} ({rating}★) for ${cost}M."), severity="information")
            self._refresh_header()
            self._refresh_youth_and_scouts()
        elif bid == "btn-sc-assign":
            scouts = mm._get_team_scouts(self.managed_team, self.league)
            idx = self.query_one("#sc-table", DataTable).cursor_row
            region = _select_value(self.query_one("#sc-region", Select).value, mm.scouting_regions[0])
            if idx < 0 or idx >= len(scouts):
                self.notify("Select a scout first.", severity="warning")
                return
            mm.assign_scout(self.managed_team, idx, region, self.league)
            self.notify(escape_markup(f"Assigned {scouts[idx]['name']} to {region}."), severity="information")
            self._refresh_youth_and_scouts()
        elif bid == "btn-sc-week":
            found = mm.process_scouting(self.managed_team, self.league)
            self.notify(f"Scouting week processed: {len(found)} prospect(s) found.", severity="information")
            self._refresh_youth_and_scouts()
        elif bid == "btn-sc-fire":
            scouts = mm._get_team_scouts(self.managed_team, self.league)
            idx = self.query_one("#sc-table", DataTable).cursor_row
            if idx < 0 or idx >= len(scouts):
                self.notify("Select a scout first.", severity="warning")
                return
            if scouts[idx].get("assignment"):
                self.notify("Cannot release an assigned scout.", severity="warning")
                return
            removed = scouts.pop(idx)
            self.notify(escape_markup(f"Released {removed['name']}."), severity="warning")
            self._refresh_youth_and_scouts()
        elif bid == "btn-ct-renew":
            idx = self.query_one("#ct-table", DataTable).cursor_row
            if idx < 0 or idx >= len(self._contract_order):
                self.notify("Select a player in the Contracts table.", severity="warning")
                return
            player = self._contract_order[idx]

            def _after_renew(res: tuple[int, int] | None) -> None:
                if not res:
                    return
                years, wage = res
                expected = mm.estimate_weekly_wage(player)
                ratio = wage / max(1, expected)
                acceptance = 0.15 if ratio < 0.70 else (0.40 if ratio < 0.85 else (0.68 if ratio < 1.0 else min(0.97, 0.82 + (ratio - 1.0) * 0.15)))
                if years >= 3:
                    acceptance += 0.05
                if int(player.get("age", 25)) >= 32 and years >= 3:
                    acceptance -= 0.12
                if random.random() <= max(0.05, min(0.98, acceptance)):
                    player["contract_years"] = years
                    player["weekly_wage"] = wage
                    player["contract_club"] = self.managed_team
                    player["contract_status"] = "Active"
                    player.pop("contract_last_processed_age", None)
                    self.notify(escape_markup(f"Renewed {player['name']} ({years}y @ ${wage:,}/wk)."), severity="information")
                    self._refresh_contracts()
                    self._refresh_squad()
                else:
                    self.notify(escape_markup(f"{player['name']} rejected the renewal offer."), severity="error")

            self.app.push_screen(RenewContractModal(player), _after_renew)
        elif bid == "st-up-cap":
            self._upgrade_stadium("capacity", 1.15, 10)
        elif bid == "st-up-pitch":
            self._upgrade_stadium("pitch_quality", 1.0, 5)
        elif bid == "st-up-sound":
            self._upgrade_stadium("sound_system", 1.0, 4)
        elif bid == "st-up-screens":
            self._upgrade_stadium("screens", 1.0, 4)
        elif bid == "st-up-vip":
            self._upgrade_stadium("vip_boxes", 1.0, 6)
        elif bid == "st-up-light":
            self._upgrade_stadium("lighting", 1.0, 4)
        elif bid == "st-up-roof":
            self._upgrade_stadium("roof", 1.0, 5)
        elif bid == "st-rename-btn":
            new_name = self.query_one("#st-rename-input", Input).value.strip()
            if new_name:
                st.get_or_create_stadium(self.managed_team)["name"] = new_name
                self.query_one("#st-rename-input", Input).value = ""
                self.notify(escape_markup(f"Stadium renamed to {new_name}!"), severity="information")
                self._refresh_stadium()
        elif bid == "st-shape-btn":
            shape = _select_value(self.query_one("#st-shape-select", Select).value, st.stand_shapes[0])
            st.get_or_create_stadium(self.managed_team)["stand_shape"] = shape
            self.notify(escape_markup(f"Stand shape set to {shape}."), severity="information")
            self._refresh_stadium()
        elif bid == "st-up-comp":
            comps = helpers.ensure_stadium_components(self.managed_team)
            idx = self.query_one("#st-comp-table", DataTable).cursor_row
            if idx < 0 or idx >= len(comps):
                self.notify("Select a component row first.", severity="warning")
                return
            comps[idx].level += 1
            self.notify(escape_markup(f"{comps[idx].name} upgraded to level {comps[idx].level}!"), severity="information")
            self._refresh_stadium()

    def action_advance_day(self) -> None:
        self._advance_days(1)

    def action_open_save(self) -> None:
        default = f"{safe_io.slugify_safe_name(self.managed_team, default='manager')}_career.json"

        def _after_save(res: tuple[str, str] | None) -> None:
            if not res:
                return
            name, note = res
            try:
                path = helpers.save_manager_save_file(self.career_data, name, note)
            except (OSError, ValueError) as exc:
                self.notify(escape_markup(f"Save failed: {exc}"), severity="error")
                return
            self.notify(escape_markup(f"Saved career to {path}"), severity="information")

        self.app.push_screen(SaveCareerModal(default), _after_save)

    def action_go_back(self) -> None:
        self.app.pop_screen()
