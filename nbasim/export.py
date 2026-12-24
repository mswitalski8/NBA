"""Write everything the browser app needs into one JSON file.

The app (`app/`) runs the simulations itself, so this holds the model's current
state: ratings, rotations, player values, schedule, injuries and lines.
DunksAndThrees ratings are never included. They are loaded in the app.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from . import espn
from .engine import Engine, injured
from .history import State
from .model import Params
from .sources import BoxScoreSource
from .teams import TEAMS

DAYS_AHEAD = 10   # games listed in the app
LINE_DAYS = 3     # books rarely post lines earlier than this


def build(state: State, params: Params, drift: float, games: pd.DataFrame, today: str, *,
          out: set[int] = frozenset(), unsure: set[int] = frozenset(),
          lines: dict[int, dict] | None = None) -> dict:
    """The app's state. Player values are points per 100 for 48 minutes; + is good."""
    src = BoxScoreSource(state, params)
    until = (date.fromisoformat(today) + timedelta(days=DAYS_AHEAD)).isoformat()
    ahead = games[(games.status == "STATUS_SCHEDULED") & (games.date >= today) & (games.date <= until)]
    teams, used = {}, set()
    for t in TEAMS:
        off, deff, tempo = src.team(t)
        base = {p: m for p, m in state.baseline_minutes(t).items() if m > 1e-4}
        used |= set(base)
        # Upcoming games count too, so a game two days out sees tomorrow's back-to-back.
        days = sorted(set(ahead.date[(ahead.home == t) | (ahead.away == t)]))
        if t in state.last_game:
            days.insert(0, state.last_game[t])
        teams[t] = {"off": off, "def": deff, "tempo": tempo, "days": days,
                    "base": [[int(p), round(m, 5)] for p, m in base.items()]}
    players = []
    for p, name in state.names.items():  # order matters: the first of two equal names wins
        current = state.last_seen[p] == state.season
        if not current and p not in used:
            continue
        o, d = params.lineup_values(state.player_rates(p))
        row = {"id": int(p), "name": name, "team": state.last_team[p] if current else None,
               "min": round(state.minutes_when_active(p), 5), "off": round(o, 5), "def": round(d, 5)}
        if p in out or p in unsure:
            row["status"] = "out" if p in out else "questionable"
        players.append(row)
    keep = ("spread", "total", "home_ml", "away_ml", "home_spread_odds", "away_spread_odds",
            "over_odds", "under_odds", "book")
    schedule = []
    for g in ahead.itertuples():
        line = (lines or {}).get(g.game_id)
        schedule.append({"id": int(g.game_id), "date": g.date, "tip": g.tipoff_utc, "home": g.home,
                         "away": g.away, "neutral": bool(g.neutral),
                         "line": {k: line[k] for k in keep} if line else None})
    return {"version": 1, "season": int(state.season), "through": max(state.last_game.values()),
            "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "league_eff": float(src.league_eff), "drift": drift,
            "params": {k: getattr(params, k) for k in ("context", "level", "level_no_lineup", "tempo_level",
                                                       "tempo_b2b", "tempo_extra_rest", "cov")},
            "teams": teams, "players": players, "games": schedule}


def export(path: Path, today: str) -> dict:
    """Build from the synced database plus ESPN's current injuries and lines, and save."""
    e = Engine("box")
    soon = (date.fromisoformat(today) + timedelta(days=LINE_DAYS)).isoformat()
    g = e.data["games"]
    near = g[(g.status == "STATUS_SCHEDULED") & (g.date >= today) & (g.date <= soon)]
    ids = [int(i) for i in near.game_id]
    with ThreadPoolExecutor(8) as pool:
        lines = dict(zip(ids, pool.map(espn.fetch_lines, ids)))
    out, unsure = injured()
    d = build(e.state, e.params, e.drift, g, today, out=out, unsure=unsure, lines=lines)
    Path(path).write_text(json.dumps(d, separators=(",", ":"), allow_nan=False))
    return d
