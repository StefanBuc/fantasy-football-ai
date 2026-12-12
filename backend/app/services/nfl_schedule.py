"""Load maintained nflverse schedules without nfl_data_py's retired download URL."""

from datetime import timedelta
from urllib.request import Request, urlopen

import pandas as pd

SCHEDULE_URL = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
REQUIRED_COLUMNS = {"season", "week", "game_type", "gameday", "gametime", "home_team", "away_team",
                    "home_score", "away_score", "result"}


def next_morning(kickoff):
    kickoff = pd.Timestamp(kickoff)
    eastern_date = kickoff.tz_convert("America/New_York").date() + timedelta(days=1)
    morning = pd.Timestamp(f"{eastern_date} 08:00").tz_localize("America/New_York").tz_convert("UTC")
    return max(kickoff + timedelta(hours=12), morning).to_pydatetime()


def load_schedules(seasons):
    seasons = list(seasons)
    if not seasons or any(not isinstance(season, int) or isinstance(season, bool) or season < 1999 for season in seasons):
        raise ValueError("Schedule seasons must be integer years from 1999 onward.")
    request = Request(SCHEDULE_URL, headers={"User-Agent": "FantasyFootballAI/1.0"})
    with urlopen(request, timeout=20) as response:
        schedule = pd.read_csv(response)
    if not REQUIRED_COLUMNS.issubset(schedule.columns):
        raise ValueError("NFL schedule is missing required game fields.")
    if not set(seasons).issubset(set(schedule.season.dropna())):
        raise ValueError("NFL schedule is not published for the requested season.")
    return schedule[schedule.season.isin(seasons)].copy()
