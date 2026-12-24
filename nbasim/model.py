"""Turn ratings, lineups, rest and home court into expected efficiency and tempo."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .history import DEF_STATS, OFF_STATS, STATS
from .sim import GameInput

PARAMS_PATH = Path(__file__).parent / "params.json"

# Own-offense and opponent-defense context, for one team's scoring.
CONTEXT = ["home", "own_b2b", "opp_b2b", "own_extra_rest", "opp_extra_rest"]
LINEUP = [f"own_{s}" for s in STATS] + [f"opp_{s}" for s in STATS]


@dataclass
class Params:
    """Fitted coefficients. Units: points per 100 possessions unless noted."""
    context: dict[str, float]
    lineup: dict[str, float]
    level: float             # constant when box-score lineup features are used
    level_no_lineup: float   # constant for sources with their own player values
    tempo_level: float       # possessions
    tempo_b2b: float         # possessions, per team on a back-to-back
    tempo_extra_rest: float
    cov: list[list[float]]   # misses in (home eff, away eff, tempo)
    fit_info: dict

    @classmethod
    def load(cls, path: Path = PARAMS_PATH) -> "Params":
        return cls(**json.loads(Path(path).read_text()))

    def save(self, path: Path = PARAMS_PATH) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=1) + "\n")

    def context_effect(self, *, home: float, own_rest: int, opp_rest: int) -> float:
        c = self.context
        return (c["home"] * home + c["own_b2b"] * (own_rest == 0) + c["opp_b2b"] * (opp_rest == 0)
                + c["own_extra_rest"] * (own_rest >= 2) + c["opp_extra_rest"] * (opp_rest >= 2))

    def tempo_effect(self, rest_h: int, rest_a: int) -> float:
        return (self.tempo_level + self.tempo_b2b * ((rest_h == 0) + (rest_a == 0))
                + self.tempo_extra_rest * ((rest_h >= 2) + (rest_a >= 2)))

    def lineup_values(self, delta: np.ndarray) -> tuple[float, float]:
        """(offense, defense) change from a box-score lineup delta; + is good."""
        off = sum(self.lineup[f"own_{s}"] * v for s, v in zip(STATS, delta))
        allowed = sum(self.lineup[f"opp_{s}"] * v for s, v in zip(STATS, delta))
        return off, -allowed


def side_frame(f: pd.DataFrame) -> pd.DataFrame:
    """Two rows per game, one per offense, with regression features."""
    parts = []
    for s, o, h in (("h", "a", 1.0), ("a", "h", -1.0)):
        x = pd.DataFrame({
            "game_id": f.game_id, "season": f.season, "season_type": f.season_type, "side": s,
            "base": f.league_eff + f[f"off_{s}"] - f[f"def_{o}"], "actual": f[f"eff_{s}"],
            "home": h * (1 - f.neutral),
            "own_b2b": (f[f"rest_{s}"] == 0) * 1.0, "opp_b2b": (f[f"rest_{o}"] == 0) * 1.0,
            "own_extra_rest": (f[f"rest_{s}"] >= 2) * 1.0, "opp_extra_rest": (f[f"rest_{o}"] >= 2) * 1.0})
        for k in STATS:
            x[f"own_{k}"], x[f"opp_{k}"] = f[f"d_{k}_{s}"], f[f"d_{k}_{o}"]
        parts.append(x)
    return pd.concat(parts, ignore_index=True)


def ridge(X: np.ndarray, y: np.ndarray, penalty: float) -> np.ndarray:
    """Standardized ridge with an unpenalized constant (last coefficient)."""
    sd = X.std(0)
    Z = np.c_[X / sd, np.ones(len(X))]
    b = np.linalg.solve(Z.T @ Z + np.diag([penalty] * X.shape[1] + [0]), Z.T @ y)
    return np.r_[b[:-1] / sd, b[-1]]


def fit(features: pd.DataFrame, seasons: list[int], penalty: float = 300.0) -> Params:
    """Estimate all adjustments together from regular-season misses."""
    f = features[features.season.isin(seasons) & (features.season_type == 2)]
    x = side_frame(f)
    y = (x.actual - x.base).to_numpy()
    cols = CONTEXT + LINEUP
    b = ridge(x[cols].to_numpy(float), y, penalty)
    x["miss"] = y - x[cols].to_numpy(float) @ b[:-1] - b[-1]
    k = len(CONTEXT)
    level_no = float((y - x[CONTEXT].to_numpy(float) @ b[:k]).mean())

    T = np.c_[(f.rest_h == 0) * 1 + (f.rest_a == 0) * 1, (f.rest_h >= 2) * 1 + (f.rest_a >= 2) * 1,
              np.ones(len(f))].astype(float)
    ty = (f.tempo - (f.tempo_h + f.tempo_a) / 2).to_numpy()
    t = np.linalg.lstsq(T, ty, rcond=None)[0]
    m = x.pivot(index="game_id", columns="side", values="miss").loc[f.game_id]
    cov = np.cov(np.c_[m.h, m.a, ty - T @ t].T)
    # Home and away misses share one spread; averaging removes sampling noise.
    v, c = (cov[0, 0] + cov[1, 1]) / 2, (cov[0, 2] + cov[1, 2]) / 2
    cov = np.array([[v, cov[0, 1], c], [cov[0, 1], v, c], [c, c, cov[2, 2]]])
    return Params(context=dict(zip(CONTEXT, b[:k].tolist())),
                  lineup=dict(zip(LINEUP, b[k:-1].tolist())),
                  level=float(b[-1]), level_no_lineup=level_no,
                  tempo_level=float(t[2]), tempo_b2b=float(t[0]), tempo_extra_rest=float(t[1]),
                  cov=cov.tolist(),
                  fit_info={"seasons": list(seasons), "games": len(f), "ridge_penalty": penalty})


# Correction for league-wide scoring drift: this season's last 150 games, shrunk
# by half when only 150 are available. Chosen on 2024-25 and 2025-26.
DRIFT_GAMES, DRIFT_SHRINK = 150, 150


def scoring_drift(misses: np.ndarray) -> float:
    """Points to add to a game total, given this season's total misses in date order."""
    recent = misses[-DRIFT_GAMES:]
    return float(recent.sum() / (len(recent) + DRIFT_SHRINK))


def expected_table(features: pd.DataFrame, p: Params) -> pd.DataFrame:
    """Expected efficiency and tempo for every game in a replay table.

    `drift` is the scoring correction known before each game; it is already
    included in the efficiencies. `total_miss` is the miss without it.
    """
    x = side_frame(features)
    cols = CONTEXT + LINEUP
    coef = np.array([p.context[c] for c in CONTEXT] + [p.lineup[c] for c in LINEUP])
    x["eff"] = x.base + p.level + x[cols].to_numpy(float) @ coef
    e = x.pivot(index="game_id", columns="side", values="eff").loc[features.game_id]
    tempo = (features.tempo_h + features.tempo_a) / 2 + [
        p.tempo_effect(h, a) for h, a in zip(features.rest_h, features.rest_a)]
    t = pd.DataFrame({"game_id": features.game_id.to_numpy(), "season": features.season.to_numpy(),
                      "date": features.date.to_numpy(), "home": features.home.to_numpy(),
                      "away": features.away.to_numpy(), "eff_home": e.h.to_numpy(),
                      "eff_away": e.a.to_numpy(), "tempo": tempo.to_numpy()})
    t["total_miss"] = features.total.to_numpy() - (t.eff_home + t.eff_away) * t.tempo / 100
    t["drift"] = 0.0
    for _, g in t.groupby("season"):
        for day, today in g.groupby("date"):
            t.loc[today.index, "drift"] = scoring_drift(g.total_miss[g.date < day].to_numpy())
    for side in ("eff_home", "eff_away"):
        t[side] += 50 * t.drift / t.tempo
    return t


def predict(source, home: str, away: str, day: str, *, neutral: bool = False,
            out: set[int] = frozenset(), minutes: dict[str, dict[int, float]] | None = None,
            params: Params | None = None, drift: float = 0.0) -> tuple[GameInput, dict]:
    """Expected values for one upcoming game, with each adjustment itemized.

    `source` supplies ratings (see sources.py). `out` holds ESPN player ids who
    will not play. `minutes` optionally replaces a team's projected minutes.
    `drift` is the current league scoring correction, in points per game total.
    """
    p = params or Params.load()
    st = source.state
    rest = {t: st.rest_days(t, day) for t in (home, away)}
    detail = {}
    for t in (home, away):
        custom = (minutes or {}).get(t)
        if custom:
            playing = {k: v for k, v in custom.items() if k not in out and v > 0}
            if not playing:
                raise ValueError(f"No available players with minutes for {t}")
            mins = {k: 240 * v / sum(playing.values()) for k, v in playing.items()}
        else:
            mins = st.expected_minutes(t, set(out))
        lo, ld = source.lineup(t, mins)
        o, d, tempo = source.team(t)
        detail[t] = {"off": o, "def": d, "tempo": tempo, "rest_days": rest[t],
                     "lineup_off": lo, "lineup_def": ld, "minutes": mins}
    eff = {}
    for t, opp, sign in ((home, away, 1), (away, home, -1)):
        a, b = detail[t], detail[opp]
        ctx = p.context_effect(home=0 if neutral else sign, own_rest=rest[t], opp_rest=rest[opp])
        a["context"] = ctx
        eff[t] = (source.league_eff + source.level(p) + a["off"] + a["lineup_off"]
                  - b["def"] - b["lineup_def"] + ctx)
    tempo = (detail[home]["tempo"] + detail[away]["tempo"]) / 2 + p.tempo_effect(rest[home], rest[away])
    shift = 50 * drift / tempo
    return GameInput(home, away, eff[home] + shift, eff[away] + shift, tempo), detail
