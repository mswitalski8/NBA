"""Walk-forward history: what was knowable about each team before each game.

`replay()` steps through every game in date order. For each game it records
team ratings, tempo, rest, travel and who-is-playing features built only from
earlier dates, then adds that date's results to the running state. The same
state object produces inputs for upcoming games, so the backtest and live
predictions share one code path.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date as Date

import numpy as np
import pandas as pd

from .teams import TEAMS, zones_west

# Box-score rates used to value players, all per 100 team possessions on court.
OFF_STATS = ["pts", "tsa", "tpa", "ast", "oreb", "tov"]
DEF_STATS = ["dreb", "stl", "blk", "pf"]
STATS = OFF_STATS + DEF_STATS
ROTATION_MIN = 12.0  # a player averaging this many minutes is "in the rotation"


@dataclass(frozen=True)
class RatingConfig:
    half_life_eff: float = 15.0    # games; spec value
    half_life_tempo: float = 15.0  # games; spec value
    half_life_rotation: float = 15.0
    season_carry: float = 0.5      # weight kept by last season's games
    ridge_eff: float = 4.0         # shrinkage to league average, in games
    ridge_tempo: float = 2.0
    half_life_player: float = 60.0
    player_prior_min: float = 300.0


def possessions(fga, fta, oreb, tov):
    """One team's possessions. The spec's leading 0.5 is dropped (it halves them)."""
    return fga + 0.475 * fta - oreb + tov


def fit_minutes(mins: dict[int, float], total: float = 240.0) -> dict[int, float]:
    """Fit a rotation to 240 minutes, mostly by changing bench minutes.

    The spec scales everyone equally, which cuts a star's minutes whenever a
    team has extra depth available. Here m becomes m * (m / 38) ** g, with g
    chosen so the total is right: a 36-minute player barely moves.
    """
    ids = [p for p, m in mins.items() if m > 0]
    if not ids:
        return {}
    x = np.minimum([mins[p] for p in ids], 38.0) / 38.0
    lo, hi = -0.95, 20.0
    for _ in range(40):
        g = (lo + hi) / 2
        lo, hi = (g, hi) if 38 * (x ** (1 + g)).sum() > total else (lo, g)
    out = 38 * x ** (1 + g)
    return dict(zip(ids, (out * total / out.sum()).tolist()))


def game_table(data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """One row per completed game with both teams' possessions and efficiency."""
    tb = data["team_box"].copy()
    tb["poss"] = possessions(tb.fga, tb.fta, tb.oreb, tb.tov)
    cols = ["game_id", "team", "pts", "poss", "minutes"]
    g = data["games"].query("status == 'STATUS_FINAL'")
    g = g.merge(tb[cols], left_on=["game_id", "home"], right_on=["game_id", "team"]).drop(columns="team")
    g = g.merge(tb[cols[:-1]], left_on=["game_id", "away"], right_on=["game_id", "team"],
                suffixes=("_h", "_a")).drop(columns="team")
    # Both teams have the same number of possessions, give or take one; average them.
    g["poss"] = (g.poss_h + g.poss_a) / 2
    g["tempo"] = g.poss * 48 / g.minutes
    g["eff_h"] = 100 * g.pts_h / g.poss
    g["eff_a"] = 100 * g.pts_a / g.poss
    g["margin"] = g.pts_h - g.pts_a
    g["total"] = g.pts_h + g.pts_a
    return g.sort_values(["date", "game_id"], ignore_index=True)


def upcoming_dates(games: pd.DataFrame) -> dict[str, list[str]]:
    """Dates of each team's scheduled games."""
    g = games[games.status == "STATUS_SCHEDULED"]
    both = pd.concat([g[["home", "date"]].set_axis(["team", "date"], axis=1),
                      g[["away", "date"]].set_axis(["team", "date"], axis=1)])
    return {t: sorted(set(d)) for t, d in both.groupby("team").date}


@dataclass
class State:
    """Everything known after the last date added."""
    cfg: RatingConfig
    clock: float = 0.0        # average games played per team since the data starts
    season: int = 0
    rows: list = field(default_factory=list)      # (clock, season, home, away, neutral, effh, effa, tempo)
    player: dict = field(default_factory=dict)    # id -> decayed stat sums, minutes, appearances
    rotation: dict = field(default_factory=dict)  # team -> {id: decayed minutes}
    team_weight: dict = field(default_factory=dict)
    last_team: dict = field(default_factory=dict)
    last_seen: dict = field(default_factory=dict)
    names: dict = field(default_factory=dict)
    last_game: dict = field(default_factory=dict)
    upcoming: dict = field(default_factory=dict)  # team -> dates of games not yet played
    league_rates: np.ndarray | None = None

    # ---- ratings -------------------------------------------------------
    def team_ratings(self) -> pd.DataFrame:
        """Opponent-adjusted offense, defense and tempo from box scores.

        Weighted ridge regression, all teams at once. `off` and `def` are points
        per 100 relative to league average; positive `def` means a GOOD defense.
        """
        idx = {t: i for i, t in enumerate(TEAMS)}
        n = len(TEAMS)
        a = self._rows_array()
        clock, season = a[:, 0], a[:, 1]
        h, w = a[:, 2].astype(int), a[:, 3].astype(int)
        venue = np.where(a[:, 4] == 1, 0.0, 0.5)
        carry = self.cfg.season_carry ** (self.season - season)
        m = len(a)
        r = np.arange(m)

        we = carry * 0.5 ** ((self.clock - clock) / self.cfg.half_life_eff)
        X = np.zeros((2 * m, 2 * n + 2))
        X[:, -2] = 1
        X[r, h] = 1; X[r, n + w] = -1; X[r, -1] = venue
        X[m + r, w] = 1; X[m + r, n + h] = -1; X[m + r, -1] = -venue
        y = np.concatenate([a[:, 5], a[:, 6]])
        W = np.concatenate([we, we])
        pen = np.full(2 * n + 2, self.cfg.ridge_eff); pen[-2:] = 0.01
        b = np.linalg.solve((X * W[:, None]).T @ X + np.diag(pen), X.T @ (W * y))

        wt = carry * 0.5 ** ((self.clock - clock) / self.cfg.half_life_tempo)
        Z = np.zeros((m, n + 1)); Z[r, h] = 1; Z[r, w] = 1; Z[:, -1] = 1
        pen = np.full(n + 1, self.cfg.ridge_tempo); pen[-1] = 0.01
        t = np.linalg.solve((Z * wt[:, None]).T @ Z + np.diag(pen), Z.T @ (wt * a[:, 7]))
        out = pd.DataFrame({"off": b[:n], "def": b[n:2 * n], "tempo": t[-1] + 2 * t[:n]}, index=TEAMS)
        # `tempo` is each team's own pace; two teams' average gives the game's pace.
        out.attrs.update(league_eff=b[-2], league_tempo=t[-1], home_edge=b[-1])
        return out

    def _rows_array(self) -> np.ndarray:
        a = np.array(self.rows)
        return a[a[:, 0] > self.clock - 8 * max(self.cfg.half_life_eff, self.cfg.half_life_tempo)]

    # ---- players -------------------------------------------------------
    def player_rates(self, pid: int) -> np.ndarray:
        """Rates per 100 possessions, shrunk toward a typical bench player."""
        p = self.player.get(pid)
        prior, k = self.league_rates, self.cfg.player_prior_min
        if p is None:
            return prior
        f = 0.5 ** ((self.clock - p["clock"]) / self.cfg.half_life_player)
        return (p["stats"] * f + prior * k) / (p["poss_min"] * f + k)

    def minutes_when_active(self, pid: int) -> float:
        p = self.player.get(pid)
        return 12.0 if p is None else (p["min_sum"] + 12.0) / (p["games"] + 1.0)

    def baseline_minutes(self, team: str) -> dict[int, float]:
        """Minutes behind the team's rating. Missed games count as zero.

        The spec averages only games a player appeared in, which puts a long-
        injured star into the baseline of a rating built without him.
        """
        rot = self.rotation.get(team, {})
        tot = sum(rot.values())
        return {p: 240 * m / tot for p, m in rot.items()} if tot else {}

    def roster(self, team: str) -> list[int]:
        """Players whose most recent game was for this team, this season."""
        return [p for p, t in self.last_team.items() if t == team and self.last_seen[p] == self.season]

    def expected_minutes(self, team: str, out: set[int] = frozenset(),
                         extra: set[int] = frozenset()) -> dict[int, float]:
        """Today's minutes: everyone available, at recent minutes, fitted to 240.

        Before a team's first game of a season nobody has played for it yet, so
        unless `extra` names the players, last season's team is assumed.
        """
        base = self.baseline_minutes(team)
        mins = {}
        ids = set(self.roster(team)) | set(extra)
        if not ids:
            ids = {p for p, t in self.last_team.items() if t == team and self.last_seen[p] == self.season - 1}
        for p in ids:
            if p in out:
                continue
            m = self.minutes_when_active(p)
            mins[p] = m if m >= ROTATION_MIN or p in extra else min(m, base.get(p, 0.0))
        return fit_minutes(mins)

    def lineup_delta(self, team: str, today: dict[int, float]) -> np.ndarray:
        """Change in on-court box-score rates, today's lineup minus the baseline."""
        base = self.baseline_minutes(team)
        d = np.zeros(len(STATS))
        for p in set(base) | set(today):
            d += (today.get(p, 0.0) - base.get(p, 0.0)) / 48 * self.player_rates(p)
        return d

    # ---- schedule ------------------------------------------------------
    def rest_days(self, team: str, day: str) -> int:
        """Off days before this game: 0 = back-to-back. Capped at 3.

        Scheduled games before `day` count, so a game several days ahead sees
        the ones the team still has to play first.
        """
        before = [d for d in self.upcoming.get(team, ()) if d < day]
        prev = max([self.last_game[team]] * (team in self.last_game) + before, default=None)
        if prev is None:
            return 3
        return min(3, (Date.fromisoformat(day) - Date.fromisoformat(prev)).days - 1)

    # ---- update --------------------------------------------------------
    def add_day(self, games: pd.DataFrame, players: dict) -> None:
        idx = {t: i for i, t in enumerate(TEAMS)}
        season = int(games.season.iloc[0])
        if season != self.season:
            for rot in self.rotation.values():
                for p in rot:
                    rot[p] *= self.cfg.season_carry
            self.season = season
        step = len(games) / 15
        self.clock += step
        f = 0.5 ** (step / self.cfg.half_life_rotation)
        for rot in self.rotation.values():
            for p in rot:
                rot[p] *= f
        for g in games.itertuples():
            self.rows.append((self.clock, season, idx[g.home], idx[g.away], g.neutral,
                              g.eff_h, g.eff_a, g.tempo))
            for team in (g.home, g.away):
                self.last_game[team] = g.date
                rot = self.rotation.setdefault(team, {})
                for pid, name, mins, stats in players[(g.game_id, team)]:
                    rot[pid] = rot.get(pid, 0.0) + mins
                    self._add_player(pid, mins, stats, g.poss / g.minutes)
                    self.last_team[pid], self.last_seen[pid], self.names[pid] = team, season, name

    def _add_player(self, pid, mins, stats, poss_per_min) -> None:
        p = self.player.setdefault(pid, {"clock": self.clock, "stats": np.zeros(len(STATS)),
                                         "poss_min": 0.0, "min_sum": 0.0, "games": 0.0})
        dt = self.clock - p["clock"]
        f = 0.5 ** (dt / self.cfg.half_life_player)
        p["stats"] = p["stats"] * f + stats * 100 / poss_per_min
        p["poss_min"] = p["poss_min"] * f + mins
        p["min_sum"] = p["min_sum"] * 0.9 + mins   # about a 7-game half-life
        p["games"] = p["games"] * 0.9 + 1
        p["clock"] = self.clock

    def snapshot(self) -> "State":
        return copy.deepcopy(self)


def _index_players(data) -> tuple[dict, np.ndarray]:
    pb = data["player_box"].copy()
    pb["tsa"] = pb.fga + 0.44 * pb.fta
    table: dict = {}
    vals = pb[STATS].to_numpy(float)
    for i, r in enumerate(zip(pb.game_id, pb.team, pb.player_id, pb.name, pb["min"])):
        table.setdefault((r[0], r[1]), []).append((r[2], r[3], float(r[4]), vals[i]))
    # Prior for unknown players: average rates of low-minute players in 2023-24.
    first = data["games"].query("season == 2024").game_id
    low = pb[pb.game_id.isin(first)].groupby("player_id").filter(lambda x: x["min"].mean() < 18)
    prior = low[STATS].sum().to_numpy(float) / low["min"].sum() * 100 / (102.0 / 48)
    return table, prior


def replay(data: dict[str, pd.DataFrame], cfg: RatingConfig = RatingConfig(),
           use_actual_absences: bool = True) -> tuple[pd.DataFrame, State]:
    """Pre-game features for every completed game, and the final state."""
    games = game_table(data)
    players, prior = _index_players(data)
    st = State(cfg=cfg, league_rates=prior)
    out = []
    for day, block in games.groupby("date", sort=True):
        if len(st.rows) >= 150:
            st_season = st.season
            new_season = int(block.season.iloc[0]) != st.season
            if new_season:          # apply the season change before rating teams
                st.season = int(block.season.iloc[0])
            R = st.team_ratings()
            for g in block.itertuples():
                rec = {"game_id": g.game_id, "league_eff": R.attrs["league_eff"],
                       "league_tempo": R.attrs["league_tempo"], "neutral": g.neutral}
                for side, team, venue in (("h", g.home, g.home), ("a", g.away, g.home)):
                    rec[f"off_{side}"], rec[f"def_{side}"], rec[f"tempo_{side}"] = R.loc[team]
                    rec[f"rest_{side}"] = st.rest_days(team, day)
                    rec[f"west_{side}"] = 0 if g.neutral else zones_west(team, venue)
                    played = {p[0] for p in players[(g.game_id, team)]}
                    if use_actual_absences:
                        missing = {p for p in st.roster(team) if p not in played
                                   and st.minutes_when_active(p) >= ROTATION_MIN}
                        extra = {p for p in played if st.last_team.get(p) != team
                                 or st.last_seen.get(p) != st.season
                                 or st.minutes_when_active(p) >= ROTATION_MIN}
                    else:
                        missing, extra = set(), set()
                    d = st.lineup_delta(team, st.expected_minutes(team, missing, extra))
                    rec.update({f"d_{s}_{side}": v for s, v in zip(STATS, d)})
                out.append(rec)
            if new_season:
                st.season = st_season
        st.add_day(block, players)
    return games.merge(pd.DataFrame(out), on=["game_id", "neutral"]), st
