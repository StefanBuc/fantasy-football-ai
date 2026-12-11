"""ESPN scoring summaries paired with the real timestamps from the drives feed."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
import re
from time import time

import requests

from app.services.live_scores import fetch_games, game_cache
from app.services.prediction_history import normalize_team


def parse_scoring_plays(summary, event):
    drives = summary.get("drives") or {}
    times = {str(play.get("id")): play["wallclock"]
             for drive in [*(drives.get("previous") or []), drives.get("current") or {}]
             for play in drive.get("plays") or [] if play.get("wallclock")}
    plays = {}
    for play in summary.get("scoringPlays") or []:
        play_id = str(play.get("id") or "")
        stamp = play.get("wallclock") or times.get(play_id)
        kind = (play.get("scoringType") or {}).get("name")
        description = play.get("text") or ""
        if not play_id or not stamp or not description or kind not in {"field-goal", "touchdown"}:
            continue
        if kind == "field-goal":
            distance = re.search(r"\b(\d+)[\s-]*(?:yds?|yards?)\b", description, re.I)
            if not distance or int(distance[1]) < 40:
                continue
        try:
            moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            continue
        if moment.tzinfo is None:
            continue
        plays[play_id] = dict(id=f"{event}:{play_id}", at=moment.astimezone(timezone.utc).isoformat(),
                              kind=kind, description=description, team=(play.get("team") or {}).get("abbreviation"),
                              period=(play.get("period") or {}).get("number"), clock=(play.get("clock") or {}).get("displayValue"))
    return list(plays.values())


@lru_cache(maxsize=256)
def game_plays(event, bucket):
    response = requests.get("https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary",
                            params={"event": event}, timeout=(2, 5))
    response.raise_for_status()
    return parse_scoring_plays(response.json(), event)


def scoring_plays(season, week, teams):
    games = game_cache.get_or_create((season, week), lambda: fetch_games(season, week))
    events = {game["event_id"]: game["game_state"] for team in teams
              if (game := games.get(normalize_team(team), {})).get("event_id")
              and game["game_state"] in {"live", "final"}}
    plays = []
    incomplete = False
    if events:
        with ThreadPoolExecutor(max_workers=min(len(events), 4)) as pool:
            jobs = [pool.submit(game_plays, event, int(time()) // (30 if state == "live" else 21600))
                    for event, state in events.items()]
            for job in jobs:
                try:
                    plays.extend(job.result())
                except (requests.RequestException, ValueError):
                    incomplete = True
    return {"plays": sorted(plays, key=lambda p: (p["at"], p["id"])), "incomplete": incomplete}
