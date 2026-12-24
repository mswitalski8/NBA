import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from nbasim import history, model, sim, sources, store
from nbasim.teams import TEAMS, normalize, zones_west

COV = np.array(model.Params.load().cov)


def make_data(days=40, seed=0):
    """A synthetic league in the store's format. BOS scores a lot, MIL defends badly."""
    rng = np.random.default_rng(seed)
    games, team, player = [], [], []
    for d in range(days):
        order = rng.permutation(TEAMS)
        day = (date(2025, 11, 1) + timedelta(days=2 * d)).isoformat()
        for i in range(0, 30, 2):
            home, away, gid = order[i], order[i + 1], d * 100 + i
            games.append(dict(game_id=gid, tipoff_utc=day + "T23:00:00+00:00", date=day, season=2026,
                              season_type=2, neutral=0, home=home, away=away, status="STATUS_FINAL"))
            for t, o in ((home, away), (away, home)):
                pts = int(rng.normal(112 + 10 * (t == "BOS") + 10 * (o == "MIL"), 8))
                team.append(dict(game_id=gid, team=t, pts=pts, fga=88, fta=22, oreb=10, tov=13, minutes=48))
                for k in range(9):
                    player.append(dict(
                        game_id=gid, team=t, player_id=TEAMS.index(t) * 100 + k, name=f"{t} Player {chr(65 + k)}",
                        min=[36, 34, 32, 30, 28, 26, 22, 18, 14][k], pts=12, fgm=4, fga=10, tpm=1, tpa=3,
                        ftm=3, fta=3, oreb=1, dreb=3, ast=3, tov=1, stl=1, blk=1, pf=2, plus_minus=0))
    g = pd.DataFrame(games)
    old = g.head(30).assign(season=2024, game_id=lambda x: x.game_id)  # only feeds the bench prior
    return {"games": g, "team_box": pd.DataFrame(team), "player_box": pd.DataFrame(player), "_old": old}


@pytest.fixture(scope="module")
def replayed():
    data = make_data()
    real = history._index_players
    # The bench prior normally comes from 2023-24, which the synthetic league lacks.
    history._index_players = lambda d: real({**d, "games": d["_old"]})
    try:
        # Everyone averages 14+ minutes, so loosen the bench cut-off through the data itself.
        full = history.replay(data)
        cut = {**data, "games": data["games"][data["games"].date < "2025-12-25"]}
        part = history.replay(cut)
    finally:
        history._index_players = real
    return full, part


def test_possessions_are_not_halved():
    assert history.possessions(fga=88, fta=24, oreb=10, tov=14) == pytest.approx(103.4)


def test_team_ratings_find_good_offense_and_bad_defense(replayed):
    r = replayed[0][1].team_ratings()
    assert r.off.idxmax() == "BOS" and r.off["BOS"] > 4
    assert r["def"].idxmin() == "MIL" and r["def"]["MIL"] < -4  # positive = good


def test_features_use_only_earlier_games(replayed):
    (full, _), (part, _) = replayed
    same = full[full.game_id.isin(part.game_id)].reset_index(drop=True)
    pd.testing.assert_frame_equal(same, part.reset_index(drop=True))


def test_back_to_back_is_zero_off_days():
    s = history.State(cfg=history.RatingConfig(), last_game={"BOS": "2026-01-10"})
    assert [s.rest_days("BOS", d) for d in ("2026-01-11", "2026-01-12", "2026-01-20")] == [0, 1, 3]


def test_rest_counts_scheduled_games():
    games = pd.DataFrame([("BOS", "NY", "2026-12-26", "STATUS_SCHEDULED"), ("LAL", "BOS", "2026-12-29", "STATUS_SCHEDULED"),
                          ("BOS", "MIA", "2026-12-28", "STATUS_POSTPONED")], columns=["home", "away", "date", "status"])
    s = history.State(cfg=history.RatingConfig(), last_game={"BOS": "2026-12-23"},
                      upcoming=history.upcoming_dates(games))
    assert [s.rest_days("BOS", d) for d in ("2026-12-24", "2026-12-26", "2026-12-27", "2026-12-29")] == [0, 2, 0, 2]


def test_minutes_fit_keeps_starters_and_fills_from_bench():
    deep = history.fit_minutes({i: m for i, m in enumerate([36, 34, 32, 30, 28, 26, 24, 22, 20, 18, 16])})
    assert sum(deep.values()) == pytest.approx(240)
    assert deep[0] > 34 and deep[10] < 12
    thin = history.fit_minutes({i: m for i, m in enumerate([36, 34, 30, 20, 18, 16, 14, 12])})
    assert sum(thin.values()) == pytest.approx(240)
    assert thin[0] < 39 and thin[7] > 18
    assert history.fit_minutes({}) == {}


def test_absent_player_changes_lineup(replayed):
    st = replayed[0][1]
    star = TEAMS.index("BOS") * 100
    mins = st.expected_minutes("BOS", out={star})
    assert star not in mins and sum(mins.values()) == pytest.approx(240)
    assert st.baseline_minutes("BOS")[star] == pytest.approx(36, abs=0.1)


def test_season_opener_uses_last_seasons_team(replayed):
    st = replayed[0][1].snapshot()
    st.season += 1
    star = TEAMS.index("BOS") * 100
    assert st.roster("BOS") == []
    mins = st.expected_minutes("BOS")
    assert star in mins and sum(mins.values()) == pytest.approx(240)
    assert np.abs(st.lineup_delta("BOS", mins)).max() < 2  # an empty lineup gives about 24
    assert star not in st.expected_minutes("BOS", out={star})


def test_dnt_files_and_defensive_sign(replayed, tmp_path):
    st = replayed[0][1]
    pd.DataFrame({"season": 2027, "date": "2026-12-25", "team_alias": TEAMS, "ortg": 1.0, "drtg": 2.0}
                 ).to_csv(tmp_path / "t.csv", index=False)
    good, bench = "BOS Player A", "BOS Player I"
    pd.DataFrame({"name": [good, bench, "Nobody Known"], "team": ["BOS", "BOS", "NYK"], "p_mpg": [36, 5, 30],
                  "oepm": [0.0, 0.0, 0.0], "depm": [5.0, 0.0, 0.0]}).to_csv(tmp_path / "e.csv", index=False)
    folder = tmp_path / "dnt"
    assert len(sources.import_ratings([tmp_path / "e.csv", tmp_path / "t.csv"], folder)) == 2
    src = sources.DunksAndThreesSource(st, folder=folder)
    star = TEAMS.index("BOS") * 100
    _, d = src.lineup("BOS", st.expected_minutes("BOS", out={star}))
    assert d == pytest.approx(-36 / 48 * 5, abs=0.05)  # losing a good defender hurts
    assert list(src.unmatched.name) == ["Nobody Known"]
    # A worse opposing defense must raise the score.
    p = model.Params.load()
    a, _ = model.predict(src, "NY", "BOS", "2026-02-01", params=p)
    b, _ = model.predict(src, "NY", "BOS", "2026-02-01", params=p, out={star})
    assert b.eff_home > a.eff_home


def test_import_rejects_other_files(tmp_path):
    pd.DataFrame({"x": [1]}).to_csv(tmp_path / "x.csv", index=False)
    with pytest.raises(ValueError, match="not a DunksAndThrees"):
        sources.import_ratings([tmp_path / "x.csv"], tmp_path / "out")


def test_home_edge_is_not_doubled(replayed):
    src = sources.BoxScoreSource(replayed[0][1])
    p = model.Params.load()
    n, _ = model.predict(src, "BOS", "NY", "2026-03-01", neutral=True, params=p)
    h, _ = model.predict(src, "BOS", "NY", "2026-03-01", params=p)
    edge = (h.eff_home - h.eff_away) - (n.eff_home - n.eff_away)
    assert edge == pytest.approx(2 * p.context["home"])
    assert 1 < edge < 3


def test_simulation_center_spread_and_no_ties():
    g = sim.GameInput("BOS", "NY", 115, 110, 100)
    r = sim.simulate(g, COV, 40_000, seed=1)
    assert r.margin.mean() == pytest.approx(5, abs=0.4)
    assert 12.5 < r.margin.std() < 15.5     # the spec's method gives about 24
    assert (r.margin != 0).all()
    assert np.array_equal(sim.simulate(g, COV, 500, seed=3).margin, sim.simulate(g, COV, 500, seed=3).margin)


def test_market_probabilities_and_pushes():
    g = sim.GameInput("BOS", "NY", 0, 0, 0)
    r = sim.SimResult(g, np.array([110, 105, 100, 100]), np.array([100, 100, 95, 101]))  # +10 +5 +5 -1
    m = {(x["market"], x["side"]): x for x in sim.markets(r, spread=-5, total=205, odds={"home_ml": -150})}
    assert m["spread", "BOS"]["win"] == 0.25 and m["spread", "BOS"]["push"] == 0.5
    assert m["spread", "NY"]["win"] == 0.25 and m["spread", "NY"]["line"] == 5
    assert m["total", "over"]["win"] == 0.25 and m["total", "over"]["push"] == 0.25
    assert m["moneyline", "BOS"]["ev"] == pytest.approx(0.75 * 100 / 150 - 0.25)
    assert m["moneyline", "NY"]["ev"] is None  # no price given


def test_odds():
    assert sim.payout(-110) == pytest.approx(0.909, abs=1e-3)
    assert sim.payout(150) == 1.5
    assert sim.fair_odds(0.6) == -150 and sim.fair_odds(0.4) == 150 and sim.fair_odds(1.0) is None
    assert sim.expected_value(0.5, 0.1, 100) == pytest.approx(0.1)


def test_scoring_drift_shrinks_and_forgets():
    assert model.scoring_drift(np.array([])) == 0
    assert model.scoring_drift(np.full(150, 4.0)) == pytest.approx(2.0)
    assert model.scoring_drift(np.r_[np.full(500, 9.0), np.zeros(150)]) == 0


def test_params_round_trip(tmp_path):
    p = model.Params.load()
    p.save(tmp_path / "p.json")
    assert json.loads((tmp_path / "p.json").read_text()) == json.loads(model.PARAMS_PATH.read_text())


def test_teams():
    assert normalize("gsw") == "GS" and normalize("NYK") == "NY"
    assert zones_west("BOS", "LAL") == 3 and zones_west("LAL", "BOS") == -3
    with pytest.raises(ValueError):
        normalize("XXX")


def test_store_months():
    assert list(store._months((2025, 11), (2026, 2))) == [(2025, 11), (2025, 12), (2026, 1), (2026, 2)]
