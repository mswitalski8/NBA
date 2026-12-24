# nbasim

Simulates NBA games: spreads, totals, team totals and moneylines.

```
pip install -e ".[dev]"
python -m nbasim sync                     # results, box scores, lines (first run about 7 minutes)
python -m nbasim today                    # every game today, with current injuries
python -m nbasim game DEN GS --spread=-2.5 --total=235.5 --out "Curry"
python -m nbasim backtest                 # score this season against betting lines
pytest
```

`game` takes the away team first. `--spread` is the home team's line.

## DunksAndThrees ratings

Download the team ratings and EPM CSVs from the site by hand, then:

```
python -m nbasim import-ratings "DunksAndThrees Team Ratings.csv" "EPM data.csv"
python -m nbasim today --source dnt
```

Files are kept in `data/`, which git ignores. Do not commit them: the site's terms do not allow it.
The EPM file has no date inside, so its age is taken from the file's modified time.

## Layout

| File | Purpose |
|---|---|
| `espn.py`, `store.py` | Read ESPN's public feeds into SQLite (`data/nba.db`, or `NBASIM_DB`) |
| `history.py` | Ratings, rotations and rest, using only games before each date |
| `sources.py` | Interchangeable ratings: box scores or DunksAndThrees files |
| `model.py`, `params.json` | Fitted adjustments and expected scores |
| `sim.py` | Monte Carlo simulation, market probabilities, expected value |
| `engine.py` | Single entry point for an app |
| `export.py` | Writes the browser app's data (`python -m nbasim export FILE`) |
| `backtest.py` | Scoring against betting lines |

See `docs/SPEC_CHANGES.md` for departures from the spec and `docs/BACKTEST.md` for accuracy.
