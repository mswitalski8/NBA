"""SQLite storage and the sync job that fills it from ESPN."""
from __future__ import annotations

import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

import pandas as pd

from . import espn

DB_PATH = Path(os.environ.get("NBASIM_DB", Path(__file__).parent.parent / "data" / "nba.db"))
FIRST_MONTH = (2023, 10)  # 2023-24 is only used to warm up ratings

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
  game_id INTEGER PRIMARY KEY, tipoff_utc TEXT, date TEXT, season INTEGER,
  season_type INTEGER, neutral INTEGER, home TEXT, away TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS team_box (
  game_id INTEGER, team TEXT, pts INTEGER, fga INTEGER, fta INTEGER,
  oreb INTEGER, tov INTEGER, minutes INTEGER, PRIMARY KEY (game_id, team));
CREATE TABLE IF NOT EXISTS player_box (
  game_id INTEGER, team TEXT, player_id INTEGER, name TEXT, min INTEGER,
  pts INTEGER, fgm INTEGER, fga INTEGER, tpm INTEGER, tpa INTEGER, ftm INTEGER,
  fta INTEGER, oreb INTEGER, dreb INTEGER, ast INTEGER, tov INTEGER, stl INTEGER,
  blk INTEGER, pf INTEGER, plus_minus INTEGER, PRIMARY KEY (game_id, player_id));
CREATE TABLE IF NOT EXISTS lines (
  game_id INTEGER PRIMARY KEY, book TEXT, spread REAL, total REAL, home_ml REAL,
  away_ml REAL, home_spread_odds REAL, away_spread_odds REAL, over_odds REAL,
  under_odds REAL, open_spread REAL, close_spread REAL, open_total REAL, close_total REAL);
"""


def connect(path: Path | str = DB_PATH) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con


def _save(con: sqlite3.Connection, table: str, rows: list[dict]) -> None:
    if rows:
        cols = list(rows[0])
        con.executemany(
            f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) "
            f"VALUES ({','.join(':' + c for c in cols)})", rows)


def _months(start: tuple[int, int], end: tuple[int, int]):
    y, m = start
    while (y, m) <= end:
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def sync(path: Path | str = DB_PATH, today: date | None = None, workers: int = 8) -> dict:
    """Bring the database up to date. Safe to re-run: only missing games are fetched."""
    today = today or date.today()
    con = connect(path)
    last = con.execute("SELECT MAX(date) FROM games WHERE status='STATUS_FINAL'").fetchone()[0]
    start = (int(last[:4]), int(last[5:7])) if last else FIRST_MONTH
    end = (today.year + (today.month == 12), today.month % 12 + 1)
    for y, m in _months(start, end):
        if 7 <= m <= 9:
            continue
        fresh = espn.fetch_schedule(y, m)
        # Drop games that were postponed out of this month before saving it again.
        con.execute("DELETE FROM games WHERE date LIKE ? AND status!='STATUS_FINAL'", (f"{y}-{m:02d}-%",))
        _save(con, "games", fresh)
    con.commit()

    need = [r[0] for r in con.execute(
        "SELECT game_id FROM games WHERE status='STATUS_FINAL' "
        "AND game_id NOT IN (SELECT game_id FROM team_box)")]
    failed = []
    with ThreadPoolExecutor(workers) as pool:
        jobs = {pool.submit(lambda g: (espn.fetch_box(g), espn.fetch_lines(g)), g): g for g in need}
        for n, job in enumerate(as_completed(jobs), 1):
            try:
                box, line = job.result()
            except Exception as e:  # one bad game must not stop the sync
                failed.append((jobs[job], repr(e)))
                continue
            if box is None:
                failed.append((jobs[job], "no box score"))
                continue
            _save(con, "team_box", box["teams"])
            _save(con, "player_box", box["players"])
            _save(con, "lines", [line] if line else [])
            if n % 200 == 0:
                con.commit()
                print(f"  {n}/{len(need)} games", flush=True)
    con.commit()
    con.close()
    return {"fetched": len(need) - len(failed), "failed": failed}


def load(path: Path | str = DB_PATH) -> dict[str, pd.DataFrame]:
    con = connect(path)
    out = {t: pd.read_sql(f"SELECT * FROM {t}", con) for t in ("games", "team_box", "player_box", "lines")}
    con.close()
    out["games"] = out["games"].sort_values(["date", "tipoff_utc", "game_id"], ignore_index=True)
    return out
