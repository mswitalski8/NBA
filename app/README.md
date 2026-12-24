# Sims app

A page for running the model in the browser: pick a game or any matchup, sit players, set minutes,
enter lines, and load DunksAndThrees files. It is published as a private Claude artifact.

| File | Purpose |
|---|---|
| `engine.js` | The model's prediction and simulation steps. `tests/test_app.py` checks it against Python |
| `app.js`, `index.html` | The page |

## Saved data

The page reads the artifact's private database, never this repository.

| Document | Written by | Holds |
|---|---|---|
| `league/state` | `python -m nbasim export` | Ratings from box scores, rotations, schedule, injuries, lines |
| `files/<kind>_<date>` | The page | Which DunksAndThrees files are loaded |
| `ratings/<kind>_<date>` | The page | The CSV text of each file |

Only the page's owner can read these. Do not commit DunksAndThrees files.

## Refreshing games, injuries and lines

```
python -m nbasim sync
python -m nbasim export data/league.json    # then save it as league/state
```

If `model.py`, `sources.py` or `sim.py` changes, change `engine.js` to match and run `pytest`.
