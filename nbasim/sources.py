"""Interchangeable team and player ratings.

Every source gives, per team, offense and defense in points per 100 possessions
versus league average, where positive is GOOD for both, plus the value of a
change in lineup. Tempo and rotations always come from box scores.
"""
from __future__ import annotations

import re
import shutil
import unicodedata
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from .history import State
from .model import Params
from .store import DB_PATH
from .teams import TIMEZONES, normalize

DNT_DIR = DB_PATH.parent / "dunksandthrees"


class BoxScoreSource:
    """Ratings calculated from ESPN box scores."""
    name = "box scores"

    def __init__(self, state: State, params: Params | None = None):
        self.state, self.params = state, params or Params.load()
        self._r = state.team_ratings()
        self.league_eff = self._r.attrs["league_eff"]

    def level(self, p: Params) -> float:
        return p.level

    def team(self, t: str) -> tuple[float, float, float]:
        return tuple(float(v) for v in self._r.loc[t, ["off", "def", "tempo"]])

    def lineup(self, t: str, minutes: dict[int, float]) -> tuple[float, float]:
        return self.params.lineup_values(self.state.lineup_delta(t, minutes))

    def describe(self) -> str:
        return f"Ratings: box scores through {max(self.state.last_game.values())}"


class DunksAndThreesSource(BoxScoreSource):
    """Ratings from the two CSV files a subscriber downloads by hand.

    Team file: ortg and drtg are points versus average, positive drtg = good.
    EPM file: oepm and depm, positive depm = good (the spec has this reversed).
    """
    name = "DunksAndThrees"

    def __init__(self, state: State, params: Params | None = None, folder: Path = DNT_DIR):
        super().__init__(state, params)
        team_file, epm_file = newest(folder, "teams"), newest(folder, "epm")
        if not team_file or not epm_file:
            raise FileNotFoundError(f"No DunksAndThrees files in {folder}. Run: nbasim import-ratings FILE FILE")
        t = pd.read_csv(team_file)
        t.index = t.team_alias.map(normalize)
        if set(t.index) != set(TIMEZONES):
            raise ValueError(f"{team_file.name} does not list all 30 teams")
        self._dnt = t
        self.teams_date = date.fromisoformat(str(t.date.max()))
        self.epm_date = date.fromisoformat(epm_file.stem.split("_")[1])
        e = pd.read_csv(epm_file)
        e["key"] = e.name.map(name_key)
        e = e.drop_duplicates("key", keep="first")
        by_name = {}
        for pid, n in state.names.items():
            if state.last_seen[pid] == state.season:
                by_name.setdefault(name_key(n), pid)
        e["pid"] = e.key.map(by_name)
        self.unmatched = e[e.pid.isna()][["name", "team", "p_mpg"]]
        m = e.dropna(subset="pid")
        self.epm = {int(i): (float(o), float(d)) for i, o, d in zip(m.pid, m.oepm, m.depm)}
        bench = e[e.p_mpg < 12]
        self.default = (float(bench.oepm.mean()), float(bench.depm.mean()))

    def level(self, p: Params) -> float:
        return p.level_no_lineup

    def team(self, t: str) -> tuple[float, float, float]:
        return float(self._dnt.ortg[t]), float(self._dnt.drtg[t]), super().team(t)[2]

    def lineup(self, t: str, minutes: dict[int, float]) -> tuple[float, float]:
        base = self.state.baseline_minutes(t)
        off = deff = 0.0
        for p in set(base) | set(minutes):
            share = (minutes.get(p, 0.0) - base.get(p, 0.0)) / 48
            o, d = self.epm.get(p, self.default)
            off += share * o
            deff += share * d
        return off, deff

    def describe(self) -> str:
        return (f"Ratings: DunksAndThrees, team ratings dated {self.teams_date}, "
                f"player EPM imported {self.epm_date}")

    def age_days(self, today: date | None = None) -> int:
        return ((today or date.today()) - min(self.teams_date, self.epm_date)).days


def name_key(name: str) -> str:
    """Match names across sites: ignore accents, punctuation and Jr./III."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", "", s.replace("-", " "))
    return re.sub(r" (jr|sr|ii|iii|iv|v)$", "", s.strip())


def newest(folder: Path, kind: str) -> Path | None:
    files = sorted(Path(folder).glob(f"{kind}_*.csv"))
    return files[-1] if files else None


def import_ratings(paths: list[Path], folder: Path = DNT_DIR) -> list[Path]:
    """Copy downloaded CSVs into the data folder, recognizing each by its columns."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    saved = []
    for path in map(Path, paths):
        cols = set(pd.read_csv(path, nrows=1).columns)
        if {"team_alias", "ortg", "drtg", "date"} <= cols:
            stamp = str(pd.read_csv(path).date.max())
            kind = "teams"
        elif {"name", "oepm", "depm", "p_mpg"} <= cols:
            # This file carries no date, so use when it was downloaded.
            stamp = datetime.fromtimestamp(path.stat().st_mtime).date().isoformat()
            kind = "epm"
        else:
            raise ValueError(f"{path.name} is not a DunksAndThrees team ratings or EPM file")
        dest = folder / f"{kind}_{stamp}.csv"
        shutil.copyfile(path, dest)
        saved.append(dest)
    return saved
