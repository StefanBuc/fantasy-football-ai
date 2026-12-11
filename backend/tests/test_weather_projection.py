from datetime import datetime, timezone

import pandas as pd
import pytest
from app.services import weather_projection as weather
from app.services.projection_types import PlayerProjection, PlayerProjectionRequest, ProjectionSlateResult


def test_only_exposed_pregame_players_receive_weather_discount(monkeypatch):
    season, week = 2026, 14
    schedule = pd.DataFrame([dict(season=season, week=week, away_team="BUF", home_team="MIA",
                                  gameday="2026-12-13", gametime="13:00", roof="outdoors")])
    request = PlayerProjectionRequest("id", season, week, "MIA", team="BUF")
    slate = ProjectionSlateResult([PlayerProjection(request, "K", 10)], [])
    context = dict(home_team="MIA", away_team="BUF", indoor=False, weather="Rain", wind_mph=25)
    monkeypatch.setattr(weather, "utc_now", lambda: datetime(2026, 12, 12, tzinfo=timezone.utc))
    monkeypatch.setattr(weather.weather_cache, "get_or_create", lambda *_: {"BUF": dict(game_state="pregame", game_context=context)})
    assert weather.apply_weather(slate, "K", schedule).projections[0].predicted_points == pytest.approx(9.125)
    assert weather.apply_weather(slate, "K", schedule.assign(roof="closed")) is slate
    assert weather.apply_weather(slate, "RB", schedule) is slate
    monkeypatch.setattr(weather.weather_cache, "get_or_create", lambda *_: pytest.fail("historical weather lookup"))
    assert weather.apply_weather(slate, "K", schedule.assign(gameday="2026-12-10")) is slate
