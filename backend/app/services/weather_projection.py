"""Conservative pregame adjustments for passing, receiving and kicking outdoors."""

from dataclasses import replace
from datetime import timedelta

from requests import RequestException

from app.services.game_conditions import scheduled_conditions
from app.services.live_scores import fetch_games
from app.services.prediction_history import game_times, normalize_team, utc_now
from app.services.performance import logger
from app.services.result_cache import ResultCache


weather_cache = ResultCache(ttl_seconds=900, max_entries=4, name="forecast_weather")


def pregame_weather(season, week):
    try:
        return fetch_games(season, week)
    except (RequestException, ValueError) as error:
        logger.info("Forecast weather unavailable for %s week %s (%s)", season, week, type(error).__name__)
        return {}


def weather_discount(position, schedule, forecast):
    roofs = (schedule.get("indoor"), forecast.get("indoor"))
    if True in roofs or False not in roofs:
        return 0
    wind = forecast.get("wind_mph")
    if wind is None:
        wind = schedule.get("wind_mph") or 0
    description = (forecast.get("weather") or "").lower()
    precipitation = .04 if any(word in description for word in ("snow", "sleet")) else .02 if "rain" in description else 0
    wind_loss = .05 if wind >= 25 else .02 if wind >= 15 else 0
    return min(.10, (precipitation + wind_loss) * (1.25 if position == "K" else 1))


def apply_weather(slate, position, schedule):
    if position not in {"QB", "WR", "TE", "K"} or schedule is None:
        return slate
    discounts = {}
    periods = {(p.request.season, p.request.upcoming_week) for p in slate.projections}
    for season, week in periods:
        now = utc_now()
        upcoming = {team: game for team, game in game_times(schedule, season, week).items()
                    if now < game[1] <= now + timedelta(days=5)}
        if not upcoming:
            continue
        forecasts = weather_cache.get_or_create((season, week), lambda: pregame_weather(season, week))
        for team, (opponent, kickoff, game) in upcoming.items():
            forecast = forecasts.get(team, {})
            if kickoff <= utc_now() or forecast.get("game_state") != "pregame":
                continue
            context = forecast.get("game_context") or {}
            if {context.get("home_team"), context.get("away_team")} != {team, opponent}:
                continue
            discounts[season, week, team, opponent] = weather_discount(position, scheduled_conditions(game), context)
    if not any(discounts.values()):
        return slate
    players = []
    for player in slate.projections:
        req = player.request
        discount = discounts.get((req.season, req.upcoming_week, normalize_team(req.team), normalize_team(req.opponent_team)), 0)
        if discount and player.predicted_points > 0:
            player = replace(player, predicted_points=round(player.predicted_points * (1 - discount), 4))
        players.append(player)
    return replace(slate, projections=players, generated_at=utc_now())
