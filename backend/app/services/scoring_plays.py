"""Timestamped scoring plays and the ESPN athletes credited on each play."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
import re
from time import time

import requests

from app.services.live_scores import fetch_games, game_cache
from app.services.prediction_history import normalize_team


def resource_id(resource):
    value = (resource or {}).get("id") or (resource or {}).get("$ref", "").split("?")[0].rstrip("/").rsplit("/", 1)[-1]
    return int(value) if str(value).isdigit() else None


def touchdown_type(play_type, description, participants):
    # ESPN can append the extra-point or two-point play to the TD description.
    scoring_text = re.split(r"\s*\(|\b(?:two|2)[ -]point\b", description.lower(), maxsplit=1)[0]
    if re.search(r"intercept|fumble|return|blocked|defensive", f"{play_type} {scoring_text}"):
        return None
    for text in (play_type, scoring_text):
        if re.search(r"\b(?:pass(?:ing|ed)?|reception)\b", text):
            return "passing"
        if re.search(r"\b(?:rush(?:ing|ed)?|run|scramble[ds]?)\b", text):
            return "rushing"
    roles = {p.get("type") for p in participants}
    if roles & {"passer", "receiver"} and "rusher" not in roles:
        return "passing"
    if "rusher" in roles and not roles & {"passer", "receiver"}:
        return "rushing"
    return None


def parse_scoring_plays(records, event):
    plays = {}
    for play in records:
        play_id = str(play.get("id") or "")
        stamp = play.get("wallclock")
        kind = (play.get("scoringType") or {}).get("name")
        description = play.get("shortText") or play.get("text") or ""
        if not play.get("scoringPlay") or not play_id or not stamp or not description or kind not in {"field-goal", "touchdown"}:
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
        roles = {"kicker", "scorer"} if kind == "field-goal" else {"passer", "receiver", "rusher", "scorer", "returner", "fumbler"}
        participants = play.get("participants") or []
        def ids(credited_roles):
            return sorted({pid for participant in participants if participant.get("type") in credited_roles
                           and (pid := resource_id(participant.get("athlete"))) is not None})
        conversion = play.get("pointAfterAttempt") or {}
        extra = ids({"patScorer", "patPasser"}) if conversion.get("value") in (1, 2) else []
        play_type = (play.get("type") or {}).get("text", "").lower()
        defensive = kind == "touchdown" and any(word in play_type for word in
            ("interception", "punt return", "kickoff return", "blocked", "defensive", "fumble return"))
        plays[play_id] = dict(id=f"{event}:{play_id}", at=moment.astimezone(timezone.utc).isoformat(),
                              kind=kind, description=description, nfl_team_id=resource_id(play.get("team")),
                              athlete_ids=ids(roles), conversion_ids=extra, conversion_points=conversion.get("value"),
                              defense_score=defensive,
                              touchdown_type=touchdown_type(play_type, description, participants) if kind == "touchdown" else None,
                              period=(play.get("period") or {}).get("number"), clock=(play.get("clock") or {}).get("displayValue"))
    return list(plays.values())


@lru_cache(maxsize=256)
def game_plays(event, bucket):
    url = f"https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{event}/competitions/{event}/plays"
    records = []
    page = 1
    while True:
        response = requests.get(url, params={"limit": 400, "page": page}, timeout=(2, 5))
        response.raise_for_status()
        payload = response.json()
        records.extend(payload["items"])
        if page >= payload.get("pageCount", 1):
            return parse_scoring_plays(records, event)
        page += 1


def scoring_plays(season, week, teams):
    games = game_cache.get_or_create((season, week), lambda: fetch_games(season, week))
    team_names = {int(game["nfl_team_id"]): team for team, game in games.items() if str(game.get("nfl_team_id")).isdigit()}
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
                    plays.extend({**p, "team": team_names.get(p["nfl_team_id"])} for p in job.result())
                except (requests.RequestException, ValueError):
                    incomplete = True
    return {"plays": sorted(plays, key=lambda p: (p["at"], p["id"])), "incomplete": incomplete}
