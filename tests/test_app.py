"""The browser engine must give the same numbers as the Python model."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nbasim import export, model, sim, sources
from nbasim.teams import TEAMS
from test_nbasim import replayed  # noqa: F401  (fixture)

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
RUNNER = Path(__file__).with_name("app_runner.cjs")
DAY = "2026-02-01"


def run_js(**payload):
    r = subprocess.run(["node", RUNNER], input=json.dumps(payload), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def close(js, game):
    assert js["eff_home"] == pytest.approx(game.eff_home, abs=1e-3)
    assert js["eff_away"] == pytest.approx(game.eff_away, abs=1e-3)
    assert js["tempo"] == pytest.approx(game.tempo, abs=1e-3)


@pytest.fixture(scope="module")
def league(replayed):  # noqa: F811
    st, p = replayed[0][1], model.Params.load()
    none = pd.DataFrame(columns=["game_id", "tipoff_utc", "date", "home", "away", "neutral", "status"])
    return st, p, export.build(st, p, 3.0, none, DAY)


def test_box_ratings_match(league):
    st, p, state = league
    src, star = sources.BoxScoreSource(st, p), TEAMS.index("BOS") * 100
    js = run_js(state=state, games=[
        dict(home="BOS", away="NY", date=DAY),
        dict(home="MIL", away="BOS", date=DAY, neutral=True, awayLineup=dict(out=[star], fixed=[]))])
    close(js[0], model.predict(src, "BOS", "NY", DAY, params=p, drift=3.0)[0])
    close(js[1], model.predict(src, "MIL", "BOS", DAY, neutral=True, out={star}, params=p, drift=3.0)[0])


def test_dunksandthrees_files_match(league, tmp_path):
    st, p, state = league
    t = pd.DataFrame({"date": DAY, "team_alias": TEAMS, "ortg": range(30), "drtg": [x / 3 for x in range(30)]})
    names = [f"{x} Player {c}" for x in TEAMS for c in "ABCDEFGH"] + [f"Nobody Known {'x' * i}" for i in range(80)]
    e = pd.DataFrame({"name": names, "team": "X", "p_mpg": [i % 37 for i in range(len(names))],
                      "oepm": [i % 11 - 5 for i in range(len(names))], "depm": [i % 7 - 3 for i in range(len(names))]})
    t.to_csv(tmp_path / "t.csv", index=False)
    e.to_csv(tmp_path / "e.csv", index=False)
    sources.import_ratings([tmp_path / "t.csv", tmp_path / "e.csv"], tmp_path / "dnt")
    src = sources.DunksAndThreesSource(st, p, folder=tmp_path / "dnt")
    star = TEAMS.index("BOS") * 100
    js = run_js(state=state, teams=(tmp_path / "t.csv").read_text(), epm=(tmp_path / "e.csv").read_text(),
                games=[dict(home="BOS", away="NY", date=DAY, homeLineup=dict(out=[star], fixed=[]))])
    close(js[0], model.predict(src, "BOS", "NY", DAY, out={star}, params=p, drift=3.0)[0])


def test_hand_set_minutes(league):
    st, p, state = league
    star = TEAMS.index("BOS") * 100
    js = run_js(state=state, games=[dict(home="BOS", away="NY", date=DAY,
                                         homeLineup=dict(out=[], fixed=[[star, 20]]))])[0]
    mins = {int(k): v for k, v in js["minutes"].items()}
    assert mins[star] == pytest.approx(20) and sum(mins.values()) == pytest.approx(240)
    close(js, model.predict(sources.BoxScoreSource(st, p), "BOS", "NY", DAY, minutes={"BOS": mins},
                            params=p, drift=3.0)[0])


def test_simulated_scores_match(league):
    st, p, state = league
    g = model.predict(sources.BoxScoreSource(st, p), "BOS", "NY", DAY, params=p, drift=3.0)[0]
    py = sim.simulate(g, np.array(p.cov), 200_000, 1)
    js = run_js(state=state, games=[dict(home="BOS", away="NY", date=DAY, n=200_000)])[0]
    for key, values in (("margin", py.margin), ("total", py.total)):
        assert js[key]["mean"] == pytest.approx(values.mean(), abs=0.2)
        assert js[key]["sd"] == pytest.approx(values.std(), abs=0.15)
    assert js["win"]["over"] == pytest.approx((py.margin > 0).mean(), abs=0.006)
    assert js["win"]["push"] == 0


def test_rest_counts_upcoming_games(league):
    st, p, _ = league
    games = pd.DataFrame([dict(game_id=1, tipoff_utc=DAY, date=DAY, home="BOS", away="NY", neutral=0,
                               status="STATUS_SCHEDULED")])
    state = export.build(st, p, 0.0, games, DAY)
    js = run_js(state=state, games=[dict(home="BOS", away="MIL", date="2026-02-02")])[0]
    assert js["rest"][0] == 0
