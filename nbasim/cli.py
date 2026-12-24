"""Command line: python -m nbasim sync | export | import-ratings | today | game | fit | backtest"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from . import backtest, espn, export, history, model, sim, sources, store
from .engine import Engine, injured
from .teams import normalize


def _today() -> str:
    return datetime.now(espn.EASTERN).date().isoformat()


def _odds(o) -> str:
    return "-" if o is None else f"{o:+.0f}"


def _header(e: Engine) -> None:
    print(e.source.describe())
    if isinstance(e.source, sources.DunksAndThreesSource) and e.source.age_days() > 2:
        print(f"WARNING: these files are {e.source.age_days()} days old. Download and import new ones.")


def cmd_sync(a):
    r = store.sync()
    print(f"Fetched {r['fetched']} games, {len(r['failed'])} failed")
    for g, why in r["failed"][:10]:
        print(f"  {g}: {why}")


def cmd_export(a):
    d = export.export(a.file, _today())
    print(f"Saved {a.file}: {len(d['games'])} games, {len(d['players'])} players, results through {d['through']}")


def cmd_import(a):
    for p in sources.import_ratings(a.files):
        print(f"Saved {p}")


def cmd_today(a):
    e, day = Engine(a.source), a.date or _today()
    _header(e)
    out, unsure = injured()
    print(f"\n{day}\n{'game':<12}{'margin':>8}{'total':>8}{'home win':>10}{'line':>7}{'o/u':>8}   out")
    for g in e.schedule(day):
        r, d = e.simulate(g["home"], g["away"], day, neutral=bool(g["neutral"]), out=out, seed=g["game_id"])
        s, l = r.summary(), espn.fetch_lines(g["game_id"]) or {}
        rotation = [p for t in (g["away"], g["home"]) for p in e.state.roster(t)
                    if e.state.minutes_when_active(p) >= history.ROTATION_MIN]
        gone = [e.player_name(p) for p in rotation if p in out]
        gone += [e.player_name(p) + "?" for p in rotation if p in unsure]
        print(f"{g['away'] + ' @ ' + g['home']:<12}{s['margin']['mean']:>+8.1f}{s['total']['mean']:>8.1f}"
              f"{s['home_win']:>10.1%}{-l['spread'] if l else float('nan'):>+7.1f}"
              f"{l.get('total', float('nan')):>8.1f}   {', '.join(gone)}")
    print("\nmargin and line are home minus away: +5 means the home team by 5."
          "\nNames with ? are listed as day-to-day and are simulated as playing.")


def cmd_game(a):
    e, day = Engine(a.source), a.date or _today()
    _header(e)
    home, away = normalize(a.home), normalize(a.away)
    out = set() if a.ignore_injuries else injured()[0]
    out |= {e.find_player(x, (home, away)) for x in a.out}
    out -= {e.find_player(x, (home, away)) for x in a.play}
    r, d = e.simulate(home, away, day, neutral=a.neutral, out=out, n=a.sims, seed=a.seed)
    s = r.summary()
    print(f"\n{away} at {home}, {day}, {a.sims:,} simulations")
    print(f"  Average score  {home} {s['home_pts']['mean']:.1f}, {away} {s['away_pts']['mean']:.1f}")
    for t in (home, away):
        x = d[t]
        print(f"  {t:<5} offense {x['off']:+.1f}, defense {x['def']:+.1f}, lineup {x['lineup_off']:+.1f}/"
              f"{x['lineup_def']:+.1f}, home+rest {x['context']:+.1f}, off days {x['rest_days']}")
        gone = [e.player_name(p) for p in e.state.roster(t) if p in out]
        print(f"        out: {', '.join(gone) or 'none'}")
    print(f"\n  {'market':<14}{'side':<7}{'line':>7}{'win':>8}{'push':>7}{'fair':>7}{'odds':>7}{'EV':>8}")
    odds = {k: getattr(a, k) for k in ("home_ml", "away_ml") if getattr(a, k)}
    for m in sim.markets(r, spread=a.spread, total=a.total, home_total=a.home_total,
                         away_total=a.away_total, odds=odds):
        line = "" if m["line"] is None else f"{m['line']:g}"
        ev = "" if m["ev"] is None else f"{m['ev']:+.1%}"
        print(f"  {m['market']:<14}{m['side']:<7}{line:>7}{m['win']:>8.1%}{m['push']:>7.1%}"
              f"{_odds(m['fair_odds']):>7}{_odds(m['odds']):>7}{ev:>8}")


def cmd_fit(a):
    f, _ = history.replay(store.load())
    p = model.fit(f, a.seasons)
    p.save()
    print(f"Fitted on {p.fit_info['games']} games, saved {model.PARAMS_PATH}")


def cmd_backtest(a):
    data = store.load()
    f, _ = history.replay(data)
    p = model.Params.load()
    if a.season in p.fit_info["seasons"]:
        print("WARNING: the model was fitted on this season, so this is not a fair test.")
    b = backtest.run(f, data["lines"], p, a.season)
    print(json.dumps(backtest.score(b), indent=2, default=float))
    print(backtest.calibration(b).round(3).to_string())


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nbasim", description="NBA game simulations")
    sub = ap.add_subparsers(required=True)

    def add(name, fn, help):
        p = sub.add_parser(name, help=help)
        p.set_defaults(fn=fn)
        return p

    add("sync", cmd_sync, "download new results, box scores and lines")
    add("import-ratings", cmd_import, "import downloaded DunksAndThrees CSVs").add_argument(
        "files", nargs="+", type=Path)
    add("export", cmd_export, "write the browser app's data").add_argument("file", type=Path)
    t = add("today", cmd_today, "simulate every game on a date")
    g = add("game", cmd_game, "simulate one matchup")
    for p in (t, g):
        p.add_argument("--source", choices=["box", "dnt"], default="box")
        p.add_argument("--date", help="YYYY-MM-DD, default today")
    g.add_argument("away")
    g.add_argument("home")
    for k in ("spread", "total", "home-total", "away-total", "home-ml", "away-ml"):
        g.add_argument(f"--{k}", type=float, help="home line, e.g. --spread=-5.5" if k == "spread" else None)
    g.add_argument("--out", action="append", default=[], metavar="NAME", help="also sit this player")
    g.add_argument("--play", action="append", default=[], metavar="NAME", help="play someone listed as out")
    g.add_argument("--ignore-injuries", action="store_true")
    g.add_argument("--neutral", action="store_true")
    g.add_argument("--sims", type=int, default=10_000)
    g.add_argument("--seed", type=int)
    add("fit", cmd_fit, "refit adjustments").add_argument("--seasons", type=int, nargs="+", default=[2025, 2026])
    add("backtest", cmd_backtest, "score a season against betting lines").add_argument(
        "--season", type=int, default=2027)
    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except (ValueError, FileNotFoundError) as err:
        ap.exit(1, f"{err}\n")
