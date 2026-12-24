"""Monte Carlo game simulation and betting-market probabilities."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class GameInput:
    """Expected values for one game, after every adjustment."""
    home: str
    away: str
    eff_home: float   # points per 100 possessions
    eff_away: float
    tempo: float      # possessions per team per 48 minutes


@dataclass
class SimResult:
    game: GameInput
    home_pts: np.ndarray
    away_pts: np.ndarray

    @property
    def margin(self) -> np.ndarray:
        return self.home_pts - self.away_pts

    @property
    def total(self) -> np.ndarray:
        return self.home_pts + self.away_pts

    def summary(self) -> dict:
        def s(x):
            q = np.percentile(x, [5, 25, 50, 75, 95])
            return {"mean": float(x.mean()), "sd": float(x.std()),
                    **{k: float(v) for k, v in zip(("p5", "p25", "median", "p75", "p95"), q)}}
        win = float((self.margin > 0).mean())
        return {"home": self.game.home, "away": self.game.away,
                "home_win": win, "away_win": 1 - win,
                "home_fair_odds": fair_odds(win), "away_fair_odds": fair_odds(1 - win),
                "margin": s(self.margin), "total": s(self.total),
                "home_pts": s(self.home_pts), "away_pts": s(self.away_pts)}


def simulate(game: GameInput, cov: np.ndarray, n: int = 10_000,
             seed: int | None = None) -> SimResult:
    """Simulate final scores.

    `cov` is the 3x3 covariance of (home efficiency, away efficiency, tempo)
    misses, measured from the model's own past predictions. The spec instead
    gives offense and defense a full game's spread each, counting it twice.
    """
    rng = np.random.default_rng(seed)
    x = rng.multivariate_normal([game.eff_home, game.eff_away, game.tempo], cov, size=n)
    poss = np.maximum(x[:, 2], 70)
    home = np.rint(np.maximum(x[:, 0], 40) * poss / 100)
    away = np.rint(np.maximum(x[:, 1], 40) * poss / 100)
    tied = np.flatnonzero(home == away)
    while len(tied):  # five-minute overtimes until someone wins
        p = game.tempo * 5 / 48
        for pts, eff, var in ((home, game.eff_home, cov[0, 0]), (away, game.eff_away, cov[1, 1])):
            # Fewer possessions means a noisier rate: variance scales with 1/possessions.
            sd = np.sqrt(var * game.tempo / p) * p / 100
            pts[tied] += np.maximum(np.rint(rng.normal(eff * p / 100, sd, len(tied))), 0)
        tied = tied[home[tied] == away[tied]]
    return SimResult(game, home.astype(int), away.astype(int))


def outcome(values: np.ndarray, line: float) -> tuple[float, float]:
    """(probability above the line, probability of landing exactly on it)."""
    return float((values > line).mean()), float((values == line).mean())


def payout(odds: float) -> float:
    """Profit per unit staked at American odds."""
    return 100 / -odds if odds < 0 else odds / 100


def fair_odds(p: float) -> float | None:
    if not 0 < p < 1:
        return None
    return round(-100 * p / (1 - p)) if p >= 0.5 else round(100 * (1 - p) / p)


def expected_value(win: float, push: float, odds: float) -> float:
    """Expected profit per unit staked. Pushes return the stake."""
    return win * payout(odds) - (1 - win - push)


def markets(res: SimResult, *, spread: float | None = None, total: float | None = None,
            home_total: float | None = None, away_total: float | None = None,
            odds: dict[str, float] | None = None, default_odds: float = -110) -> list[dict]:
    """Win, push and expected value for each side of each market given.

    `spread` is the home team's line: -5.5 means the home side is favored by 5.5.
    `odds` may hold home_ml, away_ml, home_spread, away_spread, over, under.
    """
    odds, h, a = odds or {}, res.game.home, res.game.away
    rows = []

    def add(market, side, line, win, push, key, default=default_odds):
        price = odds.get(key) or default
        rows.append({"market": market, "side": side, "line": line, "win": win, "push": push,
                     "fair_odds": fair_odds(win / (1 - push)) if push < 1 else None,
                     "odds": price,
                     "ev": expected_value(win, push, price) if price else None})

    w = float((res.margin > 0).mean())
    add("moneyline", h, None, w, 0.0, "home_ml", None)
    add("moneyline", a, None, 1 - w, 0.0, "away_ml", None)
    if spread is not None:
        w, p = outcome(res.margin, -spread)
        add("spread", h, spread, w, p, "home_spread")
        add("spread", a, -spread, 1 - w - p, p, "away_spread")
    for name, line, vals, keys in (("total", total, res.total, ("over", "under")),
                                   (f"{h} total", home_total, res.home_pts, ("home_over", "home_under")),
                                   (f"{a} total", away_total, res.away_pts, ("away_over", "away_under"))):
        if line is not None:
            w, p = outcome(vals, line)
            add(name, "over", line, w, p, keys[0])
            add(name, "under", line, 1 - w - p, p, keys[1])
    return rows
