"""Team reference data, keyed by ESPN abbreviation."""

# Spec TEAM_TIMEZONES, with ESPN's abbreviations (GS, NO, NY, SA, UTAH, WSH).
TIMEZONES = {
    "ATL": "ET", "BOS": "ET", "BKN": "ET", "CHA": "ET", "CHI": "CT",
    "CLE": "ET", "DAL": "CT", "DEN": "MT", "DET": "ET", "GS": "PT",
    "HOU": "CT", "IND": "ET", "LAC": "PT", "LAL": "PT", "MEM": "CT",
    "MIA": "ET", "MIL": "CT", "MIN": "CT", "NO": "CT", "NY": "ET",
    "OKC": "CT", "ORL": "ET", "PHI": "ET", "PHX": "MT", "POR": "PT",
    "SAC": "PT", "SA": "CT", "TOR": "ET", "UTAH": "MT", "WSH": "ET",
}
TEAMS = sorted(TIMEZONES)
_EAST_TO_WEST = {"ET": 0, "CT": 1, "MT": 2, "PT": 3}

_ALIASES = {"GSW": "GS", "NOP": "NO", "NYK": "NY", "SAS": "SA", "UTA": "UTAH",
            "WAS": "WSH", "BRK": "BKN", "PHO": "PHX", "CHO": "CHA"}


def normalize(abbr: str) -> str:
    """Accept common abbreviations (GSW, NYK, ...) and return ESPN's."""
    a = abbr.strip().upper()
    a = _ALIASES.get(a, a)
    if a not in TIMEZONES:
        raise ValueError(f"Unknown team {abbr!r}. Use one of: {', '.join(TEAMS)}")
    return a


def zones_west(team: str, venue_team: str) -> int:
    """Time zones travelled west (+) or east (-) from a team's home to the venue."""
    return _EAST_TO_WEST[TIMEZONES[venue_team]] - _EAST_TO_WEST[TIMEZONES[team]]
