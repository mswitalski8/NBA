"""Read schedules, box scores, betting lines and injuries from ESPN's public feeds.

The feeds are unofficial, so parsing is kept here and nothing else in the
package depends on their format.
"""
from __future__ import annotations

import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from .teams import TIMEZONES

SITE = "https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba"
CORE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba"
EASTERN = ZoneInfo("America/New_York")


def _get(url: str, params: dict | None = None, tries: int = 4) -> dict | None:
    """GET JSON. Returns None on 404; retries anything else, then raises."""
    for attempt in range(tries):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError):
            if attempt == tries - 1:
                raise
            time.sleep(2 ** attempt)


def fetch_schedule(year: int, month: int) -> list[dict]:
    """All games in one calendar month (the feed rejects arbitrary date ranges)."""
    data = _get(f"{SITE}/scoreboard", {"dates": f"{year}{month:02d}", "limit": 500})
    games = []
    for e in data["events"]:
        c = e["competitions"][0]
        side = {t["homeAway"]: t for t in c["competitors"]}
        home, away = (side[s]["team"].get("abbreviation") for s in ("home", "away"))
        # 1 = preseason. All-Star teams are not in TIMEZONES.
        if e["season"]["type"] == 1 or home not in TIMEZONES or away not in TIMEZONES:
            continue
        tip = datetime.fromisoformat(e["date"].replace("Z", "+00:00"))
        games.append({
            "game_id": int(e["id"]), "tipoff_utc": tip.isoformat(),
            "date": tip.astimezone(EASTERN).date().isoformat(),
            "season": e["season"]["year"], "season_type": e["season"]["type"],
            "neutral": int(c.get("neutralSite", False)),
            "home": home, "away": away,
            "status": c["status"]["type"]["name"],
        })
    return games


def _pair(text: str) -> tuple[int, int]:
    made, att = text.split("-")
    return int(made), int(att)


def fetch_box(game_id: int) -> dict | None:
    """Team and player box score, or None if it is missing or incomplete."""
    d = _get(f"{SITE}/summary", {"event": game_id})
    if not d or not d.get("boxscore", {}).get("players"):
        return None
    comp = d["header"]["competitions"][0]
    line = {t["team"]["id"]: t for t in comp["competitors"]}
    teams, players = [], []
    for t in d["boxscore"]["teams"]:
        s = {x["name"]: x["displayValue"] for x in t["statistics"]}
        if "fieldGoalsMade-fieldGoalsAttempted" not in s:
            return None
        info = line[t["team"]["id"]]
        teams.append({
            "game_id": game_id, "team": t["team"]["abbreviation"],
            "pts": int(info["score"]),
            "fga": _pair(s["fieldGoalsMade-fieldGoalsAttempted"])[1],
            "fta": _pair(s["freeThrowsMade-freeThrowsAttempted"])[1],
            "oreb": int(s["offensiveRebounds"]),
            "tov": int(s.get("totalTurnovers", s["turnovers"])),
            "minutes": 48 + 5 * (len(info["linescores"]) - 4),
        })
    for t in d["boxscore"]["players"]:
        block = t["statistics"][0]
        for a in block["athletes"]:
            if a["didNotPlay"] or not a["stats"]:
                continue
            s = dict(zip(block["keys"], a["stats"]))
            if not s["minutes"].isdigit() or int(s["minutes"]) == 0:
                continue
            fgm, fga = _pair(s["fieldGoalsMade-fieldGoalsAttempted"])
            tpm, tpa = _pair(s["threePointFieldGoalsMade-threePointFieldGoalsAttempted"])
            ftm, fta = _pair(s["freeThrowsMade-freeThrowsAttempted"])
            players.append({
                "game_id": game_id, "team": t["team"]["abbreviation"],
                "player_id": int(a["athlete"]["id"]), "name": a["athlete"]["displayName"],
                "min": int(s["minutes"]), "pts": int(s["points"]),
                "fgm": fgm, "fga": fga, "tpm": tpm, "tpa": tpa, "ftm": ftm, "fta": fta,
                "oreb": int(s["offensiveRebounds"]), "dreb": int(s["defensiveRebounds"]),
                "ast": int(s["assists"]), "tov": int(s["turnovers"]),
                "stl": int(s["steals"]), "blk": int(s["blocks"]),
                "pf": int(s["fouls"]), "plus_minus": int(s["plusMinus"]),
            })
    return {"teams": teams, "players": players}


def _num(node: dict | None, *path: str) -> float | None:
    for p in path:
        node = (node or {}).get(p)
    if node is None:
        return None
    try:
        return float(str(node).lower().lstrip("+ou"))
    except ValueError:
        return 100.0 if str(node).upper() == "EVEN" else None


def fetch_lines(game_id: int) -> dict | None:
    """Opening and closing line. Spreads are from the home side (-5 = home by 5)."""
    d = _get(f"{CORE}/events/{game_id}/competitions/{game_id}/odds")
    books = [b for b in (d or {}).get("items", [])
             if "live" not in b["provider"]["name"].lower()
             and b.get("spread") is not None and b.get("overUnder") is not None]
    if not books:
        return None
    b = min(books, key=lambda x: x["provider"].get("priority", 99))
    h, a = b.get("homeTeamOdds"), b.get("awayTeamOdds")
    return {
        "game_id": game_id, "book": b["provider"]["name"],
        "spread": b["spread"], "total": b["overUnder"],
        "home_ml": _num(h, "moneyLine"), "away_ml": _num(a, "moneyLine"),
        "home_spread_odds": _num(h, "spreadOdds"), "away_spread_odds": _num(a, "spreadOdds"),
        "over_odds": b.get("overOdds"), "under_odds": b.get("underOdds"),
        "open_spread": _num(h, "open", "pointSpread", "american"),
        "close_spread": _num(h, "close", "pointSpread", "american"),
        "open_total": _num(b.get("open"), "total", "american"),
        "close_total": _num(b.get("close"), "total", "american"),
    }


def fetch_injuries() -> list[dict]:
    """Current injury list: player_id, name, team name, status (Out / Day-To-Day)."""
    d = _get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries")
    out = []
    for t in d["injuries"]:
        for i in t["injuries"]:
            link = next((l["href"] for l in i["athlete"].get("links", []) if "/id/" in l["href"]), "")
            pid = link.split("/id/")[1].split("/")[0] if link else None
            out.append({"player_id": int(pid) if pid else None,
                        "name": i["athlete"]["displayName"],
                        "team": t["displayName"], "status": i["status"], "date": i["date"]})
    return out
