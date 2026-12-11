"""Matchup venue and reported playing conditions from the schedule and ESPN."""

from math import isfinite

from app.services.prediction_history import normalize_team


def _text(value):
    if isinstance(value, str):
        return value.strip() or None
    return None


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if isfinite(number) else None


def _matchup(away, home, **conditions):
    away, home = normalize_team(_text(away)), normalize_team(_text(home))
    if not away or not home or away == home:
        return None
    return {"away_team": away, "home_team": home, **conditions}


def scheduled_conditions(game):
    roof = (_text(game.get("roof")) or "").lower()
    indoor = {"dome": True, "closed": True, "outdoors": False, "open": False}.get(roof)
    location = (_text(game.get("location")) or "").lower()
    return _matchup(game.get("away_team"), game.get("home_team"),
                    neutral_site={"neutral": True, "home": False}.get(location),
                    venue=_text(game.get("stadium")), indoor=indoor,
                    temperature_f=_number(game.get("temp")), wind_mph=_number(game.get("wind")))


def scoreboard_conditions(event, competition):
    sides = {c.get("homeAway"): c.get("team", {}).get("abbreviation")
             for c in competition.get("competitors", [])}
    venue = competition.get("venue") or {}
    weather = event.get("weather") or competition.get("weather") or {}
    description = _text(weather.get("displayValue"))
    if not description or not any(char.isalpha() for char in description):
        description = _text(weather.get("conditionId"))
    wind = _number(weather.get("windSpeed"))
    return _matchup(sides.get("away"), sides.get("home"), neutral_site=competition.get("neutralSite"),
                    venue=_text(venue.get("fullName")), indoor=venue.get("indoor"),
                    weather=description, temperature_f=_number(weather.get("temperature")),
                    **({"wind_mph": wind} if wind is not None else {}))
