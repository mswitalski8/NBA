"""One object that loads everything and simulates games. The app should use this."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from . import espn, history, model, sim, store
from .sources import BoxScoreSource, DunksAndThreesSource
from .teams import normalize


class Engine:
    def __init__(self, source: str = "box", db: Path = store.DB_PATH, params: model.Params | None = None):
        """`source` is "box" (ESPN box scores) or "dnt" (imported DunksAndThrees files)."""
        self.data = store.load(db)
        self.params = params or model.Params.load()
        self.features, self.state = history.replay(self.data)
        self.state.upcoming = history.upcoming_dates(self.data["games"])
        t = model.expected_table(self.features, self.params)
        self.drift = model.scoring_drift(t.total_miss[t.season == self.state.season].to_numpy())
        self.source = {"box": BoxScoreSource, "dnt": DunksAndThreesSource}[source](self.state, self.params)

    def schedule(self, day: str) -> list[dict]:
        """Games on a date (US Eastern) that have not finished."""
        g = self.data["games"]
        return g[(g.date == day) & (g.status == "STATUS_SCHEDULED")].to_dict("records")

    def simulate(self, home: str, away: str, day: str, *, neutral: bool = False,
                 out: set[int] = frozenset(), minutes: dict | None = None,
                 n: int = 10_000, seed: int | None = None) -> tuple[sim.SimResult, dict]:
        home, away = normalize(home), normalize(away)
        if home == away:
            raise ValueError("Pick two different teams")
        game, detail = model.predict(self.source, home, away, day, neutral=neutral, out=out,
                                     minutes=minutes, params=self.params, drift=self.drift)
        return sim.simulate(game, np.array(self.params.cov), n, seed), detail

    def player_name(self, pid: int) -> str:
        return self.state.names.get(pid, str(pid))

    def find_player(self, text: str, teams: tuple[str, ...]) -> int:
        """Player id from part of a name, among the given teams' current rosters."""
        ids = [p for t in teams for p in self.state.roster(t)]
        hits = [p for p in ids if text.lower() in self.state.names[p].lower()]
        if len(hits) != 1:
            names = ", ".join(self.player_name(p) for p in hits) or "nobody"
            raise ValueError(f"{text!r} matches {names} on {' or '.join(teams)}")
        return hits[0]


def injured() -> tuple[set[int], set[int]]:
    """Player ids listed now as (out, questionable). Only 'Out' is removed by default."""
    listing = [i for i in espn.fetch_injuries() if i["player_id"]]
    out = {i["player_id"] for i in listing if i["status"] == "Out"}
    return out, {i["player_id"] for i in listing} - out


