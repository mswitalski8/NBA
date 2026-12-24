"""Fit on past seasons, then score the model on games it has not seen."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .model import Params, expected_table
from .sim import GameInput, outcome, payout, simulate


def run(features: pd.DataFrame, lines: pd.DataFrame, params: Params, season: int,
        n: int = 10_000) -> pd.DataFrame:
    """One row per regular-season game: simulation, betting line and result."""
    f = features[(features.season == season) & (features.season_type == 2)]
    cov = np.array(params.cov)
    rows = []
    e = expected_table(f, params).merge(lines, on="game_id").merge(
        f[["game_id", "margin", "total"]].rename(columns={"total": "actual_total"}), on="game_id")
    for g in e.itertuples():
        r = simulate(GameInput(g.home, g.away, g.eff_home, g.eff_away, g.tempo), cov, n, seed=g.game_id)
        cover, cpush = outcome(r.margin, -g.spread)
        over, opush = outcome(r.total, g.total)
        rows.append({"game_id": g.game_id, "date": g.date, "home": g.home, "away": g.away,
                     "sim_margin": r.margin.mean(), "sim_total": r.total.mean(),
                     "sd_margin": r.margin.std(), "sd_total": r.total.std(),
                     "p_home": (r.margin > 0).mean(), "p_cover": cover, "p_cover_push": cpush,
                     "p_over": over, "p_over_push": opush,
                     "margin": g.margin, "total": g.actual_total, "spread": g.spread, "line_total": g.total,
                     "open_spread": g.open_spread, "open_total": g.open_total,
                     "home_ml": g.home_ml, "away_ml": g.away_ml,
                     "home_odds": g.home_spread_odds, "away_odds": g.away_spread_odds,
                     "over_odds": g.over_odds, "under_odds": g.under_odds})
    return pd.DataFrame(rows)


def _bets(b: pd.DataFrame, p: str, push: str, diff: pd.Series, oa: str, ob: str, min_edge: float) -> dict:
    """Record of betting every game where the model's edge beats the price."""
    implied = lambda o: 1 / (1 + payout(o))
    won = lost = pushed = 0
    profit = []
    for win, pu, d, a, c in zip(b[p], b[push], diff, b[oa], b[ob]):
        a, c = (-110 if pd.isna(o) or o == 0 else o for o in (a, c))
        for prob, side, price in ((win, 1, a), (1 - win - pu, -1, c)):
            if prob / (1 - pu) - implied(price) < min_edge:
                continue
            if d == 0:
                pushed += 1; profit.append(0.0)
            elif np.sign(d) == side:
                won += 1; profit.append(payout(price))
            else:
                lost += 1; profit.append(-1.0)
    n = won + lost
    return {"won": won, "lost": lost, "pushed": pushed, "win_rate": won / n if n else None,
            "roi": float(np.mean(profit)) if profit else None,
            "roi_se": float(np.std(profit) / np.sqrt(len(profit))) if profit else None}


def _line_move(b: pd.DataFrame, model: pd.Series, opened: pd.Series, closed: pd.Series, gap: float) -> dict:
    """Closing line value: does the line move toward the model after opening?"""
    ok = opened.notna() & ((closed - opened).abs() <= 8)  # larger moves are feed errors
    pick = (model - opened)[ok]
    move = (closed - opened)[ok]
    sel = pick.abs() >= gap
    toward = move[sel] * np.sign(pick[sel])
    return {"games": int(sel.sum()), "avg_points_gained": float(toward.mean()),
            "moved_toward": float((toward > 0).mean()), "moved_away": float((toward < 0).mean())}


def score(b: pd.DataFrame, min_edge: float = 0.03) -> dict:
    mk_m = -b.spread
    em, vm = b.margin - b.sim_margin, b.margin - mk_m
    et, vt = b.total - b.sim_total, b.total - b.line_total
    y = (b.margin > 0).astype(float)
    ml = b.dropna(subset=["home_ml", "away_ml"])
    imp = lambda o: 1 / (1 + payout(o))
    ph, pa = ml.home_ml.map(imp), ml.away_ml.map(imp)
    mp = ph / (ph + pa)
    ym = (ml.margin > 0).astype(float)
    d = (em.abs() - vm.abs())
    dt = (et.abs() - vt.abs())
    return {
        "games": len(b),
        "margin_mae": {"model": em.abs().mean(), "line": vm.abs().mean(), "gap_se": d.std() / len(b) ** .5},
        "total_mae": {"model": et.abs().mean(), "line": vt.abs().mean(), "gap_se": dt.std() / len(b) ** .5},
        "margin_rmse": {"model": (em ** 2).mean() ** .5, "line": (vm ** 2).mean() ** .5},
        "total_rmse": {"model": (et ** 2).mean() ** .5, "line": (vt ** 2).mean() ** .5},
        "bias": {"margin": em.mean(), "total": et.mean(), "line_margin": vm.mean(), "line_total": vt.mean()},
        "avg_gap_to_line": {"margin": (b.sim_margin - mk_m).abs().mean(),
                            "total": (b.sim_total - b.line_total).abs().mean()},
        "winner_picked": {"model": ((b.p_home > .5) == (y == 1)).mean(), "line": ((mp > .5) == (ym == 1)).mean()},
        "brier": {"model": ((b.p_home - y) ** 2).mean(), "line": ((mp - ym) ** 2).mean()},
        "simulated_sd": {"margin": b.sd_margin.mean(), "total": b.sd_total.mean()},
        "actual_miss_sd": {"margin": em.std(), "total": et.std()},
        "spread_bets": _bets(b, "p_cover", "p_cover_push", b.margin + b.spread, "home_odds", "away_odds", min_edge),
        "total_bets": _bets(b, "p_over", "p_over_push", b.total - b.line_total, "over_odds", "under_odds", min_edge),
        "clv_spread": _line_move(b, b.sim_margin, -b.open_spread, mk_m, 2.0),
        "clv_total": _line_move(b, b.sim_total, b.open_total, b.line_total, 3.0),
    }


def calibration(b: pd.DataFrame) -> pd.DataFrame:
    """Predicted home win probability against how often the home team won."""
    bins = pd.cut(b.p_home, [0, .2, .35, .5, .65, .8, 1])
    return b.assign(won=b.margin > 0).groupby(bins, observed=True).agg(
        games=("won", "size"), predicted=("p_home", "mean"), actual=("won", "mean"))
